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

    def test_backtest_only_members_carry_the_last_ticker_and_are_counted_apart(self):
        legacy = [{"cik": 101, "ticker": "GONE", "name": "Gone Corp"},                 # filed 10-K inside the window, no current ticker
                  {"cik": 102, "ticker": "OLDX", "name": "Too Old Inc"},               # last filing before the 3y window
                  {"cik": 103, "ticker": None, "name": "No Ticker Inc"},
                  {"cik": 104, "ticker": "AAA", "name": "Reuse Corp"},                 # AAA now belongs to CIK 1
                  {"cik": 105, "ticker": "BLNK", "name": "Blank Check Acquisition"},   # SPAC by SIC
                  {"cik": 106, "ticker": "NOFILE", "name": "No Facts Inc"},
                  {"cik": 1, "ticker": "AAA", "name": "Co 1"}]                          # has a current line: not a legacy name
        filings = {**FILINGS, 101: [("2023-11-30", "10-K")], 102: [("2019-01-05", "10-K")], 103: [("2024-01-05", "10-Q")], 104: [("2024-01-05", "10-Q")],
                   105: [("2024-01-05", "10-Q")], 106: None}
        out = pit.build(ASOF, LINES, filings, {**SIC, 105: "6770"}, legacy)
        bt = [m for m in out["members"] if m.get("bt")]
        self.assertEqual(bt, [{"cik": 101, "name": "Gone Corp", "filer": "DOMESTIC", "lines": ["GONE"], "bt": True},
                              {"cik": 103, "name": "No Ticker Inc", "filer": "DOMESTIC", "lines": [], "bt": True},      # a member without a price line: PRICE_MISSING later
                              {"cik": 104, "name": "Reuse Corp", "filer": "DOMESTIC", "lines": [], "bt": True}])        # AAA belongs to CIK 1 now: never priced as this CIK
        self.assertEqual(out["receipt"]["legacy"], {"n_total": 8, "n_members": 3, "buckets": {"SPAC_SHELL": 1, "FUND": 0, "TRUST": 0, "NO_LISTING_IN_WINDOW": 0, "OUTSIDE_WINDOW": 4}, "no_ticker": 2, "ticker_reused": 1, "own_ticker_unlisted": 0, "spac_name_only": 0})   # + the OTC and the Frankfurt CIK of LINES: no filing in the window
        self.assertEqual(out["receipt"]["n_eligible"], self.out["receipt"]["n_eligible"])   # the current-list counts are untouched
        self.assertEqual([m for m in out["members"] if not m.get("bt")], self.out["members"])
        self.assertEqual(pit.build(ASOF, LINES, filings, SIC, [{"cik": 101, "ticker": "GONE", "name": "G"}])["members"][-1]["bt"], True)
        early = pit.build(date(2023, 11, 30), LINES, filings, SIC, legacy[:1])["receipt"]["legacy"]   # filed that day: usable only the next business day
        self.assertEqual((early["n_members"], early["buckets"]["OUTSIDE_WINDOW"]), (0, 3))   # GONE, and the OTC and Frankfurt CIKs of LINES (no filing)

    def test_a_cik_in_todays_list_with_only_otc_or_blank_exchange_lines_that_still_files_is_a_backtest_member_with_its_own_ticker(self):
        lines = [{"cik": 1, "ticker": "AAA", "name": "Alive Inc", "exchange": "Nasdaq"}, {"cik": 2, "ticker": "FAIL", "name": "Failed Corp", "exchange": "OTC"},
                 {"cik": 3, "ticker": "GONE", "name": "Gone Corp", "exchange": ""}, {"cik": 4, "ticker": "DARK", "name": "Dark Corp", "exchange": "OTC"},
                 {"cik": 5, "ticker": "BLNK", "name": "Blue Acquisition Corp", "exchange": "OTC"}]
        filings = {1: [("2026-08-01", "10-Q")], 2: [("2025-03-03", "10-K")], 3: [("2025-03-03", "10-K")], 4: [("2019-03-01", "10-K")], 5: [("2025-03-03", "10-K")]}
        out = pit.build(date(2026, 11, 29), lines, filings, {})
        bt = {m["cik"]: m for m in out["members"] if m.get("bt")}
        self.assertEqual(sorted(bt), [2, 3])
        self.assertEqual((bt[2]["lines"], bt[2]["own"], bt[3]["lines"]), (["FAIL"], True, ["GONE"]))        # own ticker kept, never read as a reuse
        self.assertEqual(out["receipt"]["buckets"]["OTC_EXCLUDED"], 3)                                         # the current-universe buckets are unchanged
        self.assertEqual(out["receipt"]["buckets"]["NOT_US_LISTED"], 1)
        self.assertEqual(out["receipt"]["legacy"], {"n_total": 4, "n_members": 2, "buckets": {"SPAC_SHELL": 1, "FUND": 0, "TRUST": 0, "NO_LISTING_IN_WINDOW": 0, "OUTSIDE_WINDOW": 1}, "no_ticker": 0, "ticker_reused": 0, "own_ticker_unlisted": 2, "spac_name_only": 1})
        self.assertEqual(out["receipt"]["survivorship"], "CURRENT_LIST_PLUS_FULL_INDEX_PLUS_UNLISTED_AS_BACKTEST_ONLY")
        self.assertEqual([m["cik"] for m in out["members"] if not m.get("bt")], [1])

    def test_r24_02_a_backtest_member_needs_exchange_listing_evidence_inside_the_window_and_stops_at_its_delisting_day(self):
        lines = [{"cik": 1, "ticker": "AAA", "name": "Alive Inc", "exchange": "Nasdaq"}, {"cik": 2, "ticker": "FAIL", "name": "Failed Corp", "exchange": "OTC"},
                 {"cik": 3, "ticker": "PNYX", "name": "Penny Corp", "exchange": "OTC"}, {"cik": 4, "ticker": "OLD", "name": "Old Corp", "exchange": "OTC"},
                 {"cik": 6, "ticker": "NEW", "name": "Not Looked Up Corp", "exchange": "OTC"}]
        filings = {c: [("2025-03-03", "10-K")] for c in (1, 2, 3, 4, 6)}
        legacy = [{"cik": 8, "ticker": "GONE", "name": "Gone Corp"}, {"cik": 9, "ticker": None, "name": "Never Listed Inc"}]
        filings.update({8: [("2025-03-03", "10-K")], 9: [("2025-03-03", "10-K")]})
        asof = date(2026, 11, 29)
        listing = {2: "2026-03-02", 3: None, 4: "2022-05-01", 8: "2025-09-30", 9: None}   # 3, 9: looked up, no exchange form; 4: delisted before the window; 6: not looked up yet
        out = pit.build(asof, lines, filings, {}, legacy, listing)
        bt = {m["cik"]: m for m in out["members"] if m.get("bt")}
        self.assertEqual(sorted(bt), [2, 6, 8])
        self.assertEqual((bt[2]["xd"], bt[8]["xd"], "xd" in bt[6]), ("2026-03-02", "2025-09-30", False))   # the membership ends on xd; a pending member has none
        self.assertEqual(out["receipt"]["legacy"]["buckets"]["NO_LISTING_IN_WINDOW"], 3)                    # PNYX (always OTC), Old Corp (window), Never Listed Inc
        self.assertEqual(out["receipt"]["legacy"]["n_total"], 6)
        self.assertEqual(pit.build(asof, lines, filings, {}, legacy)["receipt"]["legacy"]["n_members"], 6)   # without evidence nobody is dropped (not looked up yet)

    def test_spac_names_are_excluded_without_a_sic_and_ordinary_names_are_not(self):
        for name in ("Example Acquisition Corp", "Capital Acquisition Corp II", "Hennessy Capital Acquisition Corp. IV", "Foo SPAC Inc", "Blank Check Holdings", "Blank-Check Co"):
            self.assertEqual(pit.structural_bucket(name, None), "SPAC_SHELL", name)
        for name in ("Alive Inc", "Acme Acquisitions Group", "Nvidia Corp", "Merger Mill Systems"):
            self.assertIsNone(pit.structural_bucket(name, None), name)
        self.assertEqual(pit.structural_bucket("Plain Co", "6770"), "SPAC_SHELL")

    def test_r24_06_the_name_rule_is_only_the_fallback_for_a_missing_sic_and_its_hits_are_counted(self):
        self.assertIsNone(pit.structural_bucket("Acquisition Holdings Inc", "7372"))             # a real SIC says operating company: the wording is not read
        self.assertIsNone(pit.structural_bucket("Mergers Acquisition Corp", "3674"))
        self.assertEqual(pit.structural_bucket("Example Acquisition Corp", ""), "SPAC_SHELL")     # no SIC (empty counts as missing): the wording decides
        lines = [{"cik": 1, "ticker": "AAA", "name": "Alive Inc", "exchange": "Nasdaq"}, {"cik": 2, "ticker": "ACQH", "name": "Acquisition Holdings Inc", "exchange": "Nasdaq"},
                 {"cik": 3, "ticker": "BLNK", "name": "Blank Check Corp", "exchange": "Nasdaq"}, {"cik": 4, "ticker": "SHEL", "name": "Plain Shell Co", "exchange": "Nasdaq"}]
        filings = {c: [("2024-01-05", "10-K")] for c in (1, 2, 3, 4)}
        out = pit.build(ASOF, lines, filings, {2: "7372", 4: "6770"})                              # 2: operating (SIC), 3: SPAC by name only, 4: SPAC by SIC
        self.assertEqual((out["receipt"]["buckets"]["SPAC_SHELL"], out["receipt"]["spac_name_only"], out["receipt"]["n_eligible"]), (2, 1, 2))
        out = pit.build(ASOF, LINES, FILINGS, SIC, [{"cik": 77, "ticker": "SPCX", "name": "Example Acquisition Corp"}])
        self.assertEqual(out["receipt"]["legacy"]["buckets"]["SPAC_SHELL"], 1)
        self.assertNotIn(77, [m["cik"] for m in out["members"]])                                              # a liquidated SPAC is a counted exclusion, not a member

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
