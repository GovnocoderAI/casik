from math import comb
from unittest import TestCase

from backend.app.plinko import RISK_POWER, PlinkoBet, path


class PlinkoTests(TestCase):
    def test_all_tables_are_symmetric_and_have_expected_rtp(self) -> None:
        for rows in range(8, 17):
            for risk in RISK_POWER:
                bet = PlinkoBet(100, rows, risk)
                payouts = [bet.payout((1 << pocket) - 1) for pocket in range(rows + 1)]
                self.assertEqual(payouts, payouts[::-1])
                self.assertEqual(bet.winning_payout, max(payouts))
                total = sum(comb(rows, pocket) * payout for pocket, payout in enumerate(payouts))
                self.assertLessEqual(total, 97 * (1 << rows))
                self.assertGreater(total, 95 * (1 << rows))

    def test_path_preserves_leading_left_turns(self) -> None:
        self.assertEqual(path(5, 8), "LLLLLRLR")
