import hashlib
import hmac
from unittest import TestCase

from backend.app.fairness import DRAW_SPACE, commitment, draw


class FairnessTests(TestCase):
    def test_draw_matches_documented_encoding(self) -> None:
        server = "ab" * 32
        digest = hmac.new(server.encode("ascii"), b"player_42:17:2", hashlib.sha256).hexdigest()
        self.assertEqual(commitment(server), hashlib.sha256(server.encode("ascii")).hexdigest())
        self.assertEqual(draw(server, "player_42", 17, 2), int(digest[:8], 16))
        self.assertLess(draw(server, "player_42", 17, 2), DRAW_SPACE)

    def test_ambiguous_client_seed_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            draw("ab" * 32, "player:42", 17, 2)
