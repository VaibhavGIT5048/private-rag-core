"""Pre-Story C findings 1 to 3 were about quick notes, which are dropped (#71). What still applies: a chat reaction (#72), the
emoji set that replaced them, is refused rather than stored for anything outside the offered set, and is rate limited."""

from tests.test_org_chat_reactions import ChatReactions


class ReactionInputs(ChatReactions):
    def test_hidden_or_lookalike_emoji_names_are_refused(self):
        for label, emoji in (("right-to-left override", "heart%E2%80%AE"), ("zero-width", "%E2%80%8B"), ("upper case", "HEART"),
                             ("traversal", "..%2F..%2Fheart"), ("null", "heart%00"), ("the glyph, not the name", "%E2%9D%A4")):
            with self.subTest(label):
                self.assertIn(self.react(self.owner, emoji).status_code, (404, 422))
        self.assertEqual(self.history(self.owner)[self.message]["reactions"], [])

    def test_flooding_with_reactions_is_rate_limited(self):
        codes = [self.react(self.editor, "fire", on=i % 2 == 0).status_code for i in range(70)]
        self.assertIn(429, codes)
