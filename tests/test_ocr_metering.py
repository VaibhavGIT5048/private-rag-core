"""Epic 03, story 3.2, T3.2.5 task 3a: upload OCR (Azure Document Intelligence, Mistral) gets its own `ocr` ledger line under the
upload's job id: 0 points, the real pages read and the estimated micro-USD from the configured per-page price. The parse runs in a
child process, so the measurement travels back through the same pipe as the paid marker (APP/ops/paid.py)."""
import os
import sys
import types
import unittest
from unittest import mock

from langchain_core.documents import Document

from APP import db
from APP.ops import paid
from APP.parsers import adapters, isolation
from tests import test_upload_limits as limits
from tests.test_rls import Rls, needs_server

HELPERS = "tests.parse_isolation_helpers:"


@needs_server
class TheLedgerAcceptsTheOcrFeature(Rls):
    def insert_ocr(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO ledger_entries (id, workspace_id, feature, state, request_id, call_seq, created_at, expires_at) "
                         "VALUES ('ocr-1', ?, 'ocr', 'reserved', 'ocr-1', 1, now(), now())", (self.a,))

    def test_a_fresh_database_accepts_it(self):
        self.insert_ocr()

    def test_a_database_made_before_this_version_is_widened_once_and_still_refuses_other_names(self):
        with db._connect(owner=True) as conn:
            conn.execute("ALTER TABLE ledger_entries DROP CONSTRAINT ledger_entries_feature_check")
            conn.execute("ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_feature_check CHECK (feature IN ('question', 'rewrite', "
                         "'repair', 'embedding', 'upload', 'ocr_image', 'categorize', 'diagram', 'system', 'adjustment'))")
        with self.assertRaises(Exception):
            self.insert_ocr()
        db.init_db()
        db.init_db()                                                      # a second start changes nothing and does not fail
        self.insert_ocr()
        with self.assertRaises(Exception), db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO ledger_entries (id, workspace_id, feature, state, request_id, call_seq, created_at, expires_at) "
                         "VALUES ('x-1', ?, 'nonsense', 'reserved', 'x-1', 1, now(), now())", (self.a,))


class ThePaidChannelCarriesTheMeasurement(unittest.TestCase):
    def watch(self):
        seen = {"paid": 0, "ocr": []}
        paid.track(on_paid=lambda: seen.__setitem__("paid", seen["paid"] + 1), on_ocr=lambda pages, micro: seen["ocr"].append((pages, micro)))
        return seen

    def test_in_the_same_process_the_measurement_reaches_the_watcher(self):
        seen = self.watch()
        paid.record_ocr(4, 40_000)
        self.assertEqual(seen["ocr"], [(4, 40_000)])

    def test_with_no_watcher_and_no_pipe_it_does_nothing(self):
        paid._box.set(None)
        paid.record_ocr(4, 40_000)

    def test_a_bad_measurement_is_refused(self):
        for pages, micro in ((-1, 0), (1, -1), (True, 0), (1.5, 0), ("3", 0)):
            with self.subTest(pages=pages, micro=micro), self.assertRaises(ValueError):
                paid.record_ocr(pages, micro)

    def test_from_the_child_process_the_parent_gets_the_paid_mark_and_the_measurement(self):
        seen = self.watch()
        self.assertEqual(isolation.run(HELPERS + "pay_read_pages_then_return", 3, 30_000), "done")
        self.assertEqual((seen["paid"], seen["ocr"]), (1, [(3, 30_000)]))

    def test_a_child_killed_after_the_read_still_gets_its_measurement_to_the_parent(self):
        seen = self.watch()
        with self.assertRaises(isolation.ParseFailed):
            isolation.run(HELPERS + "read_pages_then_die", 2, 20_000)
        self.assertEqual((seen["paid"], seen["ocr"]), (1, [(2, 20_000)]))

    def test_a_child_that_only_pays_sends_no_measurement(self):
        seen = self.watch()
        isolation.run(HELPERS + "pay_then_return")
        self.assertEqual((seen["paid"], seen["ocr"]), (1, []))


class WhatTheChildClaimsIsNotTrusted(unittest.TestCase):
    def test_a_huge_claim_is_capped_and_garbage_on_the_pipe_is_ignored(self):
        seen = []
        paid.track(on_ocr=lambda pages, micro: seen.append((pages, micro)))
        signal_in, signal_out = os.pipe()
        try:
            os.write(signal_out, b"O 99999999999 99999999999999\nO -5 3\nO x y\nO 2 20\nnot a line\n")
            os.close(signal_out)
            isolation._carry_child_signals(signal_in)
        finally:
            os.close(signal_in)
        self.assertEqual(seen, [(isolation.OCR_MAX_PAGES, isolation.OCR_MAX_MICRO_USD), (2, 20)])


class TheAdaptersReportWhatTheyRead(unittest.TestCase):
    def setUp(self):
        self.seen = []
        paid.track(on_ocr=lambda pages, micro: self.seen.append((pages, micro)))
        env = mock.patch.dict(os.environ, {"OCR_AZURE_MICROUSD_PER_PAGE": "10000", "OCR_MISTRAL_MICROUSD_PER_PAGE": "1000",
                                           "AZURE_DOC_INTEL_ENDPOINT": "https://x.example", "AZURE_DOC_INTEL_KEY": "k", "MISTRAL_API_KEY": "k"})
        env.start()
        self.addCleanup(env.stop)

    def azure(self, pages, fail=False):
        class Poller:
            def wait(self, timeout): pass
            def done(self): return True
            def result(self):
                if fail:
                    raise RuntimeError("service failed")
                return types.SimpleNamespace(pages=[object()] * pages, content="text", paragraphs=None)
        client = mock.Mock()
        client.begin_analyze_document.return_value = Poller()
        modules = {"azure.ai.documentintelligence": mock.Mock(DocumentIntelligenceClient=lambda *a, **k: client),
                   "azure.core.credentials": mock.Mock(AzureKeyCredential=lambda key: key)}
        with mock.patch.dict(sys.modules, modules):
            return adapters.AzureDocumentIntelligenceParser().parse(b"%PDF", "scan.pdf")

    def mistral(self, payload):
        response = mock.Mock(json=lambda: payload)
        client = mock.MagicMock()
        client.__enter__.return_value.post.return_value = response
        with mock.patch("httpx.Client", return_value=client):
            return adapters.MistralOcrParser().parse(b"%PDF", "scan.pdf")

    def test_azure_reports_the_pages_it_read_and_the_estimated_cost(self):
        self.azure(3)
        self.assertEqual(self.seen, [(3, 30_000)])

    def test_azure_that_fails_reports_nothing_but_was_marked_paid(self):
        with self.assertRaises(RuntimeError):
            self.azure(3, fail=True)
        self.assertEqual(self.seen, [])

    def test_mistral_reports_the_pages_it_read_and_the_estimated_cost(self):
        self.mistral({"pages": [{"markdown": "a"}, {"markdown": ""}, {"markdown": "c"}]})
        self.assertEqual(self.seen, [(3, 3_000)])

    def test_mistral_prefers_the_pages_it_says_it_processed(self):
        self.mistral({"pages": [{"markdown": "a"}], "usage_info": {"pages_processed": 5}})
        self.assertEqual(self.seen, [(5, 5_000)])

    def test_with_no_price_configured_the_cost_is_zero_and_the_pages_are_still_real(self):
        with mock.patch.dict(os.environ, {"OCR_MISTRAL_MICROUSD_PER_PAGE": ""}):
            self.mistral({"pages": [{"markdown": "a"}]})
        self.assertEqual(self.seen, [(1, 0)])


class TheUploadLedgerHasAnOcrLine(limits.LimitBase):
    def ocr_parse(self, pages=3, micro=30_000, then=None):
        def parse(filename, raw):
            paid.mark()
            paid.record_ocr(pages, micro)
            if then:
                raise then
            return ([Document(page_content=f"Page {i}. {limits.PAGE}", metadata={"page": i, "source": filename}) for i in range(1, 4)], "stub")
        self.real._load_upload_to_docs = parse

    def lines(self, workspace=limits.TEAM):
        rows = limits.owner_rows("SELECT feature, state, request_id, call_seq, reserved_units, charged_units, charged_credits, "
                                 "estimated_micro_usd, measured FROM ledger_entries WHERE workspace_id = ? AND feature = 'ocr' "
                                 "ORDER BY call_seq", (workspace,))
        return [dict(zip(("feature", "state", "request_id", "call_seq", "reserved_units", "charged_units", "charged_credits",
                          "estimated_micro_usd", "measured"), r)) for r in rows]

    def test_an_upload_that_needed_ocr_has_one_ocr_line_with_pages_and_cost_charged_nothing(self):
        self.ocr_parse(3, 30_000)
        job = self.finish(self.cm, self.up(self.cm))
        self.assertEqual(job["status"], "succeeded")
        [line] = self.lines()
        self.assertEqual((line["state"], line["request_id"], line["charged_credits"]), ("settled", job["job_id"], 0))
        self.assertEqual((line["reserved_units"], line["charged_units"], line["estimated_micro_usd"], line["measured"]), (3, 3, 30_000, True))
        self.assertGreater(line["call_seq"], 0, "its own sequence number, apart from the upload entry's 0")
        [upload] = self.entries("upload")
        self.assertEqual((upload["state"], upload["charged_credits"]), ("settled", 0))

    def test_the_ocr_line_and_the_embedding_lines_do_not_share_a_call_sequence(self):
        self.ocr_parse(2, 20_000)
        self.finish(self.cm, self.up(self.cm))
        seqs = [e["call_seq"] for e in self.entries() if e["feature"] in ("ocr", "embedding")]
        self.assertEqual(len(seqs), len(set(seqs)))

    def test_an_upload_with_no_ocr_has_no_ocr_line(self):
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "succeeded")
        self.assertEqual(self.lines(), [])

    def test_an_ocr_that_was_read_and_then_the_upload_failed_keeps_its_line(self):
        self.ocr_parse(3, 30_000, then=RuntimeError("parse failed after the OCR"))
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "failed")
        [line] = self.lines()
        self.assertEqual((line["state"], line["charged_units"]), ("settled", 3))

    def test_a_personal_upload_records_its_ocr_line_too(self):
        self.ocr_parse(1, 10_000)
        self.finish(self.cm, self.up(self.cm, workspace=None))
        [line] = self.lines(self.cm["id"])
        self.assertEqual((line["charged_credits"], line["estimated_micro_usd"]), (0, 10_000))

    def test_the_ocr_line_does_not_count_toward_the_per_day_upload_limit(self):
        db.set_override(limits.TEAM, "uploads_per_day", 1, "test", "one a day")
        self.ocr_parse(3, 30_000)
        self.assertEqual(self.finish(self.cm, self.up(self.cm))["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
