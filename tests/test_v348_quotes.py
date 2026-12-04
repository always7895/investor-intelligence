"""v3.4.8 (8a): T05 quote sealed per Top20 row and company card inside existing view-model blobs."""
from __future__ import annotations
import json, sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import v345_view_models as vm  # noqa: E402
from test_v35_kv_budget import PLAN_CAP, project_day  # noqa: E402

NOW, REPORT = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc), json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
TICKERS = [str(r["ticker"]).upper() for r in REPORT["universe"]]
quoted = lambda price=40.9, **extra: {"price_state": "QUOTED", "price": price, "currency": "USD", "asof": "2026-11-27", "market_cap_usd": 3.7e9, "ret_6m": 0.123456, "ret_1y": -0.4567, **extra}
doc = lambda symbols, age=timedelta(hours=1): {"schema": "x", "generated_at": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ"), "symbols": symbols}

class QuoteMap(unittest.TestCase):
    def test_compact_quote_is_percent_with_one_decimal_and_integer_market_cap(self):
        self.assertEqual((vm.compact_quote(quoted()), vm.compact_quote(quoted(market_cap_usd=None, ret_6m=float("nan")))), ({"p": 40.9, "c": "USD", "d": "2026-11-27", "mc": 3700000000, "r6": 12.3, "r1": -45.7}, {"p": 40.9, "c": "USD", "d": "2026-11-27", "r1": -45.7}))
        for bad in (None, {}, {"price_state": "NO_QUOTE"}, quoted(price=0), quoted(price="x"), {"price_state": "QUOTED", "price": 1.0}): self.assertIsNone(vm.compact_quote(bad))
    def test_map_names_the_reason_and_needs_a_fresh_document(self):
        symbols = {"AAA": quoted(), "BBB": {"price_state": "NO_QUOTE", "status": "QUARANTINED", "reason": "OUTLIER_MOVE_GT_60PCT_NO_SPLIT_EXTRA_LONG_TEXT_HERE"}}
        out = vm.quote_map(doc(symbols), ["aaa", "BBB", "CCC"], NOW); self.assertEqual((out["AAA"]["q"]["p"], len(out["BBB"]["nq"]), out["CCC"]), (40.9, 40, {"nq": "NOT_IN_PRICE_CACHE"}))
        for stale in (doc(symbols, timedelta(days=4, minutes=1)), doc(symbols, timedelta(hours=-1)), {"symbols": symbols}, None, {"generated_at": "x", "symbols": {}}): self.assertIsNone(vm.quote_map(stale, ["AAA"], NOW))
    def test_a_symbol_whose_last_bar_is_older_than_7_days_is_not_a_current_quote(self):
        out = vm.quote_map(doc({"AAA": quoted(asof="2026-11-22"), "BBB": quoted(asof="2026-11-21"), "CCC": quoted(asof="bad")}), ["AAA", "BBB", "CCC"], NOW)
        self.assertEqual((out["AAA"]["q"]["d"], out["BBB"], out["CCC"]), ("2026-11-22", {"nq": "QUOTE_STALE"}, {"nq": "NO_QUOTE"}))

class Sealed(unittest.TestCase):
    lazy = lambda self, quotes: vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, quotes=quotes)
    def test_rows_and_cards_carry_q_or_nq_in_the_same_two_blobs(self):
        symbols = {t: quoted() for t in TICKERS[:-1]}; plain, rich = self.lazy(None), self.lazy(vm.quote_map(doc(symbols), TICKERS, NOW))
        self.assertEqual(set(plain), set(rich)); self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in rich.values()))
        top, cards = json.loads(rich[vm.VM_TOP20_KEY]), json.loads(rich[vm.VM_COMPANY_KEY])["cards"]
        self.assertEqual((top["price_state"], sum("q" in c for c in cards.values()), cards[TICKERS[-1]]["nq"]), ("NO_QUOTE", len(TICKERS) - 1, "NOT_IN_PRICE_CACHE"))
        self.assertTrue(all(r["price_state"] == "NO_QUOTE" for r in top["rows"])); self.assertFalse(any("q" in c or "nq" in c for c in json.loads(plain[vm.VM_COMPANY_KEY])["cards"].values()))
        self.assertLessEqual(project_day(prices=True, weekly_identity=True), PLAN_CAP); self.assertEqual(rich, self.lazy(vm.quote_map(doc(symbols), TICKERS, NOW)))
    def test_quotes_are_dropped_first_when_the_blob_would_not_fit(self):
        self.assertEqual(self.lazy({t: {"q": {"p": 1.0, "c": "USD", "d": "2026-11-27", "pad": "x" * 6000}} for t in TICKERS}), self.lazy(None))

if __name__ == "__main__": unittest.main()
