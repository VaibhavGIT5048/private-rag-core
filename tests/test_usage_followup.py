"""Questions at the allowance boundary and settled Redis answers."""
import json
import os
from unittest.mock import patch

import redis

from APP import db
from APP.accounts import usage
from APP.ai import gateway
from APP.rag import answer_cache, cache as doc_cache
from APP.schemas import QueryRequest, SourceChunk
from tests import test_query_metering as metering


class UsageFollowupTest(metering.Metering):
    def test_every_positive_remainder_can_fund_one_last_answer(self):
        self.spend(388)
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.charged(), 400)
        self.assertEqual(self.ask().status_code, 429)
        self.assertEqual(self.service.answer.call_count, 1)

    def enable_repeat_cache(self):
        client = redis.Redis.from_url(os.environ["CITELY_TEST_REDIS_URL"])
        original = self.service.answer.side_effect

        def grounded(owner_id, payload, *args):
            answer = original(owner_id, payload, *args)
            answer.sources = [SourceChunk(document_id=payload.document_id, content="The price is 10.")]
            answer.turn_id = db.create_chat_turn(
                payload.document_id, owner_id, payload.question, answer.answer,
                json.dumps([source.model_dump() for source in answer.sources]),
                conversation_id=payload.conversation_id, client_question_id=payload.client_question_id,
            )
            return answer

        self.service.answer.side_effect = grounded
        patcher = patch.object(doc_cache, "_get_redis", return_value=client)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(client.close)
        return client

    def test_a_repeat_gets_a_fresh_saved_turn_and_no_usage_even_at_full(self):
        client = self.enable_repeat_cache()
        initial = self.body()
        first = self.ask(body=initial)
        self.assertEqual(first.status_code, 200)
        key = answer_cache._key(self.member["id"], QueryRequest.model_validate(initial))
        pointer = json.loads(client.get(key))
        self.assertEqual(pointer["turn_id"], first.json()["turn_id"])
        self.assertEqual(set(pointer), {"turn_id", "model", "collection_name", "request_id"})
        self.spend(400 - self.charged())

        replay = self.ask("/query/stream")
        self.assertEqual(replay.status_code, 200, replay.text)
        event = replay.json()
        self.assertEqual(event["response"]["answer"], first.json()["answer"])
        self.assertEqual(event["response"]["sources"], first.json()["sources"])
        self.assertTrue(event["response"]["turn_id"])
        self.assertNotEqual(event["response"]["turn_id"], first.json()["turn_id"])
        self.assertEqual(self.charged(), 400)
        self.assertEqual(len(self.questions()), 1)
        self.assertEqual(self.service.answer.call_count, 1)

    def test_a_repeat_cannot_return_a_cached_document_after_deletion(self):
        self.enable_repeat_cache()
        self.assertEqual(self.ask().status_code, 200)
        db.delete_document(self.doc, self.member["id"])
        self.assertEqual(self.ask().status_code, 404)
        self.assertEqual(self.service.answer.call_count, 1)

    def test_an_existing_cache_pointer_cannot_replay_a_deleted_turn(self):
        client = self.enable_repeat_cache()
        conversation_id = "private:budget"
        initial = self.body(conversation_id=conversation_id)
        self.assertEqual(self.ask(body=initial).status_code, 200)
        key = answer_cache._key(self.member["id"], QueryRequest.model_validate(initial))
        self.spend(400 - self.charged())
        self.assertEqual(db.delete_conversation_turns(self.member["id"], conversation_id), 1)

        self.assertTrue(client.exists(key))
        self.assertEqual(self.ask(conversation_id=conversation_id).status_code, 429)
        self.assertEqual(self.service.answer.call_count, 1)

    def test_a_provider_budget_refusal_does_not_spend_the_held_question_points(self):
        def no_budget(*args):
            usage.paid()
            raise gateway.Refused("azure_daily_budget", "New AI answers are paused for today.")

        self.service.answer.side_effect = no_budget
        response = self.ask()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["limit_key"], "azure_daily_budget")
        self.assertEqual(self.charged(), 0)
        self.assertEqual(self.reserved(), [])
