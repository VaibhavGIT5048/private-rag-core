"""Owner's decision, 2026-12-01: Dev's Azure pilot budget is Rs 300 a day and Rs 2,500 a month (Free became 4,000 points per five
hours and 10,000 a week). The settings file is what the deploy uses; the pilot must still accept it."""
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from APP.ai import azure_cost

ROOT = Path(__file__).resolve().parent.parent


def settings(env: str) -> dict:
    text = (ROOT / f"deploy/oracle/settings/{env}.env").read_text()
    return dict(re.findall(r"^(CITELY_AZURE_[A-Z_]+)=(\S+)\s*$", text, re.M))


class DevAzureBudget(unittest.TestCase):
    def test_dev_budget_is_300_a_day_and_2500_a_month(self):
        values = settings("dev")
        self.assertEqual((values["CITELY_AZURE_DAILY_BUDGET_INR"], values["CITELY_AZURE_MONTHLY_BUDGET_INR"]), ("300", "2500"))

    def test_the_pilot_accepts_it(self):
        with patch.dict(os.environ, settings("dev")):
            pilot = azure_cost.configured()
        self.assertEqual((pilot.daily, pilot.monthly), (2_400_000, 20_000_000))     # micro-USD at Rs 125 to the dollar


if __name__ == "__main__":
    unittest.main()
