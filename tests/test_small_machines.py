"""#21: the model warm-up, the tab presence and the readiness answer are each one declared machine with one move
function (no booleans that combine into a state)."""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from APP.accounts import presence
from APP.main import app
from APP.ops import health
from APP.ops.warmup import Warmup


class WarmupTests(unittest.TestCase):
    def test_every_allowed_move_and_every_refused_one(self):
        w = Warmup()
        self.assertEqual(w.state, "cold")
        self.assertFalse(w.finish(True))                   # cold cannot finish: nothing was started
        self.assertTrue(w.begin())
        self.assertEqual(w.state, "warming")
        self.assertFalse(w.begin())                        # one load at a time
        self.assertTrue(w.finish(True))
        self.assertEqual(w.state, "warm")
        self.assertFalse(w.begin())                        # warm is final
        self.assertFalse(w.finish(False))

    def test_a_failed_load_goes_back_to_cold_so_it_can_be_retried(self):
        w = Warmup()
        w.begin()
        self.assertTrue(w.finish(False))
        self.assertEqual(w.state, "cold")
        self.assertTrue(w.begin())

    def test_many_callers_at_once_start_exactly_one_load(self):
        w = Warmup()
        wins, gate = [], threading.Barrier(16)
        def go():
            gate.wait(); wins.append(w.begin())
        threads = [threading.Thread(target=go) for _ in range(16)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(sum(wins), 1)

    def test_the_route_loads_once_answers_warming_then_warm_and_retries_after_a_failure(self):
        app.state.warmup = Warmup()
        started = threading.Event(); release = threading.Event(); calls = []
        def embed(_):
            calls.append(1); started.set(); release.wait(5)
            if len(calls) == 1: raise RuntimeError("model down")
        service = SimpleNamespace(embedding_provider=SimpleNamespace(embed_query=embed))
        app.state.rag_service = service
        self.addCleanup(lambda: setattr(app.state, "rag_service", None))
        client = TestClient(app)                        # no lifespan: the startup config gates are not the subject here
        with patch("APP.main.warm_reranker"):
            self.assertEqual(client.post("/warmup").json()["status"], "warming")
            started.wait(5)
            self.assertEqual(client.post("/warmup").json()["status"], "warming")   # no second load
            self.assertEqual(len(calls), 1)
            release.set()
            for _ in range(100):
                if app.state.warmup.state != "warming": break
                threading.Event().wait(0.02)
            self.assertEqual(app.state.warmup.state, "cold")                       # failed: retryable
            self.assertEqual(client.post("/warmup").json()["status"], "warming")
            for _ in range(100):
                if app.state.warmup.state == "warm": break
                threading.Event().wait(0.02)
            self.assertEqual(client.post("/warmup").json()["status"], "warm")


class PresenceMoves(unittest.TestCase):
    def test_the_table_lists_every_state_and_only_signed_out_is_final(self):
        self.assertEqual(set(presence.MOVES), set(presence.STATES))
        self.assertEqual(presence.MOVES["signed_out"], frozenset())
        for state in presence.STATES:
            if state != "signed_out":
                self.assertEqual(presence.MOVES[state], frozenset(presence.STATES))

    def test_the_one_move_function_refuses_what_the_table_refuses(self):
        tab = presence._Tab(browser="b", state="signed_out", seq=3, at=1.0)
        self.assertFalse(presence._move(tab, "active", 10.0, seq=4))
        self.assertEqual((tab.state, tab.seq, tab.at), ("signed_out", 3, 1.0))
        live = presence._Tab(browser="b", state="active", seq=3, at=1.0)
        self.assertFalse(presence._move(live, "idle", 10.0, seq=3))      # an old or repeated signal
        self.assertTrue(presence._move(live, "idle", 10.0, seq=4))
        self.assertEqual((live.state, live.seq, live.at), ("idle", 4, 10.0))
        self.assertTrue(presence._move(live, "signed_out", 11.0))        # a sign-out carries no sequence number
        self.assertEqual(live.seq, 4)


class ReadinessIsDerived(unittest.TestCase):
    def test_readiness_follows_the_dependency_states_and_nothing_else(self):
        self.assertEqual(health.READINESS, ("starting", "ready", "degraded"))
        r = health.readiness_of
        self.assertEqual(r([]), "ready")                          # no dependencies: nothing is wrong
        self.assertEqual(r(["up", "up"]), "ready")
        self.assertEqual(r(["up", "down", "starting"]), "degraded")
        self.assertEqual(r(["up", "starting"]), "starting")
        self.assertEqual(r(["unknown", "up"]), "starting")


if __name__ == "__main__":
    unittest.main()
