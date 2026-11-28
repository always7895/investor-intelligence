"""v3.4.8 (8a): the T05 quote (price, date, market cap, 6M/1Y) is sealed per Top20 row and company card inside the existing view-model blobs
(no new blob), with a named reason when there is none; the SEC report itself keeps price_state NO_QUOTE. Synthetic price cache, no network."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import v345_view_models as vm  # noqa: E402
from test_v35_kv_budget import PLAN_CAP, project_day  # noqa: E402

NOW = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)
REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
TICKERS = [str(r["ticker"]).upper() for r in REPORT["universe"]]


def quoted(price=40.9, **extra):
    return {"price_state": "QUOTED", "price": price, "currency": "USD", "asof": "2026-11-27", "market_cap_usd": 3.7e9, "ret_6m": 0.123456, "ret_1y": -0.4567, **extra}


def doc(symbols, age=timedelta(hours=1)):
    return {"schema": "x", "generated_at": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ"), "symbols": symbols}


class QuoteMap(unittest.TestCase):
    def test_compact_quote_is_percent_with_one_decimal_and_integer_market_cap(self):
        self.assertEqual(vm.compact_quote(quoted()), {"p": 40.9, "c": "USD", "d": "2026-11-27", "mc": 3700000000, "r6": 12.3, "r1": -45.7})
        self.assertEqual(vm.compact_quote(quoted(market_cap_usd=None, ret_6m=float("nan"))), {"p": 40.9, "c": "USD", "d": "2026-11-27", "r1": -45.7})   # a missing field is absent, never zero
        for bad in (None, {}, {"price_state": "NO_QUOTE"}, quoted(price=0), quoted(price="x"), {**quoted(), "asof": None} and {"price_state": "QUOTED", "price": 1.0}):
            self.assertIsNone(vm.compact_quote(bad))

    def test_map_names_the_reason_and_needs_a_fresh_document(self):
        symbols = {"AAA": quoted(), "BBB": {"price_state": "NO_QUOTE", "status": "QUARANTINED", "reason": "OUTLIER_MOVE_GT_60PCT_NO_SPLIT_EXTRA_LONG_TEXT_HERE"}}
        out = vm.quote_map(doc(symbols), ["aaa", "BBB", "CCC"], NOW)
        self.assertEqual(out["AAA"]["q"]["p"], 40.9)
        self.assertEqual(len(out["BBB"]["nq"]), 40)
        self.assertEqual(out["CCC"], {"nq": "NOT_IN_PRICE_CACHE"})
        for stale in (doc(symbols, timedelta(days=4, minutes=1)), doc(symbols, timedelta(hours=-1)), {"symbols": symbols}, None, {"generated_at": "x", "symbols": {}}):
            self.assertIsNone(vm.quote_map(stale, ["AAA"], NOW))

    def test_a_symbol_whose_last_bar_is_older_than_7_days_is_not_a_current_quote(self):   # R1 F04 (the age counts from midnight of the bar date)
        out = vm.quote_map(doc({"AAA": quoted(asof="2026-11-22"), "BBB": quoted(asof="2026-11-21"), "CCC": quoted(asof="bad")}), ["AAA", "BBB", "CCC"], NOW)
        self.assertEqual(out["AAA"]["q"]["d"], "2026-11-22")
        self.assertEqual(out["BBB"], {"nq": "QUOTE_STALE"})
        self.assertEqual(out["CCC"], {"nq": "NO_QUOTE"})


class Sealed(unittest.TestCase):
    def lazy(self, quotes):
        return vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, quotes=quotes)

    def test_rows_and_cards_carry_q_or_nq_in_the_same_two_blobs(self):
        symbols = {t: quoted() for t in TICKERS[:-1]}
        quotes = vm.quote_map(doc(symbols), TICKERS, NOW)
        plain, rich = self.lazy(None), self.lazy(quotes)
        self.assertEqual(set(plain), set(rich))                       # no new blob, no new PUT
        self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in rich.values()))
        top = json.loads(rich[vm.VM_TOP20_KEY])
        self.assertEqual(top["price_state"], "NO_QUOTE")              # the report-level literal is unchanged (a v3.4.7 Worker still parses it)
        self.assertTrue(all(r["price_state"] == "NO_QUOTE" for r in top["rows"]))
        cards = json.loads(rich[vm.VM_COMPANY_KEY])["cards"]
        self.assertEqual(sum("q" in c for c in cards.values()), len(TICKERS) - 1)
        self.assertEqual(cards[TICKERS[-1]]["nq"], "NOT_IN_PRICE_CACHE")
        self.assertFalse(any("q" in c or "nq" in c for c in json.loads(plain[vm.VM_COMPANY_KEY])["cards"].values()))   # no document: the v3.4.7 shape
        self.assertLessEqual(project_day(prices=True, weekly_identity=True), PLAN_CAP)
        self.assertEqual(rich, self.lazy(vm.quote_map(doc(symbols), TICKERS, NOW)))   # idempotent

    def test_quotes_are_dropped_first_when_the_blob_would_not_fit(self):
        huge = {t: {"q": {"p": 1.0, "c": "USD", "d": "2026-11-27", "pad": "x" * 6000}} for t in TICKERS}
        self.assertEqual(self.lazy(huge), self.lazy(None))


if __name__ == "__main__":
    unittest.main()
