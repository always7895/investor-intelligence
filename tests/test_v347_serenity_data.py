"""v3.4.7 T09a: survivorship-safe universe, 424B5/S-3 dilution parser and thesis-killer flags. Synthetic inputs, no network."""
from __future__ import annotations

import gzip
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import serenity_data_t09a as t09  # noqa: E402

MASTER = "\n".join([
    "Description: Master Index of EDGAR Dissemination Feed", "CIK|Company Name|Form Type|Date Filed|Filename", "-" * 40,
    "100|ALIVE CORP|10-K|2020-02-20|edgar/data/100/a.txt",
    "100|ALIVE CORP|10-Q|2024-08-01|edgar/data/100/b.txt",
    "200|DEAD CORP|10-K|2019-03-01|edgar/data/200/a.txt",
    "200|DEAD CORP|10-Q|2021-11-05|edgar/data/200/b.txt",
    "200|DEAD CORP|25-NSE|2022-02-14|edgar/data/200/c.txt",
    "300|GHOST CORP|10-K|2019-03-01|edgar/data/300/a.txt",
    "400|SHELLED CORP|10-Q|2021-05-01|edgar/data/400/a.txt",
    "400|SHELLED CORP|15-12G|2021-09-01|edgar/data/400/b.txt",
    "400|SHELLED CORP|424B5|2021-06-01|edgar/data/400/c.txt",
    "500|NOISE INC|SC 13G|2021-06-01|edgar/data/500/a.txt",
]).encode()


class UniverseTests(unittest.TestCase):
    def archive(self):
        return t09.build_archive(t09.parse_master_index(gzip.compress(MASTER)))

    def test_index_keeps_only_forms_of_interest_and_reads_gzip(self):
        rows = t09.parse_master_index(MASTER)
        self.assertEqual(len(rows), 9)
        self.assertNotIn(500, {r[0] for r in rows})

    def test_delisted_company_is_a_member_before_its_form_25_and_gone_after(self):
        archive = self.archive()
        self.assertIn("200", t09.universe_as_of(archive, "2021-12-31"))     # a today's-ticker-file universe would have lost it
        self.assertNotIn("200", t09.universe_as_of(archive, "2022-02-14"))  # the terminal day itself is outside
        self.assertNotIn("400", t09.universe_as_of(archive, "2021-09-30"))  # 15-12G on 2021-09-01
        self.assertIn("400", t09.universe_as_of(archive, "2021-08-31"))

    def test_silent_filers_age_out_after_550_days(self):
        archive = self.archive()
        self.assertIn("300", t09.universe_as_of(archive, "2020-08-31"))
        self.assertNotIn("300", t09.universe_as_of(archive, "2021-09-30"))
        self.assertIn("100", t09.universe_as_of(archive, "2024-12-31"))
        self.assertNotIn("100", t09.universe_as_of(archive, "2018-12-31"))  # not yet filed

    def test_outcome_of_a_member_and_survivor_share(self):
        archive = self.archive()
        self.assertEqual(t09.terminal_within(archive["200"], "2021-12-31", 90)["kind"], "FORM_25")
        self.assertIsNone(t09.terminal_within(archive["200"], "2021-12-31", 30))
        report = t09.survivorship_report(archive, "2020-06-30", {"100"})
        self.assertEqual((report["members"], report["still_listed_today"], report["gone_since"]), (3, 1, 2))
        self.assertAlmostEqual(report["survivor_share"], 0.3333, places=4)


class DilutionTests(unittest.TestCase):
    ATM = ("<p>We entered into an Equity Distribution Agreement with the Agent under which we may sell, at-the-market, shares of common stock "
           "having an aggregate offering price of up to $250.0 million. The conversion price of the notes will be a variable conversion price "
           "equal to 85% of the lowest daily VWAP.</p>")

    def test_atm_capacity_and_toxic_terms_are_read(self):
        parsed = t09.parse_offering_text(self.ATM, "424B5")
        self.assertTrue(parsed["atm"])
        self.assertEqual(parsed["capacity_usd"], 250_000_000.0)
        self.assertEqual(parsed["toxic_terms"], ["DISCOUNT_TO_MARKET", "VARIABLE_CONVERSION"])

    def test_plain_prospectus_is_not_an_atm(self):
        parsed = t09.parse_offering_text("Underwritten public offering of 5,000,000 shares at $10.00 per share.", "424B5")
        self.assertEqual((parsed["atm"], parsed["capacity_usd"], parsed["toxic_terms"]), (False, None, []))

    def test_project_thresholds_decide_block_overhang_and_unknown(self):
        atm = {"atm": True, "capacity_usd": 250e6, "toxic_terms": []}
        self.assertEqual(t09.dilution_flags([atm], 400e6, None)["flags"], ["ATM_BLOCK"])          # 62.5 % >= 50 %
        self.assertEqual(t09.dilution_flags([atm], 4e9, None)["flags"], ["ATM_OVERHANG"])         # 6.25 % >= 5 %
        self.assertEqual(t09.dilution_flags([atm], 40e9, None)["flags"], [])                      # 0.6 %
        self.assertEqual(t09.dilution_flags([atm], None, None)["flags"], ["ATM_CAPACITY_UNKNOWN"])  # never scored as safe
        self.assertEqual(t09.dilution_flags([], 1e9, 0.21)["flags"], ["SHARES_BROKEN"])
        toxic = {"atm": False, "capacity_usd": None, "toxic_terms": ["RESET_PROVISION"]}
        self.assertEqual(t09.dilution_flags([toxic], 1e9, 0.0)["flags"], ["TOXIC_FINANCING"])


class KillerTests(unittest.TestCase):
    ROWS = [{"form": "8-K", "filed": "2024-03-01", "items": "3.01,9.01"}, {"form": "8-K", "filed": "2024-05-01", "items": "2.02"},
            {"form": "NT 10-Q", "filed": "2024-08-15", "items": ""}, {"form": "8-K", "filed": "2022-01-01", "items": "4.02"},
            {"form": "25-NSE", "filed": "2025-01-10", "items": ""}]

    def test_flags_are_dated_and_windowed(self):
        self.assertEqual(t09.killer_flags(self.ROWS, "2024-09-30"), ["LATE_FILING_NOTICE", "LISTING_DEFICIENCY"])
        self.assertEqual(t09.killer_flags(self.ROWS, "2025-04-01"), ["DELISTING_OR_DEREGISTRATION", "LATE_FILING_NOTICE"])  # the 2024-03 item left the 365-day window
        self.assertEqual(t09.killer_flags(self.ROWS, "2021-06-30"), [])   # nothing of the future leaks into an earlier as-of
        self.assertEqual(t09.killer_flags(self.ROWS, "2022-06-30"), ["NON_RELIANCE_ON_FINANCIALS"])

    def test_offering_proxy_counts_the_year_before_asof(self):
        archive = t09.build_archive(t09.parse_master_index(MASTER))
        self.assertEqual(t09.offering_count(archive["400"], "2021-12-31"), 1)
        self.assertEqual(t09.offering_count(archive["400"], "2022-07-01"), 0)


if __name__ == "__main__":
    unittest.main()
