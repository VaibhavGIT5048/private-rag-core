"""Dev and prod share one Cloudflare account (one CLOUDFLARE_ACCOUNT_ID repository variable), so the free 10,000 neurons a day
are shared too. Each environment keeps its own daily budget in its own database; together they must stay under Cloudflare's
limit, or prod can be refused by Cloudflare itself before its own guard notices."""
import re
import unittest
from pathlib import Path

from APP.providers import embedding

ROOT = Path(__file__).resolve().parent.parent
CLOUDFLARE_FREE_DAILY_NEURONS = 10_000


def budget(env: str) -> int:
    text = (ROOT / f"deploy/oracle/settings/{env}.env").read_text()
    found = re.search(r"^CLOUDFLARE_DAILY_NEURON_BUDGET=(\d+)\s*$", text, re.M)
    return int(found.group(1)) if found else embedding.CLOUDFLARE_DAILY_NEURON_BUDGET   # the code default applies when unset


class CloudflareBudgetSplit(unittest.TestCase):
    def test_dev_and_prod_budgets_together_stay_under_the_free_daily_limit(self):
        self.assertLessEqual(budget("dev") + budget("prod"), CLOUDFLARE_FREE_DAILY_NEURONS)

    def test_prod_keeps_the_larger_share(self):
        self.assertGreater(budget("prod"), budget("dev"))


if __name__ == "__main__":
    unittest.main()
