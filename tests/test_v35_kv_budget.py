"""L0 KV budget: projects PUTs/day from the cadence constants and the enabled partitions; fails above 750 (plan cap)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import publish_sealed_snapshot as pub  # noqa: E402
import v342_cadence as c  # noqa: E402
import v342_cycle as cycle  # noqa: E402

PLAN_CAP = 750
RENDER_CHECK_PUTS_PER_CALL = 1                       # signed /v213/admin/render-check writes one admin nonce (owner-run, unscheduled)
IDENTITY_REFRESH_PUTS = 61 * c.RETRY_ATTEMPTS       # weekly day only (T02)
LEOPOLD_PUTS = c.NAMED_PARTITIONS_WORST["leopold_13f"]


def project_day(*, prices: bool, weekly_identity: bool) -> int:
    """Retry-inclusive worst case for one UTC day: every slot launches every partition the cycle admits at full retry count.
    Uses the SAME constants v342_cycle.valid_plan enforces (CYCLE_BLOBS_MAX / MARKET_PUTS_MAX), so a plan the cycle would reject cannot pass here."""
    per_cycle = c.RANKING_PUTS_PER_CYCLE + cycle.MARKET_PUTS_MAX
    if not prices:
        per_cycle -= c.PRICE_PUTS_PER_CYCLE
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

    def test_v354_enforced_limit_is_549_and_covers_the_projected_worst_day(self):
        self.assertEqual((c.PUT_DAILY_LIMIT, c.PUT_LEDGER_CAP), (549, 600))   # reserve() refuses above 549; the ledger file keeps cap 600 (rollback compatibility)
        self.assertLessEqual(project_day(prices=True, weekly_identity=True), c.PUT_DAILY_LIMIT)

    def test_render_check_nonce_put_fits_in_the_margin(self):
        # an owner-run dry run adds 1 PUT/call; even 10 calls on the worst day stay below the ledger cap
        worst = project_day(prices=True, weekly_identity=True)
        self.assertLessEqual(worst + 10 * RENDER_CHECK_PUTS_PER_CALL, c.PUT_LEDGER_CAP)

    def test_budget_and_cycle_cap_agree(self):
        # the largest object set the seal can produce (15 + options + view models + one blob per price market) is admitted by the cycle
        blobs = c.OPTION_BLOBS + c.VIEW_MODEL_BLOBS_MAX + len(pub.PRICE_MARKETS)
        self.assertEqual(cycle.CYCLE_BLOBS_MAX, blobs)
        self.assertEqual(cycle.MARKET_PUTS_MAX, blobs * c.RETRY_ATTEMPTS)
        self.assertGreaterEqual(c.NAMED_PARTITIONS_WORST["market_prices"], (c.SCHEDULED_MAX + c.RECOVERY_MAX) * len(pub.PRICE_MARKETS) * c.RETRY_ATTEMPTS)
        self.assertEqual(c.PRICE_MARKETS, pub.PRICE_MARKETS)
        import build_t05_prices_fx as t05
        self.assertEqual(tuple(t05.COMPATIBLE_PRICE_MARKETS), c.PRICE_MARKETS)

    def test_canada_price_market_is_counted(self):
        self.assertIn("CANADA", pub.PRICE_MARKETS)

    def test_v347_stays_below_550_puts_a_day_with_no_extra_blob(self):
        # v3.4.7 (T10) seals its block inside the existing Top20 view model: the per-cycle blob limit and every PUT figure are unchanged
        self.assertLess(project_day(prices=True, weekly_identity=True), 550)
        self.assertEqual((cycle.CYCLE_BLOBS_MAX, c.PUTS_PER_CYCLE), (18, 102))   # v3.5.8: + up to 2 company shards (v3.5.1: 16 and 96); see test_v351_company_split_stays_below_550
        seal_ts = (Path(__file__).resolve().parents[1] / "cloud/src/v213/snapshot-seal.ts").read_text(encoding="utf-8")
        self.assertNotIn("universe", seal_ts)   # no new lazy key was whitelisted: the blocks live inside v213:vm:top20:v1

    def test_v349_order_news_job_is_local_and_adds_no_put_and_no_blob(self):
        # v3.4.9: the deep block, the badges and the order-news job (sec_filings, off-slot, SEC only) ride inside the two existing view-model blobs
        import inspect

        import v345_collect as offslot
        self.assertLess(project_day(prices=True, weekly_identity=True), 550)
        self.assertEqual((cycle.CYCLE_BLOBS_MAX, c.PUTS_PER_CYCLE, c.VIEW_MODEL_BLOBS, c.VIEW_MODEL_BLOBS_MAX), (18, 102, 3, 5))   # top20, company core, company deep; + up to 2 more company shards
        self.assertIn("sec_filings", offslot.COLLECTOR_ORDER)
        source = inspect.getsource(offslot.collect_sec_filings)
        self.assertFalse(any(word in source for word in ("PUBLIC_CACHE", "wrangler", "put_ledger", "kv_put")))   # a collector job writes only data/cache
        self.assertLessEqual(offslot.DEFAULT_SEC_RPS, 8.0)
        self.assertLessEqual(offslot.SEC_FILINGS_MAX_REQUESTS, 800)


if __name__ == "__main__":
    unittest.main()
