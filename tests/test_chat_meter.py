"""Epic 03, story 3.2, T3.2.4 (chat family, part 1): the per-request usage meter (APP/ai/meter.py) and the chat provider
recording real token usage into it (APP/providers/chat.py). A fake OpenAI client stands in for the network."""
import threading
import unittest
from types import SimpleNamespace as NS

import httpx
from openai import BadRequestError

from APP.ai import meter
from APP.providers.chat import ContentFilterError, OpenAIChatProvider

MESSAGES = [{"role": "system", "content": "s" * 40}, {"role": "user", "content": "u" * 60}]       # 100 characters


def usage(prompt, completion):
    return NS(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion)


def response(text, use=None):
    return NS(choices=[NS(message=NS(content=text), finish_reason="stop")], usage=use)


def chunk(piece=None, *, finish=None, use=None, choices=True):
    return NS(choices=[NS(delta=NS(content=piece), finish_reason=finish)] if choices else [], usage=use)


class FakeClient:
    def __init__(self, reply):
        self.reply, self.calls = reply, []
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return iter(self.reply) if kwargs.get("stream") else self.reply


def provider(reply):
    p = OpenAIChatProvider("key", "m")
    p._client = FakeClient(reply)
    return p


class TheMeter(unittest.TestCase):
    def setUp(self):
        self.addCleanup(meter._current.set, None)

    def test_no_meter_is_current_until_one_is_started(self):
        self.assertIsNone(meter.current())

    def test_start_makes_a_new_meter_current_and_a_later_start_replaces_it(self):
        first = meter.start()
        self.assertIs(meter.current(), first)
        second = meter.start()
        self.assertIsNot(first, second)
        self.assertIs(meter.current(), second)

    def test_totals_sum_only_the_asked_purposes_and_say_whether_all_were_measured(self):
        m = meter.start()
        m.add("answer", 800, 200, True)
        m.add("rewrite", 50, 10, True)
        m.add("repair", 400, 100, False)
        self.assertEqual(tuple(m.totals(("answer", "rewrite"))), (850, 210, True))
        self.assertEqual(tuple(m.totals(("answer", "repair"))), (1200, 300, False))
        self.assertEqual(tuple(m.totals(("categorize",))), (0, 0, False), "nothing recorded is not 'measured'")

    def test_byo_defaults_to_false_and_is_set_by_the_caller(self):
        m = meter.start()
        self.assertFalse(m.byo)
        m.byo = True
        self.assertTrue(m.byo)

    def test_an_unknown_purpose_or_a_bad_count_is_refused(self):
        m = meter.start()
        for args in (("bogus", 1, 1, True), ("answer", -1, 1, True), ("answer", 1, 1.5, True), ("answer", True, 1, True)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                m.add(*args)
        with self.assertRaises(ValueError):
            m.totals(("bogus",))
        self.assertEqual(tuple(m.totals(meter.PURPOSES)), (0, 0, False))

    def test_a_thread_does_not_see_the_meter_another_thread_started(self):
        meter.start()
        seen = []
        t = threading.Thread(target=lambda: seen.append(meter.current()))
        t.start()
        t.join()
        self.assertEqual(seen, [None])


class TheChatProviderRecordsUsage(unittest.TestCase):
    def setUp(self):
        self.addCleanup(meter._current.set, None)
        self.m = meter.start()

    def test_a_non_streaming_call_records_the_reported_usage_under_its_purpose(self):
        p = provider(response("the answer", usage(812, 190)))
        self.assertEqual(p.complete_messages(MESSAGES, purpose="answer"), "the answer")
        self.assertEqual(tuple(self.m.totals(("answer",))), (812, 190, True))

    def test_complete_passes_its_purpose_through(self):
        p = provider(response("short", usage(30, 5)))
        self.assertEqual(p.complete("rewrite this", purpose="rewrite"), "short")
        self.assertEqual(tuple(self.m.totals(("rewrite",))), (30, 5, True))
        self.assertEqual(tuple(self.m.totals(("answer",))), (0, 0, False))

    def test_the_default_purpose_is_other(self):
        provider(response("x", usage(3, 1))).complete_messages(MESSAGES)
        self.assertEqual(tuple(self.m.totals(("other",))), (3, 1, True))

    def test_a_streaming_call_asks_for_usage_reads_the_final_chunk_and_emits_the_same_deltas(self):
        p = provider([chunk(choices=False), chunk("Hel"), chunk("lo"), chunk(finish="stop"), chunk(choices=False, use=usage(700, 120))])
        seen = []
        self.assertEqual(p.complete_messages(MESSAGES, on_delta=seen.append, purpose="answer"), "Hello")
        self.assertEqual(seen, ["Hel", "Hello"])
        self.assertEqual(tuple(self.m.totals(("answer",))), (700, 120, True))
        sent = p.client.calls[0]
        self.assertTrue(sent["stream"])
        self.assertEqual(sent["stream_options"], {"include_usage": True})

    def test_a_non_streaming_call_does_not_send_stream_options(self):
        p = provider(response("x", usage(1, 1)))
        p.complete_messages(MESSAGES)
        self.assertNotIn("stream_options", p.client.calls[0])

    def test_a_streaming_call_without_usage_is_recorded_unmeasured_with_a_length_estimate(self):
        p = provider([chunk("a" * 30), chunk("b" * 10), chunk(finish="stop")])
        p.complete_messages(MESSAGES, on_delta=lambda t: None, purpose="repair")
        self.assertEqual(tuple(self.m.totals(("repair",))), (25, 10, False))          # 100 / 4 and 40 / 4

    def test_a_non_streaming_call_without_usage_is_recorded_unmeasured_with_a_length_estimate(self):
        p = provider(response("c" * 80, None))
        self.assertEqual(p.complete_messages(MESSAGES, purpose="answer"), "c" * 80)
        self.assertEqual(tuple(self.m.totals(("answer",))), (25, 20, False))

    def test_a_usage_with_missing_counts_is_treated_as_no_usage(self):
        p = provider(response("c" * 80, NS(prompt_tokens=None, completion_tokens=None)))
        p.complete_messages(MESSAGES, purpose="answer")
        self.assertEqual(tuple(self.m.totals(("answer",))), (25, 20, False))

    def test_every_call_adds_a_record_so_several_calls_add_up(self):
        p = provider(response("x", usage(10, 2)))
        p.complete_messages(MESSAGES, purpose="answer")
        p.complete_messages(MESSAGES, purpose="answer")
        self.assertEqual(tuple(self.m.totals(("answer",))), (20, 4, True))

    def test_with_no_meter_current_nothing_is_recorded_and_nothing_breaks(self):
        meter._current.set(None)
        p = provider(response("fine", usage(5, 1)))
        self.assertEqual(p.complete_messages(MESSAGES, purpose="answer"), "fine")
        self.assertEqual(tuple(self.m.totals(meter.PURPOSES)), (0, 0, False))
        s = provider([chunk("ok"), chunk(choices=False, use=usage(5, 1))])
        self.assertEqual(s.complete_messages(MESSAGES, on_delta=lambda t: None), "ok")

    def test_the_text_returned_is_unchanged_when_the_reply_is_empty(self):
        self.assertEqual(provider(response(None, usage(5, 0))).complete_messages(MESSAGES), "")


def rejection(param, code="unsupported_value"):
    """What the API sends for a parameter the model does not accept: a 400 whose body names it."""
    request = httpx.Request("POST", "http://api.invalid/chat/completions")
    return BadRequestError(f"{param} is not supported", response=httpx.Response(400, request=request),
                           body={"param": param, "code": code, "message": f"{param} is not supported"})


class RejectingClient(FakeClient):
    """Refuses every request that still carries one of `refused`, like a reasoning model refusing temperature."""

    def __init__(self, reply, refused):
        super().__init__(reply)
        self.refused = refused

    def create(self, **kwargs):
        for name in self.refused:
            if name in kwargs:
                self.calls.append(kwargs)
                raise rejection(name)
        return super().create(**kwargs)


class TheProviderRemembersARejectedParameter(unittest.TestCase):
    def setUp(self):
        self.addCleanup(meter._current.set, None)
        self.m = meter.start()

    def rejecting(self, reply, *refused):
        p = OpenAIChatProvider("key", "m")
        p._client = RejectingClient(reply, refused)
        return p

    def test_only_the_first_call_pays_the_rejected_round_trip(self):
        p = self.rejecting(response("ok", usage(10, 2)), "temperature")
        self.assertEqual(p.complete_messages(MESSAGES, temperature=0, purpose="answer"), "ok")
        self.assertEqual(len(p.client.calls), 2)
        self.assertIn("temperature", p.client.calls[0])
        self.assertNotIn("temperature", p.client.calls[1])
        self.assertEqual(p.complete_messages(MESSAGES, temperature=0, purpose="answer"), "ok")
        self.assertEqual(len(p.client.calls), 3, "the second call is one request")
        self.assertNotIn("temperature", p.client.calls[2])
        self.assertEqual(tuple(self.m.totals(("answer",))), (20, 4, True))

    def test_the_memory_is_the_providers_own_not_shared_with_another_provider(self):
        first, second = self.rejecting(response("ok", usage(1, 1)), "temperature"), self.rejecting(response("ok", usage(1, 1)), "temperature")
        first.complete_messages(MESSAGES, temperature=0)
        second.complete_messages(MESSAGES, temperature=0)
        self.assertEqual((len(first.client.calls), len(second.client.calls)), (2, 2))

    def test_several_rejected_parameters_are_all_remembered(self):
        p = self.rejecting(response("ok", usage(1, 1)), "temperature", "reasoning_effort")
        p.reasoning_effort = "minimal"
        p.complete_messages(MESSAGES, temperature=0)
        self.assertEqual(len(p.client.calls), 3)
        p.complete_messages(MESSAGES, temperature=0)
        self.assertEqual(len(p.client.calls), 4)
        self.assertTrue({"temperature", "reasoning_effort"}.isdisjoint(p.client.calls[3]))

    def test_a_streaming_call_does_not_put_a_rejected_stream_option_back(self):
        p = self.rejecting([chunk("hi"), chunk(finish="stop")], "stream_options")
        self.assertEqual(p.complete_messages(MESSAGES, on_delta=lambda t: None, purpose="answer"), "hi")
        self.assertEqual(len(p.client.calls), 2)
        self.assertEqual(p.complete_messages(MESSAGES, on_delta=lambda t: None, purpose="answer"), "hi")
        self.assertEqual(len(p.client.calls), 3)
        self.assertNotIn("stream_options", p.client.calls[2])

    def test_a_rejected_required_parameter_is_never_remembered(self):
        p = self.rejecting(response("ok", usage(1, 1)), "max_completion_tokens")
        self.assertEqual(p.complete_messages(MESSAGES), "ok")             # stripped for that one call, as before
        self.assertEqual(len(p.client.calls), 2)
        p._client = FakeClient(response("ok", usage(1, 1)))
        p.complete_messages(MESSAGES, max_tokens=77)
        self.assertEqual(p.client.calls[0]["max_completion_tokens"], 77, "a value the API once refused must not lose the cap for ever")

    def test_a_content_filter_is_still_a_content_filter_and_nothing_is_remembered(self):
        blocked = BadRequestError("filtered", response=httpx.Response(400, request=httpx.Request("POST", "http://api.invalid")),
                                  body={"param": "messages", "code": "content_filter"})
        def blocking(**kwargs):
            raise blocked
        p = provider(response("ok", usage(1, 1)))
        p.client.chat.completions.create = blocking
        with self.assertRaises(ContentFilterError):
            p.complete_messages(MESSAGES, temperature=0)
        p._client = FakeClient(response("ok", usage(1, 1)))
        self.assertEqual(p.complete_messages(MESSAGES, temperature=0), "ok")
        self.assertIn("messages", p.client.calls[0], "a content filter strips nothing and remembers nothing")
        self.assertIn("temperature", p.client.calls[0])


if __name__ == "__main__":
    unittest.main()


class ACallWithATimeLimit(unittest.TestCase):
    """Epic 04 T4.1.6, finding 4: a whole-document run gives each model call the time it has left. The call must stop then, and
    the client must not quietly try it again (that would run past the limit and bill twice)."""
    def test_a_timeout_reaches_the_client_once_with_no_retries_and_is_not_sent_to_the_model(self):
        p = provider(response("ok", usage(10, 2)))
        seen = []

        def with_options(**options):
            seen.append(options)
            return p._client
        p._client.with_options = with_options
        self.assertEqual(p.complete_messages(MESSAGES, timeout=7.5), "ok")
        self.assertEqual(seen, [{"timeout": 7.5, "max_retries": 0}])
        self.assertNotIn("timeout", p._client.calls[0])

    def test_without_a_timeout_the_client_is_used_as_configured(self):
        p = provider(response("ok", usage(10, 2)))
        p._client.with_options = lambda **o: self.fail("no per-call options without a timeout")
        self.assertEqual(p.complete_messages(MESSAGES), "ok")
