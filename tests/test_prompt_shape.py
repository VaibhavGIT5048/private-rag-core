"""The shape the person asks for (a table, bullets, one word, one line, long) wins over the default style."""
import unittest

from APP.rag.generator import SYSTEM_PROMPT
from APP.rag.service import RAGService


class ShapeRuleTest(unittest.TestCase):
    def systems(self):
        for overview in (False, True):
            messages = RAGService._build_compact_messages("in a table form", "[C1] x", overview=overview)
            yield messages

    def test_both_live_prompts_put_the_asked_shape_first(self):
        for messages in self.systems():
            system = messages[0]["content"]
            self.assertIn("If the question asks for a shape or a length", system)
            self.assertIn("one word", system)
            self.assertIn("say so instead of inventing rows", system)
            self.assertNotIn("Begin with a direct answer, then explain the relationships", system.split("If they don't say")[0])

    def test_the_explaining_default_applies_only_when_no_shape_is_asked(self):
        for messages in self.systems():
            system = messages[0]["content"]
            self.assertLess(system.index("If they don't say"), system.index("Begin with a direct answer"))
            self.assertIn("citations stay required in every shape", system)

    def test_the_question_reaches_the_model_unchanged(self):
        for q in ("in a table form", "answer in one word", "as bullets", "in two sentences", "in detail"):
            self.assertIn(f"Question: {q}\n", RAGService._build_compact_messages(q, "[C1] x")[1]["content"])

    def test_the_legacy_prompt_no_longer_contradicts_a_shape(self):
        self.assertNotIn("only when listing three or more", SYSTEM_PROMPT)
        self.assertIn("shape", SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
