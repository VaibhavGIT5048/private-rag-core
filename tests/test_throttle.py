"""Shared rate limits and cooldowns (APP/ops/throttle.py).

Cooldowns used to be dictionaries in the API's memory: lost on every restart
or deploy, never pruned, and keyed on the address exactly as typed, so a
"+tag" or a Gmail dot got a fresh cooldown for the same inbox.
"""

import os
import unittest
import uuid
from pathlib import Path

import yaml

import APP.main as main_module
from APP.ops import throttle
from tests.test_password_reset import PasswordResetTestBase
from tests.test_review_signin import Base
from tests.signup_helpers import SIGNUP_ID

ORACLE = Path(__file__).resolve().parent.parent / "deploy" / "oracle"


class TakeAndGiveBackTest(unittest.TestCase):
    def setUp(self):
        throttle.reset()
        self.addCleanup(throttle.reset)

    def test_an_allowance_runs_out_and_comes_back_when_given_back(self):
        key = ("test", uuid.uuid4().hex)
        self.assertTrue(throttle.take("2 per minute", *key))
        self.assertTrue(throttle.take("2 per minute", *key))
        self.assertFalse(throttle.take("2 per minute", *key))
        throttle.give_back("2 per minute", *key)
        self.assertTrue(throttle.take("2 per minute", *key))

    def test_keys_do_not_share_an_allowance(self):
        self.assertTrue(throttle.take("1 per minute", "test", "a"))
        self.assertTrue(throttle.take("1 per minute", "test", "b"))
        self.assertFalse(throttle.take("1 per minute", "test", "a"))

    def test_no_cooldown_is_kept_in_process_memory_any_more(self):
        for name in ("_otp_last_sent", "_reset_last_sent", "_otp_send_lock"):
            self.assertFalse(hasattr(main_module, name), name)


class SignupCooldownIsPerInboxTest(Base):
    def test_a_plus_tag_alias_does_not_get_its_own_cooldown(self):
        for address in ("new.person+one@example.org", "new.person+two@example.org"):
            self.client.post("/auth/signup", json={"signup_id": SIGNUP_ID, "email": address, "password": "Velvet-Harbor-73x"})
        self.assertEqual(len([s for s in self.sent if s[0] == "signup-code"]), 1)

    def test_resend_is_refused_within_the_cooldown_whatever_the_spelling(self):
        self.client.post("/auth/signup", json={"signup_id": SIGNUP_ID, "email": "new.person@example.org", "password": "Velvet-Harbor-73x"})
        r = self.client.post("/auth/resend-otp", json={"signup_id": SIGNUP_ID, "email": "New.Person+x@example.org"})
        self.assertEqual(r.status_code, 429)


class ResetCooldownIsPerInboxTest(PasswordResetTestBase):
    def test_a_gmail_dot_variant_does_not_get_its_own_cooldown(self):
        self._create_password_user("first.last@gmail.com")
        first = self.client.post("/auth/request-password-reset", json={"email": "first.last@gmail.com"})
        again = self.client.post("/auth/request-password-reset", json={"email": "firstlast@gmail.com"})
        self.assertEqual((first.status_code, again.status_code), (202, 429))


@unittest.skipUnless(os.getenv("CITELY_TEST_REDIS_URL"), "needs a Redis (CI starts one)")
class SharedAcrossProcessesTest(unittest.TestCase):
    """Two separate stores on one Redis stand in for two API processes, or one
    process before and after a restart."""

    def test_a_count_made_by_one_process_is_seen_by_another(self):
        from limits import parse
        from limits.storage import storage_from_string
        from limits.strategies import MovingWindowRateLimiter

        url = os.environ["CITELY_TEST_REDIS_URL"]
        first = MovingWindowRateLimiter(storage_from_string(url))
        second = MovingWindowRateLimiter(storage_from_string(url))
        key = uuid.uuid4().hex
        self.assertTrue(first.hit(parse("1 per minute"), "citely", "test", key))
        self.assertFalse(second.hit(parse("1 per minute"), "citely", "test", key))


class StateRedisDeployTest(unittest.TestCase):
    """Limits live in their own Redis on the VM: never evicted, saved to disk,
    reachable only from the environment's API."""

    def setUp(self):
        self.compose = yaml.safe_load((ORACLE / "compose.app.yml").read_text())
        self.state = self.compose["services"]["redis-state"]

    def test_every_environment_points_the_api_at_its_state_redis(self):
        for env in ("dev", "prod"):
            text = (ORACLE / "settings" / f"{env}.env").read_text()
            self.assertIn("REDIS_STATE_URL=redis://redis-state:6379/0", text.splitlines(), env)

    def test_it_never_evicts_and_saves_to_disk(self):
        command = self.state["command"]
        self.assertEqual(command[command.index("--maxmemory-policy") + 1], "noeviction")
        self.assertEqual(command[command.index("--appendonly") + 1], "yes")
        self.assertIn("--maxmemory", command)
        self.assertIn("mem_limit", self.state)
        self.assertIn("${DATA_ROOT:?}/redis-state:/data", self.state["volumes"])

    def test_it_is_reachable_only_inside_the_environment(self):
        self.assertNotIn("ports", self.state)
        self.assertEqual(self.state["networks"], ["internal"])

    def test_the_api_waits_for_it(self):
        self.assertEqual(self.compose["services"]["api"]["depends_on"]["redis-state"], {"condition": "service_healthy"})

    def test_deploy_requires_its_data_folder(self):
        self.assertIn("redis-state", (ORACLE / "deploy.sh").read_text())


class KeysHoldNoAddressesTest(Base):
    """The limits store is saved to disk on the VM: it must never hold an email address or an IP."""

    @staticmethod
    def _keys():
        """Every key in the limits store, wherever it is: Redis as deployed, memory otherwise."""
        if throttle.STORAGE_URI.startswith("redis"):
            import redis
            return " ".join(k.decode() for k in redis.Redis.from_url(throttle.STORAGE_URI).scan_iter("*"))
        stores = (throttle._storage, main_module.limiter._storage)
        return " ".join(str(k) for store in stores for v in vars(store).values() if isinstance(v, dict) for k in v)

    def test_no_email_or_ip_appears_in_any_key(self):
        self.client.post("/auth/signup", json={"signup_id": SIGNUP_ID, "email": "new.person@example.org", "password": "Velvet-Harbor-73x"},
                         headers={"X-Forwarded-For": "198.51.100.23"})
        self.client.post("/auth/request-password-reset", json={"email": "someone@gmail.com"},
                         headers={"X-Forwarded-For": "198.51.100.23"})
        keys = self._keys()
        self.assertTrue(keys.strip(), "nothing was counted")
        for secret in ("new.person", "example.org", "someone", "gmail", "198.51.100.23"):
            self.assertNotIn(secret, keys)
