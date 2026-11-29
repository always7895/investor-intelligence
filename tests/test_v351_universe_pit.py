"""v3.5.1-r U1: PIT SEC universe on fixtures (every bucket, dedupe, lookahead trap, order invariance). No network."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import universe_pit as pit  # noqa: E402

ASOF = date(2024, 3, 1)


def facts(*filings):
    rows = [{"end": "2023-12-31", "val": 1, "form": form, "filed": filed} for filed, form in filings]
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}


def line(cik, ticker, exchange="Nasdaq", name=None):
    return {"cik": cik, "ticker": ticker, "name": name or f"Co {cik}", "exchange": exchange}


LINES = [
    line(1, "AAA"),                                    # domestic common
    line(2, "BBB", "NYSE"), line(2, "BBB-WS", "NYSE"),  # warrant line dropped, common kept
    line(3, "CCC-U"), line(3, "CCC-WS"),                # units and warrants only is not a common line
    line(4, "DDD", "OTC"),                             # OTC only: counted on its own
    line(14, "NNN", "Frankfurt"),                      # not US listed
    line(5, "EEE"),                                    # SPAC shell by SIC
    line(6, "FFF", name="Alpha Growth ETF"),           # fund by name
    line(7, "GGG", name="Permian Royalty Trust"),      # trust by name
    line(8, "HHH"),                                    # no companyfacts cached
    line(9, "III"),                                    # first 10-K filed after asof: lookahead trap
    line(10, "JJJ", "NYSE"),                           # foreign filer (20-F), ADR line
    line(11, "KKK"), line(11, "KKK-B"),                # two classes of one issuer: one member, two lines
    line(12, "LLL"),                                   # facts file with no 10-K/10-Q/20-F/40-F rows
    line(13, "MMM"),                                   # moved 20-F -> 10-K only after asof: still FPI at asof
]
SIC = {5: "6770", 6: None}
FILINGS = {
    1: [("2023-02-24", "10-K"), ("2024-02-20", "10-K")],
    2: [("2020-05-01", "10-Q")], 3: [("2020-05-01", "10-Q")],
    5: [("2021-05-01", "10-Q")], 6: [("2021-05-01", "10-Q")], 7: [("2021-05-01", "10-Q")],
    8: None,
    9: [("2024-03-05", "10-K")],
    10: [("2023-04-20", "20-F")],
    11: [("2022-05-01", "10-Q")],
    12: [],
    13: [("2023-03-30", "20-F"), ("2024-03-04", "10-K")],
}


class UniverseTests(unittest.TestCase):
    def setUp(self):
        self.out = pit.build(ASOF, LINES, FILINGS, SIC)
        self.by_cik = {m["cik"]: m for m in self.out["members"]}

    def test_every_cik_has_exactly_one_bucket_and_counts_add_up(self):
        r = self.out["receipt"]
        self.assertEqual(r["n_total"], 14)
        self.assertEqual(sorted(self.by_cik), [1, 2, 10, 11, 13])
        self.assertEqual(r["buckets"], {"NOT_US_LISTED": 1, "OTC_EXCLUDED": 1, "NO_COMMON_LINE": 1, "SPAC_SHELL": 1, "FUND": 1, "TRUST": 1, "NO_COMPANYFACTS": 2, "NOT_YET_FILED_AT_ASOF": 1})
        self.assertEqual(r["n_eligible"] + sum(r["buckets"].values()), r["n_total"])

    def test_derivative_lines_dropped_and_share_classes_kept_for_the_liquidity_dedupe(self):
        self.assertEqual(self.by_cik[2]["lines"], ["BBB"])
        self.assertEqual(self.by_cik[11]["lines"], ["KKK", "KKK-B"])
        self.assertEqual(self.out["receipt"]["multi_line_ciks"], 1)
        self.assertEqual(self.out["receipt"]["derivative_lines_dropped"], 3)   # BBB-WS, CCC-U, CCC-WS
        self.assertTrue(pit.is_derivative("ABCDW", ["ABCD", "ABCDW"]) and not pit.is_derivative("BRK-B", ["BRK-A", "BRK-B"]))

    def test_filer_kind_uses_only_filings_usable_at_asof(self):
        self.assertEqual(self.by_cik[1]["filer"], "DOMESTIC")
        self.assertEqual(self.by_cik[10]["filer"], "FPI")
        self.assertEqual(self.by_cik[13]["filer"], "FPI")   # the later 10-K (2024-03-04) is in the future of ASOF

    def test_lookahead_trap_a_filing_is_usable_only_from_the_next_business_day(self):
        one = [line(9, "III")]
        filed = {9: [("2024-03-01", "10-K")]}   # a Friday: usable Monday 2024-03-04
        self.assertEqual(pit.build(date(2024, 3, 1), one, filed, {})["receipt"]["buckets"]["NOT_YET_FILED_AT_ASOF"], 1)
        self.assertEqual(pit.build(date(2024, 3, 3), one, filed, {})["receipt"]["n_eligible"], 0)
        self.assertEqual(pit.build(date(2024, 3, 4), one, filed, {})["receipt"]["n_eligible"], 1)
        self.assertEqual(pit.build(date(2024, 3, 1), one, {9: [("2024-02-29", "10-K")]}, {})["receipt"]["n_eligible"], 1)

    def test_changing_data_filed_after_asof_never_changes_the_universe(self):
        later = {**FILINGS, 9: FILINGS[9] + [("2030-01-01", "10-K")], 1: FILINGS[1] + [("2031-02-02", "20-F")]}
        self.assertEqual(pit.build(ASOF, LINES, later, SIC), self.out)

    def test_input_order_does_not_matter(self):
        shuffled = pit.build(ASOF, list(reversed(LINES)), FILINGS, SIC)
        self.assertEqual(shuffled, self.out)

    def test_parse_exchange_lines_and_filing_index(self):
        raw = json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": [[5, "Beta", "bb", "NYSE"], [1, "Alpha", "AA", "Nasdaq"], ["x", "Bad", "ZZ", "NYSE"], [1, "Alpha", "AA", "Nasdaq"]]}).encode()
        self.assertEqual([x["ticker"] for x in pit.parse_exchange_lines(raw)], ["AA", "BB"])
        with self.assertRaises(ValueError):
            pit.parse_exchange_lines(b'{"fields":["cik"],"data":[]}')
        doc = facts(("2023-02-01", "10-K/A"), ("2023-05-01", "8-K"), ("bad", "10-Q"))
        self.assertEqual(pit.filing_index(doc), [("2023-02-01", "10-K")])
        self.assertEqual(pit.filing_index(None), [])


if __name__ == "__main__":
    unittest.main()
