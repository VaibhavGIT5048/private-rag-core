"""Epic 03, story 3.2, T3.2.6 part b2: the categorizer and picture OCR go through the gateway into the ledger (0 points, the
DOCUMENT's workspace); the health probe and the warm-up are counted in metrics and are never charged or refused.

Runs against a real PostgreSQL. The classifier's HTTP call and the OCR provider are fakes that report what the real ones report."""
import io
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from pypdf import PdfWriter

from APP import categorize, db
from APP.categorize import backlog
from APP.extraction import store, worker
from APP.main import app
from APP.ops import metrics
from APP.providers.chat import OpenAIChatProvider
from tests import test_evidence_records as evidence
from tests.test_originals import OriginalsTestCase

TEAM = "ws-background-metering"


def owner_rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def ledger(feature=None, workspace=None):
    sql, args = "SELECT feature, state, workspace_id, request_id, call_seq, reserved_units, charged_units, charged_credits, input_tokens, output_tokens, estimated_micro_usd, measured FROM ledger_entries WHERE true", []
    for column, value in (("feature", feature), ("workspace_id", workspace)):
        if value:
            sql, args = sql + f" AND {column} = ?", [*args, value]
    names = ("feature", "state", "workspace_id", "request_id", "call_seq", "reserved_units", "charged_units", "charged_credits",
             "input_tokens", "output_tokens", "estimated_micro_usd", "measured")
    return [dict(zip(names, row)) for row in owner_rows(sql + " ORDER BY created_at, call_seq", args)]


def provider_answering(subcategory, prompt=120, completion=30):
    """The service's real chat provider with only the SDK client replaced: the real usage recording runs."""
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        message = SimpleNamespace(content=json.dumps({"subcategory": subcategory}))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)],
                               usage=SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion))
    provider = OpenAIChatProvider("key", "gpt-5-mini")
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    provider.calls = calls
    return provider


@mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": ""})
class TheCategorizerIsMetered(OriginalsTestCase):
    def setUp(self):
        super().setUp()
        self.service.chat_provider = provider_answering("maths")
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (TEAM, TEAM))
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'content_manager', 'active')",
                         (TEAM, self.owner))

    def ready_document(self, workspace=None):
        with db.as_tenant(workspace or self.owner, self.owner):
            return db.create_document(self.owner, "notes.txt", pages=1, tenant_id=workspace or self.owner)

    def categorize(self, document):
        return self.service.categorize_document(self.owner, document, "notes.txt", {1: "Integration by parts, limits and series."})

    def test_a_categorization_is_one_ledger_line_charged_nothing_with_the_chat_models_real_tokens(self):
        document = self.ready_document()
        tag = self.categorize(document)
        self.assertEqual(tag.subcategory, "maths")
        [line] = ledger("categorize")
        self.assertEqual((line["state"], line["workspace_id"]), ("settled", self.owner))
        self.assertEqual((line["charged_credits"], line["input_tokens"], line["output_tokens"], line["measured"]), (0, 120, 30, True))
        self.assertTrue(line["request_id"].startswith("categorize:") and document in line["request_id"])

    def test_the_line_is_billed_to_the_documents_workspace_not_the_creators_personal_one(self):
        document = self.ready_document(TEAM)
        self.categorize(document)
        self.assertEqual(ledger("categorize", self.owner), [])
        [line] = ledger("categorize", TEAM)
        self.assertEqual((line["state"], line["charged_credits"], line["input_tokens"]), ("settled", 0, 120))

    def test_a_classifier_that_reports_no_tokens_still_leaves_a_line_with_zero_tokens(self):
        document = self.ready_document()
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "key"}), mock.patch.object(categorize, "ask_jev", return_value=("maths", 0.97)):
            self.service.chat_provider = None
            self.assertEqual(self.categorize(document).source, "jev")
        [line] = ledger("categorize")
        self.assertEqual((line["state"], line["charged_credits"], line["input_tokens"], line["output_tokens"], line["measured"]),
                         ("settled", 0, 0, 0, False))

    def test_each_attempt_is_its_own_line(self):
        document = self.ready_document()
        self.service.chat_provider = None
        self.assertIsNone(self.categorize(document))                       # no classifier answered: backs off, will be asked again
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE documents SET category_retry_at = NULL WHERE id = ?", (document,))
        self.service.chat_provider = provider_answering("maths")
        self.assertEqual(self.categorize(document).subcategory, "maths")
        self.assertEqual([line["call_seq"] for line in ledger("categorize")], [0, 1])

    def test_a_refusal_defers_the_attempt_without_burning_a_retry_and_asks_no_provider(self):
        document = self.ready_document()
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state = 'suspended' WHERE id = ?", (self.owner,))
        self.assertIsNone(self.categorize(document))
        self.assertEqual(self.service.chat_provider.calls, [], "no provider was asked")
        self.assertEqual(ledger("categorize"), [], "nothing was reserved")
        [(state, attempts, retry_at)] = owner_rows("SELECT category_state, category_attempts, category_retry_at FROM documents WHERE id = ?", (document,))
        self.assertEqual((state, attempts), ("todo", 0), "still to do, and the attempt is not counted")
        self.assertGreater(datetime.fromisoformat(retry_at), datetime.now(timezone.utc) + timedelta(minutes=10), "not tried again soon")

    def test_the_backlog_does_not_ask_a_deferred_document_again_before_its_time(self):
        document = self.ready_document()
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state = 'suspended' WHERE id = ?", (self.owner,))
        self.categorize(document)
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state = 'active' WHERE id = ?", (self.owner,))
        self.assertNotIn(document, [r["id"] for r in db.documents_to_categorize()])
        self.assertGreater(db.seconds_until_next_category_attempt(), 600)
        backlog.Backlog(self.service).run_once()
        self.assertEqual(self.service.chat_provider.calls, [])

    def test_a_deferral_waits_for_the_refusals_reset_time_when_it_has_one(self):
        document = self.ready_document()
        self.assertTrue(db.claim_category_attempt(document, self.owner))
        self.assertTrue(db.defer_category_attempt(document, self.owner, 5000))
        [(attempts, retry_at)] = owner_rows("SELECT category_attempts, category_retry_at FROM documents WHERE id = ?", (document,))
        self.assertEqual(attempts, 0)
        wait = (datetime.fromisoformat(retry_at) - datetime.now(timezone.utc)).total_seconds()
        self.assertTrue(4900 < wait <= 5000, wait)

    def test_a_deferral_changes_only_a_claimed_todo_document(self):
        document = self.ready_document()
        self.assertFalse(db.defer_category_attempt(document, self.owner, 60), "nothing was claimed: there is no attempt to give back")
        self.categorize(document)                                          # tagged
        self.assertFalse(db.defer_category_attempt(document, self.owner, 60))


class ThePictureOcrIsMetered(evidence.Base):
    def setUp(self):
        super().setUp()
        self.service.backfill_evidence(self.owner, self.document)
        self.image = self.temp / "image.png"
        self.image.write_bytes(b"png-bytes")
        patcher = mock.patch.dict("os.environ", {"EXTRACTION_UPLOAD_CAP_MICROUSD": "10000", "EXTRACTION_DAILY_CAP_MICROUSD": "10000"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.provider = evidence.FakeOcr()

    def queue(self, picture=0, digest="same"):
        version = store.register(self.owner, self.document, b"file", 2)
        store.add_region(self.document, version, {"format": "pptx", "page": 1, "slide_index": 0, "shape_id": 10 + picture},
                         asset_hash=digest, asset_path=str(self.image), state="queued")

    def run_all(self, provider):
        while (job := store.claim()):
            worker.process(job, provider)

    def charges(self):
        with db._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT state, reserved, actual FROM extraction_charges ORDER BY created")]

    def make_image(self, pages):
        writer = PdfWriter()
        for _ in range(pages):
            writer.add_blank_page(width=72, height=72)
        out = io.BytesIO()
        writer.write(out)
        self.image.write_bytes(out.getvalue())

    def paged(self, pages):
        provider = evidence.FakeOcr()
        provider.extract = lambda data, mode: {**evidence.FakeOcr.extract(provider, data, mode), "pages": pages}
        return provider

    def test_a_picture_read_is_one_ocr_image_line_charged_nothing_with_its_cost_recorded(self):
        self.queue()
        self.run_all(self.provider)
        [line] = ledger("ocr_image")
        self.assertEqual((line["state"], line["workspace_id"], line["charged_credits"]), ("settled", self.owner, 0))
        self.assertEqual((line["reserved_units"], line["charged_units"], line["estimated_micro_usd"], line["measured"]), (1, 1, 100, True))
        self.assertEqual(self.charges(), [{"state": "reconciled", "reserved": 100, "actual": 100}], "the extraction caps are kept as they were")

    def test_the_same_picture_twice_is_one_line_because_the_second_is_a_cache_hit(self):
        self.queue(0)
        self.queue(1)
        self.run_all(self.provider)
        self.assertEqual(len(ledger("ocr_image")), 1)

    def test_a_request_that_failed_after_it_was_sent_stays_settled_never_released(self):
        self.queue()
        self.run_all(evidence.FakeOcr(fail=True))
        [line] = ledger("ocr_image")
        self.assertEqual((line["state"], line["measured"]), ("settled", False))

    def test_a_cap_refusal_leaves_no_ledger_line(self):
        self.queue()
        with mock.patch.dict(os.environ, {"EXTRACTION_DAILY_CAP_MICROUSD": "50"}):
            self.run_all(self.provider)
        self.assertEqual((self.provider.calls, ledger()), (0, []))
        self.assertEqual(store.status(self.owner, self.document)["regions"][0]["state"], "blocked")

    def test_a_workspace_the_gateway_refuses_blocks_the_picture_and_gives_the_charge_back(self):
        self.queue()
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state = 'suspended' WHERE id = ?", (self.owner,))
        self.run_all(self.provider)
        self.assertEqual(self.provider.calls, 0, "the provider was not asked")
        self.assertEqual(self.charges(), [{"state": "released", "reserved": 100, "actual": None}])
        self.assertEqual(ledger("ocr_image"), [])
        region = store.status(self.owner, self.document)["regions"][0]
        self.assertEqual(region["state"], "blocked")
        self.assertIn("suspended", region["error"])

    def test_the_reservation_covers_the_pages_known_before_the_call(self):
        self.make_image(3)
        self.queue()
        self.run_all(self.paged(3))
        self.assertEqual(self.charges(), [{"state": "reconciled", "reserved": 300, "actual": 300}])
        [line] = ledger("ocr_image")
        self.assertEqual((line["reserved_units"], line["charged_units"], line["estimated_micro_usd"]), (3, 3, 300))

    def test_what_is_settled_is_never_above_the_reservation_and_the_real_amount_is_kept_beside_it(self):
        self.queue()                                                       # a picture: one page known before the call
        self.run_all(self.paged(4))                                        # the provider says it read four
        [charge] = self.charges()
        self.assertEqual((charge["reserved"], charge["actual"]), (100, 100), "the cap's settled amount is clamped to the reservation")
        [line] = ledger("ocr_image")
        self.assertEqual((line["reserved_units"], line["charged_units"], line["estimated_micro_usd"]), (1, 1, 400), "the cost really billed is recorded")
        [(cache_key,)] = owner_rows("SELECT cache_key FROM extraction_cache")
        cached = store.cached(self.owner, cache_key)
        self.assertEqual(cached["pages"], 4, "the pages the provider reported stay in the cache")


class TheProbesAreCountedNotCharged(OriginalsTestCase):
    def test_the_chat_health_probe_is_counted_in_metrics_and_never_in_the_ledger(self):
        provider = provider_answering("maths")
        with mock.patch.object(metrics, "incr") as incr:
            self.assertTrue(provider.is_healthy())
        incr.assert_called_once_with("ai.unbilled_call", purpose="health_probe")
        self.assertEqual(ledger(), [])

    def test_a_failed_probe_is_counted_too(self):
        provider = OpenAIChatProvider("key", "gpt-5-mini")
        provider._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=mock.Mock(side_effect=RuntimeError("down")))))
        with mock.patch.object(metrics, "incr") as incr:
            self.assertFalse(provider.is_healthy())
        incr.assert_called_once_with("ai.unbilled_call", purpose="health_probe")

    def test_the_warmup_is_counted_in_metrics_and_never_in_the_ledger_or_refused(self):
        service = SimpleNamespace(embedding_provider=SimpleNamespace(embed_query=mock.Mock()), settings=SimpleNamespace(qdrant_collection="t"))
        done = threading.Event()
        with mock.patch.object(app.state, "rag_service", service, create=True), mock.patch.object(app.state, "warmup", None, create=True), \
                mock.patch("APP.main.warm_reranker", side_effect=done.set), mock.patch.object(metrics, "incr") as incr:
            r = TestClient(app).post("/warmup")
            self.assertEqual(r.status_code, 202)
            self.assertTrue(done.wait(5))
            for _ in range(100):
                if app.state.warmup.state == "warm":
                    break
                time.sleep(0.02)
        service.embedding_provider.embed_query.assert_called_once_with("warmup")
        incr.assert_any_call("ai.unbilled_call", purpose="warmup")
        self.assertEqual(ledger(), [])
