"""L0 KV budget: projects PUTs/day from the cadence constants and the enabled partitions; fails above 750 (plan cap)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import publish_sealed_snapshot as pub, v342_cadence as c, v342_cycle as cycle  # noqa: E402

PLAN_CAP, RENDER_CHECK_PUTS_PER_CALL = 750, 1
IDENTITY_REFRESH_PUTS, LEOPOLD_PUTS = 61 * c.RETRY_ATTEMPTS, c.NAMED_PARTITIONS_WORST["leopold_13f"]
def project_day(*, prices: bool, weekly_identity: bool) -> int:
    per_cycle = c.RANKING_PUTS_PER_CYCLE + cycle.MARKET_PUTS_MAX - (0 if prices else c.PRICE_PUTS_PER_CYCLE)
    return c.SCHEDULED_MAX * per_cycle + (IDENTITY_REFRESH_PUTS if weekly_identity else 0) + LEOPOLD_PUTS

class KvBudget(unittest.TestCase):
    def test_every_enabled_combination_stays_within_cap(self):
        for prices in (False, True):
            for weekly in (False, True): self.assertLessEqual(project_day(prices=prices, weekly_identity=weekly), PLAN_CAP, (prices, weekly))
    def test_worst_day_is_below_the_ledger_and_account_ceilings(self):
        worst = project_day(prices=True, weekly_identity=True); self.assertLess(worst, c.DAILY_TARGET_CEILING); self.assertLessEqual(worst, c.ACCOUNT_WORST)
    def test_projection_fails_when_a_partition_balloons(self):
        self.assertGreater(project_day(prices=True, weekly_identity=True) + 10 * len(pub.PRICE_MARKETS) * c.RETRY_ATTEMPTS * c.SCHEDULED_MAX, PLAN_CAP)
    def test_v354_enforced_limit_is_549_and_covers_the_projected_worst_day(self):
        self.assertEqual((c.PUT_DAILY_LIMIT, c.PUT_LEDGER_CAP), (549, 600)); self.assertLessEqual(project_day(prices=True, weekly_identity=True), c.PUT_DAILY_LIMIT)
    def test_render_check_nonce_put_fits_in_the_margin(self):
        self.assertLessEqual(project_day(prices=True, weekly_identity=True) + 10 * RENDER_CHECK_PUTS_PER_CALL, c.PUT_LEDGER_CAP)
    def test_budget_and_cycle_cap_agree(self):
        blobs = c.OPTION_BLOBS + c.VIEW_MODEL_BLOBS_MAX + len(pub.PRICE_MARKETS); self.assertEqual(cycle.CYCLE_BLOBS_MAX, blobs); self.assertEqual(cycle.MARKET_PUTS_MAX, blobs * c.RETRY_ATTEMPTS)
        self.assertGreaterEqual(c.NAMED_PARTITIONS_WORST["market_prices"], (c.SCHEDULED_MAX + c.RECOVERY_MAX) * len(pub.PRICE_MARKETS) * c.RETRY_ATTEMPTS); self.assertEqual(c.PRICE_MARKETS, pub.PRICE_MARKETS)
        import build_t05_prices_fx as t05; self.assertEqual(tuple(t05.COMPATIBLE_PRICE_MARKETS), c.PRICE_MARKETS)
    def test_canada_price_market_is_counted(self): self.assertIn("CANADA", pub.PRICE_MARKETS)
    def test_v347_stays_below_550_puts_a_day_with_no_extra_blob(self):
        self.assertLess(project_day(prices=True, weekly_identity=True), 550); self.assertEqual((cycle.CYCLE_BLOBS_MAX, c.PUTS_PER_CYCLE), (18, 102))
        self.assertNotIn("universe", (Path(__file__).resolve().parents[1] / "cloud/src/v213/snapshot-seal.ts").read_text(encoding="utf-8"))
    def test_v349_order_news_job_is_local_and_adds_no_put_and_no_blob(self):
        import inspect, v345_collect as offslot
        self.assertLess(project_day(prices=True, weekly_identity=True), 550); self.assertEqual((cycle.CYCLE_BLOBS_MAX, c.PUTS_PER_CYCLE, c.VIEW_MODEL_BLOBS, c.VIEW_MODEL_BLOBS_MAX), (18, 102, 3, 5)); self.assertIn("sec_filings", offslot.COLLECTOR_ORDER)
        source = inspect.getsource(offslot.collect_sec_filings); self.assertFalse(any(word in source for word in ("PUBLIC_CACHE", "wrangler", "put_ledger", "kv_put")))
        self.assertLessEqual(offslot.DEFAULT_SEC_RPS, 8.0); self.assertLessEqual(offslot.SEC_FILINGS_MAX_REQUESTS, 800)
if __name__ == "__main__": unittest.main()