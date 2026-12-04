"""v3.5.1-r U1: PIT SEC universe on fixtures (every bucket, dedupe, lookahead trap, order invariance). No network."""
from __future__ import annotations

import json, sys, unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import universe_pit as pit  # noqa: E402

ASOF = date(2024, 3, 1)
def facts(*filings): return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [{"end": "2023-12-31", "val": 1, "form": f, "filed": fl} for fl, f in filings]}}}}}
def line(cik, ticker, exchange="Nasdaq", name=None): return {"cik": cik, "ticker": ticker, "name": name or f"Co {cik}", "exchange": exchange}
LINES = [line(1, "AAA"), line(2, "BBB", "NYSE"), line(2, "BBB-WS", "NYSE"), line(3, "CCC-U"), line(3, "CCC-WS"), line(4, "DDD", "OTC"), line(14, "NNN", "Frankfurt"), line(5, "EEE"), line(6, "FFF", name="Alpha Growth ETF"), line(7, "GGG", name="Permian Royalty Trust"), line(8, "HHH"), line(9, "III"), line(10, "JJJ", "NYSE"), line(11, "KKK"), line(11, "KKK-B"), line(12, "LLL"), line(13, "MMM")]
SIC = {5: "6770", 6: None}
FILINGS = {1: [("2023-02-24", "10-K"), ("2024-02-20", "10-K")], 2: [("2020-05-01", "10-Q")], 3: [("2020-05-01", "10-Q")], 5: [("2021-05-01", "10-Q")], 6: [("2021-05-01", "10-Q")], 7: [("2021-05-01", "10-Q")], 8: None, 9: [("2024-03-05", "10-K")], 10: [("2023-04-20", "20-F")], 11: [("2022-05-01", "10-Q")], 12: [], 13: [("2023-03-30", "20-F"), ("2024-03-04", "10-K")]}

class UniverseTests(unittest.TestCase):
    def setUp(self): self.out = pit.build(ASOF, LINES, FILINGS, SIC); self.by_cik = {m["cik"]: m for m in self.out["members"]}
    def test_buckets_derives_filers_lookahead_and_invariance(self):
        r = self.out["receipt"]
        self.assertEqual((r["n_total"], sorted(self.by_cik), r["n_eligible"] + sum(r["buckets"].values())), (14, [1, 2, 10, 11, 13], r["n_total"]))
        self.assertEqual(r["buckets"], {"NOT_US_LISTED": 1, "OTC_EXCLUDED": 1, "NO_COMMON_LINE": 1, "SPAC_SHELL": 1, "FUND": 1, "TRUST": 1, "NO_COMPANYFACTS": 2, "NOT_YET_FILED_AT_ASOF": 1})
        self.assertEqual((self.by_cik[2]["lines"], self.by_cik[11]["lines"], r["multi_line_ciks"], r["derivative_lines_dropped"]), (["BBB"], ["KKK", "KKK-B"], 1, 3))
        self.assertTrue(pit.is_derivative("ABCDW", ["ABCD", "ABCDW"]) and not pit.is_derivative("BRK-B", ["BRK-A", "BRK-B"]))
        self.assertEqual((self.by_cik[1]["filer"], self.by_cik[10]["filer"], self.by_cik[13]["filer"]), ("DOMESTIC", "FPI", "FPI"))
        one, filed = [line(9, "III")], {9: [("2024-03-01", "10-K")]}
        self.assertEqual((pit.build(date(2024, 3, 1), one, filed, {})["receipt"]["buckets"]["NOT_YET_FILED_AT_ASOF"], pit.build(date(2024, 3, 3), one, filed, {})["receipt"]["n_eligible"], pit.build(date(2024, 3, 4), one, filed, {})["receipt"]["n_eligible"], pit.build(date(2024, 3, 1), one, {9: [("2024-02-29", "10-K")]}, {})["receipt"]["n_eligible"]), (1, 0, 1, 1))
        later = {**FILINGS, 9: FILINGS[9] + [("2030-01-01", "10-K")], 1: FILINGS[1] + [("2031-02-02", "20-F")]}
        self.assertEqual((pit.build(ASOF, LINES, later, SIC), pit.build(ASOF, list(reversed(LINES)), FILINGS, SIC)), (self.out, self.out))
    def test_backtest_members_and_unlisted_and_listing_evidence(self):
        legacy = [{"cik": 101, "ticker": "GONE", "name": "Gone Corp"}, {"cik": 102, "ticker": "OLDX", "name": "Too Old Inc"}, {"cik": 103, "ticker": None, "name": "No Ticker Inc"},
                  {"cik": 104, "ticker": "AAA", "name": "Reuse Corp"}, {"cik": 105, "ticker": "BLNK", "name": "Blank Check Acquisition"}, {"cik": 106, "ticker": "NOFILE", "name": "No Facts Inc"}, {"cik": 1, "ticker": "AAA", "name": "Co 1"}]
        filings = {**FILINGS, 101: [("2023-11-30", "10-K")], 102: [("2019-01-05", "10-K")], 103: [("2024-01-05", "10-Q")], 104: [("2024-01-05", "10-Q")], 105: [("2024-01-05", "10-Q")], 106: None}
        out = pit.build(ASOF, LINES, filings, {**SIC, 105: "6770"}, legacy)
        self.assertEqual([m for m in out["members"] if m.get("bt")], [{"cik": 101, "name": "Gone Corp", "filer": "DOMESTIC", "lines": ["GONE"], "bt": True}, {"cik": 103, "name": "No Ticker Inc", "filer": "DOMESTIC", "lines": [], "bt": True}, {"cik": 104, "name": "Reuse Corp", "filer": "DOMESTIC", "lines": [], "bt": True}])
        self.assertEqual(out["receipt"]["legacy"], {"n_total": 8, "n_members": 3, "buckets": {"SPAC_SHELL": 1, "FUND": 0, "TRUST": 0, "NO_LISTING_IN_WINDOW": 0, "OUTSIDE_WINDOW": 4}, "no_ticker": 2, "ticker_reused": 1, "own_ticker_unlisted": 0, "spac_name_only": 0})
        self.assertEqual((out["receipt"]["n_eligible"], [m for m in out["members"] if not m.get("bt")], pit.build(ASOF, LINES, filings, SIC, [{"cik": 101, "ticker": "GONE", "name": "G"}])["members"][-1]["bt"]), (self.out["receipt"]["n_eligible"], self.out["members"], True))
        early = pit.build(date(2023, 11, 30), LINES, filings, SIC, legacy[:1])["receipt"]["legacy"]
        self.assertEqual((early["n_members"], early["buckets"]["OUTSIDE_WINDOW"]), (0, 3))
        ulines = [line(1, "AAA", name="Alive Inc"), line(2, "FAIL", "OTC", "Failed Corp"), line(3, "GONE", "", "Gone Corp"), line(4, "DARK", "OTC", "Dark Corp"), line(5, "BLNK", "OTC", "Blue Acquisition Corp")]
        ufil = {1: [("2026-08-01", "10-Q")], 2: [("2025-03-03", "10-K")], 3: [("2025-03-03", "10-K")], 4: [("2019-03-01", "10-K")], 5: [("2025-03-03", "10-K")]}
        uout = pit.build(date(2026, 11, 29), ulines, ufil, {}); ubt = {m["cik"]: m for m in uout["members"] if m.get("bt")}
        self.assertEqual((sorted(ubt), ubt[2]["lines"], ubt[2]["own"], ubt[3]["lines"], uout["receipt"]["buckets"]["OTC_EXCLUDED"], uout["receipt"]["buckets"]["NOT_US_LISTED"], uout["receipt"]["survivorship"], [m["cik"] for m in uout["members"] if not m.get("bt")]), ([2, 3], ["FAIL"], True, ["GONE"], 3, 1, "CURRENT_LIST_PLUS_FULL_INDEX_PLUS_UNLISTED_AS_BACKTEST_ONLY", [1]))
        self.assertEqual(uout["receipt"]["legacy"], {"n_total": 4, "n_members": 2, "buckets": {"SPAC_SHELL": 1, "FUND": 0, "TRUST": 0, "NO_LISTING_IN_WINDOW": 0, "OUTSIDE_WINDOW": 1}, "no_ticker": 0, "ticker_reused": 0, "own_ticker_unlisted": 2, "spac_name_only": 1})
        xlines = [line(1, "AAA", name="Alive Inc"), line(2, "FAIL", "OTC", "Failed Corp"), line(3, "PNYX", "OTC", "Penny Corp"), line(4, "OLD", "OTC", "Old Corp"), line(6, "NEW", "OTC", "Not Looked Up Corp")]
        xleg = [{"cik": 8, "ticker": "GONE", "name": "Gone Corp"}, {"cik": 9, "ticker": None, "name": "Never Listed Inc"}]
        xfil = {c: [("2025-03-03", "10-K")] for c in (1, 2, 3, 4, 6, 8, 9)}; asof2 = date(2026, 11, 29)
        xout = pit.build(asof2, xlines, xfil, {}, xleg, {2: "2026-03-02", 3: None, 4: "2022-05-01", 8: "2025-09-30", 9: None})
        xbt = {m["cik"]: m for m in xout["members"] if m.get("bt")}
        self.assertEqual((sorted(xbt), xbt[2]["xd"], xbt[8]["xd"], "xd" in xbt[6], xout["receipt"]["legacy"]["buckets"]["NO_LISTING_IN_WINDOW"], xout["receipt"]["legacy"]["n_total"], pit.build(asof2, xlines, xfil, {}, xleg)["receipt"]["legacy"]["n_members"]), ([2, 6, 8], "2026-03-02", "2025-09-30", False, 3, 6, 6))
    def test_spac_rules_and_parsers(self):
        for n in ("Example Acquisition Corp", "Capital Acquisition Corp II", "Hennessy Capital Acquisition Corp. IV", "Foo SPAC Inc", "Blank Check Holdings", "Blank-Check Co"):
            self.assertEqual(pit.structural_bucket(n, None), "SPAC_SHELL", n)
        for n in ("Alive Inc", "Acme Acquisitions Group", "Nvidia Corp", "Merger Mill Systems"): self.assertIsNone(pit.structural_bucket(n, None), n)
        self.assertEqual((pit.structural_bucket("Plain Co", "6770"), pit.structural_bucket("Acquisition Holdings Inc", "7372"), pit.structural_bucket("Mergers Acquisition Corp", "3674"), pit.structural_bucket("Example Acquisition Corp", "")), ("SPAC_SHELL", None, None, "SPAC_SHELL"))
        sl = [line(1, "AAA", name="Alive Inc"), line(2, "ACQH", name="Acquisition Holdings Inc"), line(3, "BLNK", name="Blank Check Corp"), line(4, "SHEL", name="Plain Shell Co")]
        sout = pit.build(ASOF, sl, {c: [("2024-01-05", "10-K")] for c in (1, 2, 3, 4)}, {2: "7372", 4: "6770"})
        lout = pit.build(ASOF, LINES, FILINGS, SIC, [{"cik": 77, "ticker": "SPCX", "name": "Example Acquisition Corp"}])
        self.assertEqual((sout["receipt"]["buckets"]["SPAC_SHELL"], sout["receipt"]["spac_name_only"], sout["receipt"]["n_eligible"], lout["receipt"]["legacy"]["buckets"]["SPAC_SHELL"], 77 in [m["cik"] for m in lout["members"]]), (2, 1, 2, 1, False))
        raw = json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": [[5, "Beta", "bb", "NYSE"], [1, "Alpha", "AA", "Nasdaq"], ["x", "Bad", "ZZ", "NYSE"], [1, "Alpha", "AA", "Nasdaq"]]}).encode()
        self.assertEqual(([x["ticker"] for x in pit.parse_exchange_lines(raw)], pit.filing_index(facts(("2023-02-01", "10-K/A"), ("2023-05-01", "8-K"), ("bad", "10-Q"))), pit.filing_index(None)), (["AA", "BB"], [("2023-02-01", "10-K")], []))
        with self.assertRaises(ValueError): pit.parse_exchange_lines(b'{"fields":["cik"],"data":[]}')

if __name__ == "__main__": unittest.main()
