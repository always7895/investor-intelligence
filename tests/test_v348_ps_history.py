"""v3.4.8 8b PS_HISTORY_SHORT: the capturer cohort's companyfacts are fetched first (the P/S band needs 2 y of quarters, not the 4 sealed ones),
and (R1 F03) a P/S band too wide to show is rejected with its reason. Synthetic data, no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import estimate_ladders as el  # noqa: E402
import v345_collect as offslot  # noqa: E402
from test_v346_estimate_ladders import one, run  # noqa: E402
import test_v346_price_growth as pg  # noqa: E402

NOW = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc)


class CohortFirst(unittest.TestCase):
    def test_cohort_is_fetched_before_the_rolling_cursor_and_does_not_move_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "runtime"
            (root / "config").mkdir(parents=True)
            (root / "config" / "bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "x", "capturers": [{"symbol": "T9"}, {"symbol": "t7"}]}]}), encoding="utf-8")
            tickers = json.dumps({str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"N{i}"} for i in range(10)}).encode()
            seen: list[int] = []

            def fetch(url):
                if url == offslot.SEC_TICKERS_URL:
                    return tickers
                cik = int(url.rsplit("CIK", 1)[1][:10])
                seen.append(cik - 1000)
                return json.dumps({"cik": cik, "facts": {"us-gaap": {}}}).encode()

            limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None)
            res = offslot.collect_sec_companyfacts(root, NOW, fetch=fetch, limiter=limiter, batch_size=4)
            self.assertEqual(sorted(seen[:2]), [7, 9])                      # cohort first (CIK order), then the CIKs without a PIT record in CIK order
            self.assertEqual(seen[2:], [0, 1])
            self.assertEqual(res["fetched"], 4)
            self.assertEqual(offslot.load_fresh_cache(root, "sec_companyfacts", NOW)["payload"]["cursor"], 0)   # neither the cohort nor the missing-record queue moves the rotating cursor
            seen.clear()
            offslot.collect_sec_companyfacts(root, NOW, fetch=fetch, limiter=limiter, batch_size=4)
            self.assertEqual(seen, [2, 3, 4, 5])                            # fresh cohort files cost no request

    def test_size_eviction_under_the_cap_never_removes_a_cohort_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "runtime"
            (root / "config").mkdir(parents=True)
            (root / "config" / "bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "x", "capturers": [{"symbol": "T9"}, {"symbol": "T7"}]}]}), encoding="utf-8")
            tickers = json.dumps({str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"N{i}"} for i in range(10)}).encode()

            def fetch(url):
                if url == offslot.SEC_TICKERS_URL:
                    return tickers
                cik = int(url.rsplit("CIK", 1)[1][:10])
                return json.dumps({"cik": cik, "facts": {"us-gaap": {}}}).encode()

            limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None)
            res = offslot.collect_sec_companyfacts(root, NOW, fetch=fetch, limiter=limiter, batch_size=6, cache_max_bytes=1)
            files = {p.name for p in (offslot.companyfacts_cache_dir(root) / "ciks").glob("CIK*.json")}
            self.assertEqual(files, {"CIK0000001007.json", "CIK0000001009.json"})   # the 4 non-cohort files went, the 2 cohort files stayed
            self.assertEqual(res["cached_count"], 2)


class SpreadReject(unittest.TestCase):
    def inp(self):
        qs, rows = pg.PriceGrowth.long_series(drift=0.01)
        return one(quarters=qs, price={"last": rows[-1][1], "ccy": "USD", "closes": rows, "shares_common": 1e9})

    def test_a_band_too_wide_to_show_is_rejected_with_its_reason_and_no_narrower_fallback(self):
        spread = run(self.inp())["px"]["h12"][2] - run(self.inp())["px"]["h12"][0]
        with mock.patch.object(el, "PX_SPREAD_MAX", spread - 1):
            self.assertEqual(run(self.inp())["px"], {"v": None, "reason": el.PX_SPREAD_REASON})

    def test_a_quoted_name_with_short_history_does_not_say_no_quote(self):
        short = run(one(price={"last": 100.0, "ccy": "USD", "closes": pg.PriceGrowth.long_series(drift=0.01)[1][-20:], "shares_common": 1e9}))["px"]
        self.assertEqual((short["why"], short["band"]["why"]), ("PS_HISTORY_SHORT", "P/S歷史不足，無股價回測"))


if __name__ == "__main__":
    unittest.main()
