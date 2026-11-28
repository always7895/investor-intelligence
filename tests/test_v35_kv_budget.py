"""L0 KV budget: projects PUTs/day from the cadence constants and the enabled partitions; fails above 750 (plan cap)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import publish_sealed_snapshot as pub  # noqa: E402
import v342_cadence as c  # noqa: E402

PLAN_CAP = 750
RENDER_CHECK_PUTS_PER_CALL = 1                       # signed /v213/admin/render-check writes one admin nonce (owner-run, unscheduled)
IDENTITY_REFRESH_PUTS = 61 * c.RETRY_ATTEMPTS       # weekly day only (T02)
LEOPOLD_PUTS = c.NAMED_PARTITIONS_WORST["leopold_13f"]


def project_day(*, prices: bool, weekly_identity: bool) -> int:
    """Retry-inclusive worst case for one UTC day: every slot launches every enabled partition at full retry count."""
    per_cycle = c.RANKING_PUTS_PER_CYCLE + c.MARKET_PUTS_PER_CYCLE          # ranking + options + view models
    if prices:                                                              # T05: one lazy blob per price market
        per_cycle += len(pub.PRICE_MARKETS) * c.RETRY_ATTEMPTS
    return c.SCHEDULED_MAX * per_cycle + (IDENTITY_REFRESH_PUTS if weekly_identity else 0) + LEOPOLD_PUTS


class KvBudget(unittest.TestCase):
    def test_every_enabled_combination_stays_within_cap(self):
        for prices in (False, True):
            for weekly in (False, True):
                self.assertLessEqual(project_day(prices=prices, weekly_identity=weekly), PLAN_CAP, (prices, weekly))

    def test_worst_day_is_below_the_ledger_and_account_ceilings(self):
        worst = project_day(prices=True, weekly_identity=True)
        self.assertLess(worst, c.DAILY_TARGET_CEILING)
        self.assertLessEqual(worst, c.ACCOUNT_WORST)

    def test_projection_fails_when_a_partition_balloons(self):
        # guard the guard: a 10x price partition must trip the cap
        self.assertGreater(project_day(prices=True, weekly_identity=True) + 10 * len(pub.PRICE_MARKETS) * c.RETRY_ATTEMPTS * c.SCHEDULED_MAX, PLAN_CAP)

    def test_render_check_nonce_put_fits_in_the_margin(self):
        # an owner-run dry run adds 1 PUT/call; even 10 calls on the worst day stay below the ledger cap
        worst = project_day(prices=True, weekly_identity=True)
        self.assertLessEqual(worst + 10 * RENDER_CHECK_PUTS_PER_CALL, c.PUT_LEDGER_CAP)

    def test_canada_price_market_is_counted(self):
        self.assertIn("CANADA", pub.PRICE_MARKETS)


if __name__ == "__main__":
    unittest.main()
