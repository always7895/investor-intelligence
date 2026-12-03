"""v3.4.7 T10: all-period 13F history, QoQ new/add/trim/exit, calls/puts, 45-day lag, the fixed 13F panel, 13D/G reconciliation and the
closed SALP-2026-07-30 review. Synthetic information tables; no network."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import leopold_13f_t10 as lp  # noqa: E402
from test_leopold_positions import ACC_A, ACC_CORZ, ACC_Q1, ACC_Q2, ACC_SHAZ, BASE, FIXTURES, INDEX, NOW, events_files, make_fetch  # noqa: E402

NS = "http://www.sec.gov/edgar/document/thirteenf/informationtable"
CUSIPS = {"AAA": "00846U101", "BBB": "037833100", "CCC": "594918104", "DDD": "67066G104"}  # real, check-digit valid CUSIPs
CMAP = {c: {"ticker": t, "issuer": t, "verification": "test", "note": ""} for t, c in CUSIPS.items()}


def table(rows):
    """rows: (ticker, shares, value, put_call or None)."""
    body = "".join(
        f"<infoTable><nameOfIssuer>{t} INC</nameOfIssuer><cusip>{CUSIPS[t]}</cusip><value>{v}</value>"
        f"<shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>"
        + (f"<putCall>{pc}</putCall>" if pc else "") + "</infoTable>" for t, s, v, pc in rows)
    return f'<informationTable xmlns="{NS}">{body}</informationTable>'.encode()


class QoqTests(unittest.TestCase):
    def test_actions(self):
        self.assertEqual([lp.qoq_action(b, a) for b, a in ((None, 10), (100, 0), (100, 150), (100, 40), (100, 100.5), (None, 0))],
                         ["NEW", "EXIT", "ADD", "TRIM", "UNCHANGED", "UNCHANGED"])

    def test_transitions_include_exits_and_options(self):
        rows = lambda *items: lp.aggregate_positions(lp.parse_info_table(table(items)), INDEX, CMAP)[0]  # noqa: E731
        before = rows(("AAA", 100, 1000, None), ("BBB", 50, 500, None), ("CCC", 10, 100, None), ("DDD", 5, 50, "Put"))
        after = rows(("AAA", 160, 1600, None), ("BBB", 20, 200, None), ("DDD", 5, 70, "Put"), ("DDD", 9, 90, "Call"), ("CCC", 10, 100, None))
        got = {r["ticker"]: r for r in lp.qoq_transitions(before, after)}
        self.assertEqual({k: v["action"] for k, v in got.items()}, {"AAA": "ADD", "BBB": "TRIM", "CCC": "UNCHANGED", "DDD": "NEW"})  # DDD: a call-only line after a put-only one is NEW
        self.assertEqual(got["DDD"]["put_before_usd"], 50.0)
        self.assertEqual((got["DDD"]["put_after_usd"], got["DDD"]["call_after_usd"]), (70.0, 90.0))
        shape = lp.qoq_transitions(rows(("AAA", 100, 1000, None), ("BBB", 10, 100, None)), rows(("AAA", 100, 900, "Call"), ("BBB", 10, 100, "Put"), ("CCC", 5, 50, "Call")))
        self.assertEqual({r["ticker"]: r["action"] for r in shape}, {"AAA": "UNCHANGED", "BBB": "EXIT", "CCC": "NEW"})  # AAA: shares -> calls on the same shares is no exit; BBB: only a put left; CCC: call-only new line
        gone = lp.qoq_transitions(before, {})
        self.assertEqual({r["ticker"] for r in gone if r["action"] == "EXIT"}, {"AAA", "BBB", "CCC"})  # DDD held only puts: not a long exit

    def test_status_follows_long_plus_call_exposure(self):
        filings = [("13F-HR", "0000000001-26-000002", "2026-08-14", "2026-06-30"), ("13F-HR", "0000000001-26-000001", "2026-05-15", "2026-03-31")]
        tables = {"0000000001-26-000001": table([("AAA", 100, 1000, None)]),
                  "0000000001-26-000002": table([("AAA", 100, 1000, None), ("CCC", 7, 70, "Call"), ("DDD", 3, 30, "Put")])}
        document = lp.build(make_fetch(filings, tables), INDEX, NOW.replace(month=11, day=28), cusip_map=CMAP, regime_events=[])
        status = {p["ticker"]: p["status"] for p in document["positions"]}
        self.assertEqual(status, {"AAA": "HELD", "CCC": "NEW", "DDD": "HELD"})   # N07: a call-only new line is NEW; a put-only line is no new exposure

    def test_lag_deadline_rolls_off_the_weekend(self):
        on_time = lp.filing_lag("2026-09-30", "2026-11-16")  # day 45 is Saturday 2026-11-14: Monday is the deadline
        self.assertEqual((on_time["deadline"], on_time["days"], on_time["late_days"], on_time["usable_from"]), ("2026-11-16", 47, 0, "2026-11-16"))
        self.assertEqual(lp.filing_lag("2026-09-30", "2026-11-17")["late_days"], 1)
        self.assertEqual(lp.filing_lag("2025-06-30", "2025-08-14")["late_days"], 0)


class HistoryTests(unittest.TestCase):
    PERIODS = [("13F-HR", "0000000001-26-000003", "2026-11-16", "2026-09-30"), ("13F-HR", "0000000001-26-000002", "2026-08-14", "2026-06-30"),
               ("13F-HR", "0000000001-26-000001", "2026-05-15", "2026-03-31")]

    def history(self, cmap=CMAP):
        tables = {"0000000001-26-000001": table([("AAA", 100, 1000, None), ("BBB", 10, 100, None), ("DDD", 4, 40, "Put")]),
                  "0000000001-26-000002": table([("AAA", 200, 2000, None), ("CCC", 7, 70, None), ("DDD", 4, 44, "Put")]),
                  "0000000001-26-000003": table([("AAA", 100, 900, None), ("CCC", 7, 70, None), ("DDD", 4, 50, "Call")])}
        fetch = make_fetch(self.PERIODS, tables)
        recent = lp._full_recent(fetch, json.loads(fetch(lp.SUBMISSIONS)), date(2026, 11, 28))
        return lp.build_history(fetch, recent, INDEX, cmap, NOW.replace(month=11, day=28))

    def test_every_period_oldest_first_with_counts_and_lag(self):
        history, by_period = self.history()
        self.assertEqual([p["period"] for p in history["periods"]], ["2026-03-31", "2026-06-30", "2026-09-30"])
        self.assertEqual(history["periods"][0]["qoq"], dict.fromkeys(("NEW", "ADD", "TRIM", "EXIT", "UNCHANGED"), 0))
        self.assertEqual(history["periods"][1]["qoq"], {"NEW": 1, "ADD": 1, "TRIM": 0, "EXIT": 1, "UNCHANGED": 1})
        self.assertEqual(history["periods"][2]["qoq"], {"NEW": 1, "ADD": 0, "TRIM": 1, "EXIT": 0, "UNCHANGED": 1})
        self.assertEqual((history["periods"][2]["put_notional_usd"], history["periods"][2]["call_notional_usd"]), (0.0, 50.0))
        self.assertEqual(history["periods"][2]["lag"]["usable_from"], "2026-11-16")
        self.assertEqual(sorted(by_period), ["2026-03-31", "2026-06-30", "2026-09-30"])

    def test_cusip_coverage_reports_every_missing_cusip(self):
        history, _ = self.history()
        self.assertTrue(history["cusip_coverage"]["map_complete"])
        partial = {k: v for k, v in CMAP.items() if k != CUSIPS["CCC"]}
        gap = self.history(partial)[0]["cusip_coverage"]
        self.assertFalse(gap["map_complete"])
        self.assertEqual([row["cusip"] for row in gap["not_in_map"]], [CUSIPS["CCC"]])

    def test_shipped_cusip_map_is_valid_and_complete_for_the_fixture_periods(self):
        cmap = lp.load_cusip_map()  # raises on a bad check digit
        rows = lp.parse_info_table((FIXTURES / "info_table_q1_trimmed.xml").read_bytes()) + lp.parse_info_table((FIXTURES / "info_table_q2_trimmed.xml").read_bytes())
        self.assertTrue(all(row["cusip"] in cmap for row in rows))
        self.assertEqual(sum(1 for entry in cmap.values() if not entry["ticker"] and not entry.get("reason")), 0)


class OwnershipTests(unittest.TestCase):
    def test_13dg_against_13f_rows(self):
        q1, q2 = (FIXTURES / "info_table_q1_trimmed.xml").read_bytes(), (FIXTURES / "info_table_q2_trimmed.xml").read_bytes()
        q3_acc = "0000000001-26-000003"
        for extra, expected in (((), "PENDING_13F"), ((("13F-HR", q3_acc, "2026-11-16", "2026-09-30"),), "DIVERGENT")):
            fetch = make_fetch([*extra, *BASE], {ACC_Q1: q1, ACC_Q2: q2, **({q3_acc: q2} if extra else {})}, events_files())
            recent = lp._full_recent(fetch, json.loads(fetch(lp.SUBMISSIONS)), date(2026, 11, 28))
            _, by_period = lp.build_history(fetch, recent, INDEX, lp.load_cusip_map(), datetime(2026, 11, 28, tzinfo=timezone.utc))
            status = {r["accession"]: r["status"] for r in lp.reconcile_ownership(fetch, recent, by_period, INDEX, lp.load_cusip_map())}
            # CORZ: 14.1 M shares (event 2026-07-15) against 26.0 M at 2026-06-30; SHAZ: 8.07 M (event 2026-09-15) against 5.40 M
            self.assertEqual((status[ACC_CORZ], status[ACC_SHAZ]), (expected, expected))

    def test_schedule_13g_names_the_fund_in_the_reporting_block(self):
        raw = (b'<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g"><headerData><filerInfo><filer><filerCredentials><cik>0002045724</cik>'
               b'</filerCredentials></filer></filerInfo></headerData><formData><coverPageHeader><eventDateRequiresFilingThisStatement>09/30/2026'
               b'</eventDateRequiresFilingThisStatement><issuerInfo><issuerName>Nebius Group N.V.</issuerName><issuerCusips><issuerCusipNumber>N97284108'
               b'</issuerCusipNumber></issuerCusips></issuerInfo></coverPageHeader><coverPageHeaderReportingPersonDetails><reportingPersonName>Situational '
               b'Awareness LP</reportingPersonName><reportingPersonBeneficiallyOwnedAggregateNumberOfShares>8010000</reportingPersonBeneficiallyOwnedAggregateNumberOfShares>'
               b'<classPercent>3.4</classPercent></coverPageHeaderReportingPersonDetails><coverPageHeaderReportingPersonDetails><reportingPersonName>SAF AI GP LP'
               b'</reportingPersonName><reportingPersonBeneficiallyOwnedAggregateNumberOfShares>9</reportingPersonBeneficiallyOwnedAggregateNumberOfShares>'
               b'</coverPageHeaderReportingPersonDetails></formData></edgarSubmission>')
        parsed = lp.parse_event_document(raw)
        self.assertEqual((parsed["shares"], parsed["percent_of_class"], parsed["reporting_owner_verified"], parsed["event_date"]), (8010000.0, 3.4, True, "2026-09-30"))
        other = raw.replace(b"<cik>0002045724</cik>", b"<cik>0000000001</cik>")   # another filer's 13G naming the same person: not the fund's own filing
        self.assertFalse(lp.parse_event_document(other)["reporting_owner_verified"])


class PanelTests(unittest.TestCase):
    def test_panel_reports_each_filer_and_names_an_outage(self):
        panel = {"schema_version": 1, "min_filers_for_signal": 2, "filers": [{"cik": "0000000111", "name": "ONE"}, {"cik": "0000000222", "name": "TWO"}]}

        def submissions(cik, rows):
            recent = {"form": [r[0] for r in rows], "accessionNumber": [r[1] for r in rows], "filingDate": [r[2] for r in rows], "reportDate": [r[3] for r in rows]}
            return json.dumps({"cik": cik, "filings": {"recent": recent}}).encode()

        files = {"https://data.sec.gov/submissions/CIK0000000111.json": submissions("111", [("13F-HR", "0000000111-26-000002", "2026-11-10", "2026-09-30"), ("13F-HR", "0000000111-26-000001", "2026-08-10", "2026-06-30")])}
        for acc, raw in (("0000000111-26-000001", table([("AAA", 100, 1000, None), ("BBB", 5, 50, None)])), ("0000000111-26-000002", table([("AAA", 40, 400, None), ("BBB", 5, 50, None), ("CCC", 3, 30, None)]))):
            folder = lp.folder_url(acc, "0000000111")
            files[folder + "index.json"] = json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "t.xml"}]}}).encode()
            files[folder + "t.xml"] = raw

        def fetch(url):
            if url not in files:
                raise OSError("outage")   # filer TWO is unreachable
            return files[url]

        result = lp.build_panel(fetch, panel, {"AAA", "CCC"}, INDEX, CMAP, NOW.replace(month=11, day=28))
        self.assertEqual((result["filers_ok"], result["filers_total"]), (1, 2))
        self.assertEqual([f["status"] for f in result["filers"]], ["OK", "UNAVAILABLE"])
        self.assertEqual(result["filers"][1]["reason"], "OSError")
        self.assertEqual((result["by_ticker"]["AAA"]["trims"], result["by_ticker"]["CCC"]["adds"]), (1, 1))
        self.assertNotIn("BBB", result["by_ticker"])  # outside the focus set

    def test_shipped_panel_is_fixed_and_well_formed(self):
        panel = lp.load_panel()
        self.assertEqual((len(panel["filers"]), panel["min_filers_for_signal"]), (7, 3))
        self.assertEqual(len({f["cik"] for f in panel["filers"]}), 7)
        self.assertNotIn(lp.CIK, [f["cik"] for f in panel["filers"]])


class FetcherTests(unittest.TestCase):
    def test_archives_are_limited_to_the_fund_and_the_declared_panel(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"SEC_CONTACT_EMAIL": "no-reply@invalid.example"}):
            fetch = lp.sec_fetcher(("0000000111",))
            for url in ("https://www.sec.gov/Archives/edgar/data/999/000000000126000001/x.xml",      # a CIK that is neither the fund nor a panel filer
                        "https://www.sec.gov/Archives/edgar/data/111/000000000126000001/x.xml?a=1",  # query string
                        "http://www.sec.gov/Archives/edgar/data/111/x.xml",                          # not https
                        "https://example.com/Archives/edgar/data/111/x.xml"):
                with self.assertRaisesRegex(ValueError, "LEOPOLD_SEC_URL_REFUSED"):
                    fetch(url)


class ReviewTests(unittest.TestCase):
    def test_review_is_not_overdue_once_the_q3_13f_supersedes_the_event(self):
        regime = lp.load_regime_events()
        self.assertEqual(regime[0]["review"]["status"], "RESOLVED_BY_13F")
        filings = [("13F-HR", "0000000001-26-000003", "2026-11-16", "2026-09-30"), ("13F-HR", ACC_Q2, "2026-08-14", "2026-06-30")]
        fetch = make_fetch(filings, {"0000000001-26-000003": (FIXTURES / "info_table_q2_trimmed.xml").read_bytes(), ACC_Q2: (FIXTURES / "info_table_q1_trimmed.xml").read_bytes()})
        document = lp.build(fetch, INDEX, datetime(2026, 11, 28, 12, tzinfo=timezone.utc))
        self.assertEqual(document["regime"], {"id": "SALP-2026-07-30-BOOK-SALE", "applies": False, "factor": 1.0, "review_overdue": False})
        self.assertFalse(document["regime_review_overdue"])
        self.assertEqual(document["filing_lag"]["late_days"], 0)
        self.assertEqual(sum(document["qoq_counts"].values()), len(document["qoq_counts"]) and sum(document["qoq_counts"].values()))
        self.assertTrue(all("qoq" in position for position in document["positions"]))


if __name__ == "__main__":
    unittest.main()
