"""Leopold 13F lead layer: periods, amendments, CUSIP map, options, 13D/G events and currency (V16). No network."""
from __future__ import annotations
import json, re, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import leopold_positions as leopold  # noqa: E402

FIXTURES = ROOT / "tests/fixtures/leopold"
Q1, Q2 = FIXTURES / "info_table_q1_trimmed.xml", FIXTURES / "info_table_q2_trimmed.xml"
NOW = datetime(2026, 10, 18, 12, 0, tzinfo=timezone.utc)
ACC_Q1, ACC_Q2, ACC_A = "0002045724-26-000008", "0000935836-26-000418", "0000935836-26-000999"
ACC_SHAZ, ACC_CORZ, ACC_F4, SNDK_CUSIP = "0000935836-26-000500", "0000919574-26-004796", "0000935836-26-000700", "80004C200"
INDEX = {"sandisk": "SNDK", "micron technology": "MU", "sharonai": "SHAZ", "core scientific": "CORZ", "bloom energy": "BE", "widget works": "WDGT"}
BASE = [("SCHEDULE 13D/A", ACC_SHAZ, "2026-09-17", "2026-09-15"), ("SCHEDULE 13D/A", ACC_CORZ, "2026-08-04", "2026-07-15"), ("13F-HR", ACC_Q2, "2026-08-14", "2026-06-30"), ("13F-HR", ACC_Q1, "2026-05-18", "2026-03-31")]
def folder(accession: str) -> str: return leopold.folder_url(accession)
def make_fetch(filings, tables, extras=None, primary=None, documents=None):
    recent = {"form": [f[0] for f in filings], "accessionNumber": [f[1] for f in filings], "filingDate": [f[2] for f in filings], "reportDate": [f[3] for f in filings], **({"primaryDocument": [documents.get(f[1], "") for f in filings]} if documents else {})}
    files = {leopold.SUBMISSIONS: json.dumps({"filings": {"recent": recent}}).encode()}
    for acc, raw in tables.items():
        files[folder(acc) + "index.json"] = json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "form13fInfoTable.xml"}]}}).encode()
        files[folder(acc) + "form13fInfoTable.xml"] = raw
    for acc, raw in (primary or {}).items(): files[folder(acc) + "primary_doc.xml"] = raw
    files.update(extras or {})
    return lambda url: files[url]
def events_files(): return {folder(ACC_SHAZ) + "primary_doc.xml": (FIXTURES / "sharonai_13da.xml").read_bytes(), folder(ACC_CORZ) + "primary_doc.xml": (FIXTURES / "corescientific_13da.xml").read_bytes()}
def base_build(**kwargs): return leopold.build(make_fetch(BASE, {ACC_Q1: Q1.read_bytes(), ACC_Q2: Q2.read_bytes()}, events_files()), INDEX, NOW, **kwargs)
def by_ticker(doc): return {p["ticker"] or p["cusip"]: p for p in doc["positions"]}
def info_table(rows):
    body = "".join(f"<infoTable><nameOfIssuer>{i}</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>{c}</cusip><value>{v}</value><shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt>{f'<sshPrnamtType>{k}</sshPrnamtType>' if k else ''}</shrsOrPrnAmt>{f'<putCall>{p}</putCall>' if p else ''}</infoTable>" for i, c, v, s, k, p in rows)
    return f'<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">{body}</informationTable>'.encode()
def cover(entries=None, value=None, omitted="false", amendment=None):
    amend = f"<amendmentInfo><amendmentType>{amendment}</amendmentType></amendmentInfo>" if amendment else ""
    summary = f"<summaryPage>{f'<tableEntryTotal>{entries}</tableEntryTotal>' if entries is not None else ''}{f'<tableValueTotal>{value}</tableValueTotal>' if value is not None else ''}</summaryPage>"
    return f'<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler"><formData><coverPage><isConfidentialOmitted>{omitted}</isConfidentialOmitted>{amend}</coverPage>{summary}</formData></edgarSubmission>'.encode()
def two_period_build(q1_rows, q2_rows, primary=None, cusip_map=None, regime_events=None):
    return leopold.build(make_fetch(BASE[2:], {ACC_Q1: info_table(q1_rows), ACC_Q2: info_table(q2_rows)}, primary=primary), INDEX, NOW, cusip_map=cusip_map, regime_events=[] if regime_events is None else regime_events)

class CusipAndCurrencyTests(unittest.TestCase):
    def test_cusip_map_match_regime_and_currency_factors(self):
        cmap = leopold.load_cusip_map(); self.assertEqual(len(cmap), 58)
        for r in leopold.parse_info_table(Q1.read_bytes()) + leopold.parse_info_table(Q2.read_bytes()): self.assertIn(r["cusip"], cmap)
        for cusip, entry in cmap.items():
            self.assertTrue(entry["issuer"] and entry["verification"] and "note" in entry, cusip)
            if entry["ticker"] is None: self.assertTrue(entry["reason"], cusip)
        for args, exp in ((("ANY NAME", "80004C200", {}, cmap), ("SNDK", "CUSIP_MAP")), (("VANECK ETF TRUST", "92189F676", {"vaneck etf trust": "XYZ"}, cmap), (None, "NONE")),
                          (("WIDGET WORKS INC", "000000000", INDEX, cmap), ("WDGT", "NAME")), (("NO SUCH CO", "000000000", INDEX, cmap), (None, "NONE"))):
            self.assertEqual(leopold.resolve_ticker(*args), exp)
        self.assertEqual(leopold.match_ticker("MICRON TECHNOLOGY INC", INDEX), "MU")
        doc = base_build(); pos = by_ticker(doc)
        self.assertEqual((doc["schema_version"], doc["filing"]["period"], pos["SNDK"]["currency_factor"], pos["SNDK"]["currency_reason"], pos["MU"]["currency_factor"]),
                         (2, "2026-06-30", 0.25, ["REGIME_SALP-2026-07-30-BOOK-SALE"], 0.25))
        self.assertEqual((pos["SHAZ"]["currency_factor"], pos["SHAZ"]["currency_reason"]), (min(1.0, 8070950 / 5396127), ["EVENT_SCHEDULE 13D/A_2026-09-17"]))
        self.assertAlmostEqual(pos["CORZ"]["currency_factor"], min(1.0, 14089395 / 26008473) * 0.25, places=12)
        self.assertEqual((pos["CORZ"]["currency_reason"], pos["CORZ"]["post_period_event"]["shares"], pos["CORZ"]["post_period_event"]["event_date"]), (["REGIME_SALP-2026-07-30-BOOK-SALE", "EVENT_SCHEDULE 13D/A_2026-08-04"], 14089395.0, "2026-07-15"))
        self.assertEqual((doc["regime"], doc["regime_review_overdue"]), ({"id": "SALP-2026-07-30-BOOK-SALE", "applies": True, "factor": 0.25, "review_overdue": False}, False)); self.assertIn("SALP-2026-07-30-BOOK-SALE", doc["caveat"])
        ev = doc["events"]
        self.assertEqual(([e["accession"] for e in ev], (ev[0]["form"], ev[0]["filed"], ev[0]["event_date"], ev[0]["cusip"], ev[0]["ticker"], ev[0]["shares"], ev[0]["percent_of_class"]), ev[1]["subject"], ev[1]["percent_of_class"]),
                         ([ACC_SHAZ, ACC_CORZ], ("SCHEDULE 13D/A", "2026-09-17", "2026-09-15", "778920306", "SHAZ", 8070950.0, 21.1), "Core Scientific, Inc.", 4.4))
        reg = json.loads((ROOT / "config/leopold-regime-events-v1.json").read_text(encoding="utf-8"))["events"]
        reg[0] = dict(reg[0], date="2026-06-30", superseded_by_13f_period_on_or_after="2026-06-30"); doff = base_build(regime_events=reg)
        self.assertEqual((doff["regime"]["applies"], doff["regime"]["factor"], by_ticker(doff)["SNDK"]["currency_factor"], by_ticker(doff)["SNDK"]["currency_reason"]), (False, 1.0, 1.0, []))
        e0 = leopold.load_regime_events()[0]
        self.assertEqual(((e0["factor"], e0["date"], e0["review_by"]), e0["primary_confirmation"]["accession"], e0["review"]["status"], e0["lineage"], len(e0["re_reports"]), len(e0["originator_urls_not_read"])),
                         ((0.25, "2026-07-30", "2026-11-20"), "0000935836-26-000610", "RESOLVED_BY_13F", "PRESS_ONE_LINEAGE", 2, 1))
        self.assertTrue(all("cnbc.com" not in u for u in e0["re_reports"]))
        due = leopold.build(make_fetch(BASE, {ACC_Q1: Q1.read_bytes(), ACC_Q2: Q2.read_bytes()}, events_files()), INDEX, datetime(2026, 11, 21, tzinfo=timezone.utc))
        self.assertEqual((due["regime_review_overdue"], due["regime"]["review_overdue"], due["regime"]["applies"], by_ticker(due)["SNDK"]["currency_factor"]), (True, True, True, 0.25))
        tiny = re.sub(rb"<(?:ns1:)?value>\d+<", lambda m: m.group(0)[:m.group(0).index(b">") + 1] + b"1000<", Q2.read_bytes())
        dsmall = leopold.build(make_fetch(BASE[2:], {ACC_Q1: Q1.read_bytes(), ACC_Q2: tiny}), INDEX, NOW, regime_events=[])
        self.assertEqual((by_ticker(dsmall)["SNDK"]["currency_factor"], by_ticker(dsmall)["SNDK"]["currency_reason"], dsmall["regime"]), (0.25, ["SMALL_BOOK"], None))
        extras = events_files(); extras[folder(ACC_SHAZ) + "primary_doc.xml"] = re.sub(rb"<aggregateAmountOwned>.*?</aggregateAmountOwned>", b"", extras[folder(ACC_SHAZ) + "primary_doc.xml"])
        shaz_u = by_ticker(leopold.build(make_fetch(BASE, {ACC_Q1: Q1.read_bytes(), ACC_Q2: Q2.read_bytes()}, extras), INDEX, NOW))["SHAZ"]
        self.assertEqual((shaz_u["currency_factor"], shaz_u["currency_reason"]), (0.25, ["REGIME_SALP-2026-07-30-BOOK-SALE", "EVENT_SHARES_UNKNOWN"]))

class SchemaAmendmentAndEventTests(unittest.TestCase):
    OLD_KEYS = {"ticker", "issuer", "cusip", "long_value_usd", "long_shares", "options", "long_weight", "shares_change", "status"}
    def test_schema_options_amendments_and_event_parsers(self):
        doc = base_build(); sndk = by_ticker(doc)["SNDK"]
        for k in "schema_version generated_at fund cik authority filing prior_filing long_book_usd positions caveat".split(): self.assertIn(k, doc)
        for p in doc["positions"]: self.assertTrue(self.OLD_KEYS <= set(p))
        self.assertEqual(((sndk["long_weight"], sndk["status"], sndk["match"]), sndk["shares_change"], doc["prior_filing"]["period"]),
                         ((round(sndk["long_value_usd"] / doc["long_book_usd"], 4), "HELD", "CUSIP_MAP"), 2495344.0 - 1140119.0, "2026-03-31"))
        d1 = leopold.build(make_fetch(BASE[3:], {ACC_Q1: Q1.read_bytes()}), INDEX, NOW); p1 = by_ticker(d1)
        self.assertEqual((p1["MU"]["put_notional_usd"], p1["MU"]["call_notional_usd"], p1["BE"]["call_notional_usd"], p1["BE"]["long_weight"], d1["options_book"]["put_notional_usd"], d1["options_book"]["call_notional_usd"], d1["options_book"]["long_usd"], p1["MU"]["options"][0]["type"], p1["92189F676"]["match"]),
                         (583686168.0, 0.0, 55347665.0, 0.0, 583686168.0 + 494122503.0, 55347665.0, d1["long_book_usd"], "PUT", "NONE"))
        b_amend = lambda tbl, prim: leopold.build(make_fetch([("13F-HR/A", ACC_A, "2026-08-20", "2026-06-30")] + BASE[2:], {ACC_Q1: Q1.read_bytes(), ACC_Q2: Q2.read_bytes(), ACC_A: tbl}, primary={ACC_A: prim}), INDEX, NOW, regime_events=[])
        d_re = b_amend(re.sub(rb"(?s)(<infoTable>(?:(?!</infoTable>).)*?SANDISK.*?</infoTable>)", b"", Q2.read_bytes()), (FIXTURES / "13f_amendment_primary_restatement.xml").read_bytes())
        self.assertNotIn("SNDK", by_ticker(d_re))
        self.assertEqual((d_re["amendments"], d_re["filing"]["accession"], d_re["filing"]["period"]), ([{"accession": ACC_A, "filed": "2026-08-20", "period": "2026-06-30", "type": "RESTATEMENT"}], ACC_A, "2026-06-30"))
        raw = Q2.read_bytes(); mu = re.search(rb"(?s)<infoTable>(?:(?!</infoTable>).)*?MICRON.*?</infoTable>", raw).group(0)
        d_nw = b_amend(raw[:raw.index(b"<infoTable>")] + mu.replace(b"<sshPrnamt>4828786<", b"<sshPrnamt>1000<") + b"\n" + mu.replace(b"MICRON TECHNOLOGY INC", b"WIDGET WORKS INC").replace(b"595112103", b"999999998") + b"\n</informationTable>\n", (FIXTURES / "13f_amendment_primary_new_holdings.xml").read_bytes())
        pn = by_ticker(d_nw); self.assertEqual((pn["MU"]["long_shares"], pn["WDGT"]["match"], d_nw["amendments"][0]["type"]), (4828786.0 + 1000.0, "NAME", "NEW HOLDINGS")); self.assertIn("SNDK", pn)
        p_xml = leopold.parse_event_document((FIXTURES / "corescientific_13da.xml").read_bytes())
        p_txt = leopold.parse_event_document(b"<html><body>CUSIP No. 778920306 Date of Event Which Requires Filing of this Statement 09/15/2026 Aggregate Amount Beneficially Owned 8,070,950 Percent of Class 21.1%</body></html>")
        self.assertEqual(((p_xml["cusip"], p_xml["event_date"], p_xml["shares"], p_xml["percent_of_class"]), (p_txt["cusip"], p_txt["event_date"], p_txt["shares"], p_txt["percent_of_class"]), leopold.parse_event_document(b"nothing here")["shares"]),
                         (("21874A106", "2026-07-15", 14089395.0, 4.4), ("778920306", "2026-09-15", 8070950.0, 21.1), None))
        self.assertEqual(leopold.build(make_fetch([("SCHEDULE 13G", "0000000000-26-000001", "2026-05-01", "")] + BASE[2:], {ACC_Q1: Q1.read_bytes(), ACC_Q2: Q2.read_bytes()}), INDEX, NOW, regime_events=[])["events"], [])

class L1ToL4IntegrityTests(unittest.TestCase):
    ROWS = [("SANDISK CORP", SNDK_CUSIP, 6000000, 100, "SH", None), ("MICRON TECHNOLOGY INC", "595112103", 4000000, 50, "SH", None)]
    def test_l1_shares_l2_cusip_and_l3_reconciliation(self):
        r2 = [("SANDISK CORP", SNDK_CUSIP, 1000, 100, "SH", None), ("SANDISK CORP", SNDK_CUSIP, 3000, 300, "SH", None)]
        s2 = by_ticker(two_period_build(r2, r2))["SNDK"]; self.assertEqual((s2["long_shares"], s2["prior_shares"], s2["shares_change"], s2["status"]), (400.0, 400.0, 0.0, "HELD"))
        rw = [("WIDGET WORKS INC", "000000000", 1000, 100, "SH", None), ("WIDGET WORKS INC", "999999998", 3000, 300, "SH", None)]
        iw = by_ticker(two_period_build(rw, rw, cusip_map={}))["WDGT"]; self.assertEqual((iw["cusips"], iw["prior_shares"], iw["shares_change"]), (["000000000", "999999998"], 400.0, 0.0))
        pr = [("SANDISK CORP", SNDK_CUSIP, 1000, 100, "SH", None)]; nr = pr + [("SANDISK CORP", SNDK_CUSIP, 5000000, 5000000, "PRN", None)]
        sp, sb = by_ticker(two_period_build(pr, nr))["SNDK"], by_ticker(two_period_build(nr, nr))["SNDK"]
        self.assertEqual(((sp["long_shares"], sp["shares_change"], sp["long_value_usd"], sp["principal_usd"]), (sb["prior_shares"], sb["shares_change"])), ((100.0, 0.0, 5001000.0, 5000000.0), (100.0, 0.0)))
        pts = leopold.parse_info_table(info_table([("A", "000000000", 1, 5, None, None), ("B", "000000000", 1, 5, "PRN", None), ("C", "000000000", 1, 5, "SH", "Put")]))
        self.assertEqual(([leopold.counts_as_shares(r) for r in pts], pts[0]["prn_type"]), ([True, False, False], "SH"))
        for k in leopold.load_cusip_map(): self.assertTrue(leopold.valid_cusip(k), k)
        self.assertTrue(leopold.valid_cusip("037833100") and leopold.valid_cusip("80004c200") and leopold.valid_cusip("000000000"))
        self.assertFalse(any(leopold.valid_cusip(c) for c in ("037833101", "80004C201", "", "12345", "03783310A", "0378331000")))
        raw_m = json.loads((ROOT / "config/leopold-cusip-map-v1.json").read_text(encoding="utf-8")); raw_m["entries"]["80004C201"] = raw_m["entries"].pop(SNDK_CUSIP)
        with tempfile.TemporaryDirectory() as fn:
            mp = Path(fn) / "map.json"; mp.write_text(json.dumps(raw_m), encoding="utf-8")
            with self.assertRaises(ValueError) as cm: leopold.load_cusip_map(mp)
        self.assertEqual(str(cm.exception), "LEOPOLD_CUSIP_MAP_INVALID: 80004C201")
        dbad = two_period_build([("SANDISK CORP", "80004C201", 1000, 10, "SH", None), ("MICRON TECHNOLOGY INC", "595112103", 3000, 30, "SH", None)], [("SANDISK CORP", "80004C201", 1000, 10, "SH", None), ("MICRON TECHNOLOGY INC", "595112103", 3000, 30, "SH", None)])
        b0 = by_ticker(dbad)["80004C201"]; self.assertEqual(((b0["ticker"], b0["match"]), (dbad["filing"]["invalid_cusips"], dbad["long_book_usd"]), b0["long_weight"]), ((None, "NONE"), (1, 4000.0), 0.25))
        rw_fn = lambda xml, reg=None: two_period_build(self.ROWS, self.ROWS, primary={ACC_Q2: xml}, regime_events=reg)
        d_ok = rw_fn(cover(2, 10000000))
        self.assertEqual((d_ok["filing"]["reconciliation"], by_ticker(d_ok)["SNDK"]["currency_reason"], by_ticker(d_ok)["SNDK"]["currency_factor"], rw_fn(cover(2, 10040000))["filing"]["reconciliation"]["status"]),
                         ({"entries_ok": True, "value_ok": True, "confidential_omitted": False, "status": "RECON_OK"}, [], 1.0, "RECON_OK"))
        d_1k = rw_fn(cover(2, 10000000000))
        self.assertEqual((d_1k["filing"]["reconciliation"], (by_ticker(d_1k)["SNDK"]["currency_factor"], by_ticker(d_1k)["SNDK"]["currency_reason"])), ({"entries_ok": True, "value_ok": False, "confidential_omitted": False, "status": "RECON_MISMATCH"}, (0.5, ["RECON_MISMATCH"])))
        d_st = rw_fn(cover(3, 10000000), reg=leopold.load_regime_events())
        self.assertEqual((by_ticker(d_st)["SNDK"]["currency_reason"], by_ticker(d_st)["SNDK"]["currency_factor"], d_st["filing"]["reconciliation"]["entries_ok"], rw_fn(cover(2, 12000000))["filing"]["reconciliation"]["status"]),
                         (["REGIME_SALP-2026-07-30-BOOK-SALE", "RECON_MISMATCH"], 0.125, False, "RECON_MISMATCH"))
        d_om = rw_fn(cover(2, 10000000, omitted="true"))
        self.assertEqual((d_om["filing"]["reconciliation"]["status"], d_om["filing"]["reconciliation"]["confidential_omitted"], by_ticker(d_om)["SNDK"]["currency_reason"]), ("CONFIDENTIAL_OMITTED", True, []))
        for xml in (b"<not xml", cover(), cover(2), cover(2, 0)):
            du = rw_fn(xml); self.assertEqual((du["filing"]["reconciliation"]["status"], by_ticker(du)["SNDK"]["currency_reason"]), ("RECON_UNKNOWN", []), xml)
        self.assertEqual(two_period_build(self.ROWS, self.ROWS)["filing"]["reconciliation"]["status"], "RECON_UNKNOWN")
        fils = [("13F-HR/A", ACC_A, "2026-08-20", "2026-06-30")] + BASE[2:]; tbls = {ACC_Q1: info_table(self.ROWS), ACC_Q2: info_table(self.ROWS), ACC_A: info_table([("WIDGET WORKS INC", "999999998", 500000, 5, "SH", None)])}
        d_each = leopold.build(make_fetch(fils, tbls, primary={ACC_Q2: cover(2, 10000000), ACC_A: cover(1, 500000, amendment="NEW HOLDINGS")}), INDEX, NOW, regime_events=[])
        self.assertEqual(d_each["filing"]["reconciliation"]["status"], "RECON_OK"); self.assertIn("WDGT", by_ticker(d_each))
        self.assertEqual(leopold.build(make_fetch(fils, tbls, primary={ACC_Q2: cover(2, 10000000), ACC_A: cover(1, 9000000, amendment="NEW HOLDINGS")}), INDEX, NOW, regime_events=[])["filing"]["reconciliation"]["status"], "RECON_MISMATCH")
        self.assertEqual(leopold.build(make_fetch(fils, {**tbls, ACC_Q2: info_table([("OLD", "000000000", 1, 1, "SH", None)]), ACC_A: info_table(self.ROWS)}, primary={ACC_Q2: cover(5, 77), ACC_A: cover(2, 10000000, amendment="RESTATEMENT")}), INDEX, NOW, regime_events=[])["filing"]["reconciliation"]["status"], "RECON_OK")
    def test_l4_form_3_4(self):
        fx, b4 = lambda n: (FIXTURES / n).read_bytes(), lambda raw: leopold.build(make_fetch([("4", ACC_F4, "2026-09-02", "")] + BASE[2:], {ACC_Q1: Q1.read_bytes(), ACC_Q2: Q2.read_bytes()}, ({folder(ACC_F4) + "wk-form4_1.xml": raw} if raw is not None else {}), documents={ACC_F4: "xslF345X05/wk-form4_1.xml"}), INDEX, NOW)
        s_sale = by_ticker(b4(fx("form4_sale.xml")))["SNDK"]; ev = s_sale["post_period_event"]
        self.assertEqual((s_sale["currency_reason"], s_sale["currency_factor"], (ev["form"], ev["ticker"], ev["cusip"], ev["event_date"], ev["shares"])), (["EVENT_4_2026-09-02"], 1000000 / 2495344, ("4", "SNDK", None, "2026-09-01", 1000000.0)))
        self.assertEqual(((by_ticker(b4(fx("form4_purchase.xml")))["SNDK"]["currency_factor"], by_ticker(b4(fx("form4_purchase.xml")))["SNDK"]["currency_reason"]),
                          (by_ticker(b4(fx("form4_exercise_only.xml")))["SNDK"]["currency_factor"], by_ticker(b4(fx("form4_exercise_only.xml")))["SNDK"]["currency_reason"])),
                         ((1.0, ["EVENT_4_2026-09-02"]), (0.25, ["REGIME_SALP-2026-07-30-BOOK-SALE", "EVENT_SHARES_UNKNOWN"])))
        for raw in (fx("form4_foreign_owner.xml"), b"<ownershipDocument><broken", None):
            d = b4(raw); self.assertEqual((d["events"], by_ticker(d)["SNDK"]["currency_reason"]), ([], ["REGIME_SALP-2026-07-30-BOOK-SALE"]))
        self.assertEqual(len(b4(fx("form4_sale.xml").replace(b"0002045724", b"2045724"))["events"]), 1)
        tx = leopold.parse_ownership_document(fx("form4_sale.xml"))["transactions"]
        self.assertEqual((leopold.form_34_event_shares([dict(tx[0], nature="D"), dict(tx[1], nature="I", owned_after=42.0)]), leopold.form_34_event_shares([dict(tx[0], nature="I"), dict(tx[1], nature="")]), leopold.form_34_event_shares([dict(tx[0], nature="I"), dict(tx[1], nature="I")])), ((1500000.0, "2026-08-31"), (None, None), (1000000.0, "2026-09-01")))
        calls, fils = [], [("4", f"0000935836-26-{900 + n:06d}", f"2026-09-{(n % 27) + 1:02d}", "") for n in range(25)] + [("144", "0000935836-26-000800", "2026-09-05", "")] + BASE[2:]
        inner = make_fetch(fils, {ACC_Q1: Q1.read_bytes(), ACC_Q2: Q2.read_bytes()}, documents={f[1]: "x.xml" for f in fils})
        leopold.build(lambda u: (calls.append(u) or inner(u)), INDEX, NOW)
        self.assertEqual(sum(1 for u in calls if u.endswith("/x.xml")), 20); self.assertFalse(any("000800" in u for u in calls))

if __name__ == "__main__": unittest.main()
