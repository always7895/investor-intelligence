"""v3.4.9 (9, 10, 12): cohort SEC filings (merger notes, shelf / 424B5 / ATM sales, order news)."""
from __future__ import annotations
import json, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sec_filings_t12 as t12, v345_collect as offslot, v349_seal_blocks as blocks, v345_sec_lock as sec_lock  # noqa: E402

NOW = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc); TODAY = NOW.date()
def recent(rows):
    return {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "accessionNumber": [r[2] for r in rows],
            "primaryDocument": [r[3] for r in rows], "items": [r[4] if len(r) > 4 else "" for r in rows]}
def tickers_doc(names):
    return json.dumps({str(i): {"cik_str": cik, "ticker": t, "title": t} for i, (t, cik) in enumerate(names.items())}).encode()

S3_COVER = "<html><body>PROSPECTUS We may offer and sell from time to time, in one or more offerings, securities up to an aggregate offering price of $500,000,000. See Risk Factors.</body></html>"
S3_COVER_INITIAL = "We may offer securities having an aggregate initial offering price of up to $300 million."
ATM_424B5 = "<p>We have entered into a sales agreement with a sales agent relating to shares of our common stock offered by this prospectus supplement. Sales may be made in at-the-market offerings. We may offer and sell shares having an aggregate offering price of up to $150,000,000.</p>"
PLAIN_424B5 = "<p>We are offering 5,000,000 shares of common stock in an underwritten public offering. The underwriters have an option to purchase additional shares.</p>"
TENQ_SALE = "<p>Liquidity. We are party to an Equity Distribution Agreement. During the three months ended September 30, 2026, we sold 1,200,000 shares of common stock under the at-the-market program for gross proceeds of $45.2 million. Other text follows.</p>"
TENQ_QUIET = "<p>We have an at-the-market program but did not sell any shares during the quarter. We may sell shares in the future.</p>"
FACTS_TAG = {"facts": {"us-gaap": {"ProceedsFromIssuanceOfCommonStockAtTheMarketOffering": {"units": {"USD": [{"val": 7.0e7, "form": "10-Q", "filed": "2026-11-05", "accn": "0000000001-26-000010", "end": "2026-09-30"}]}}}}}
DOC20, DOC10 = "5/000000000126000020/atm.htm", "5/000000000126000010/q.htm"

NEGATIVE = [
    "On November 3, 2026, the Company entered into a Credit Agreement with Bank of America, N.A. providing for a revolving credit facility of up to $500 million.",
    "The Company entered into an Equity Distribution Agreement with Jefferies LLC under which it may sell shares having an aggregate offering price of up to $200 million in at-the-market offerings.",
    "The Company entered into a lease agreement with Digital Realty Inc. for 120,000 square feet and the lease includes a purchase order for fit-out valued at $12 million.",
    "The underwriters were awarded a 30-day option to purchase additional shares for up to $10 million.",
    "The court awarded the plaintiff damages of $12 million in the patent litigation against Acme Corp.",
    "We completed a $300 million senior notes offering and expect backlog growth to continue.",
    "The Company drew a $50 million term loan from Wells Fargo Bank, Co. to fund a purchase order backlog.",
    "Under the Securities Purchase Agreement with Alpha Holdings the investor agreed to purchase $75 million of shares; the Company also reported a backlog of $2 billion.",
    "The merger agreement with Beta Technologies Inc. values the target at $4 billion and its order backlog is substantial.",
    "We received a new order from a leading customer.",
    "In order to comply with the agreement, the Company paid $5 million to Vendor Inc.",
    "The board declared a dividend of $0.10 per share and backlog remains strong at $3 billion.",
    "The Company entered into a sales agreement with Cantor Fitzgerald & Co. to sell shares through an ATM program; the supply agreement backlog is unchanged at $1 billion.",
    "Results of operations for the quarter were in line with the outlook.",
    "Three executives were awarded restricted stock units with a grant value of $4.5 million under the 2026 equity plan, and the supply agreement backlog is unchanged.",
    "The Company grants of units under its equity award program were awarded to employees; backlog compensation totaled $2 million.",
    "The Company expects its backlog to grow and issued an outlook of $1.2 billion for the next fiscal year.",
    "The supply agreement with Dell Technologies Inc. valued at $300 million was terminated by mutual consent.",
    "The Company signed a non-binding memorandum of understanding with Gamma Technologies Inc. for a supply agreement worth up to $900 million.",
    "The parties signed a letter of intent for a supply agreement with Delta Systems Inc. valued at $50 million.",
]
POSITIVE = [
    "Micron was awarded a multi-year supply agreement by Dell Technologies Inc. valued at approximately $1.2 billion.",
    "The Company received a purchase order from Amazon Web Services, Inc. for $85 million of optical modules.",
    "Our backlog increased to $2.3 billion following new orders totaling $400 million.",
    "ACME announced a follow-on order from Lockheed Martin Corporation for production units.",
]

class JobBase(unittest.TestCase):
    NAMES = {"MU": 723125, "LITE": 1633978, "NVDA": 1045810}
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root, self.cache = Path(self.tmp.name) / "runtime", Path(self.tmp.name) / "Cache/sec_companyfacts"
        (self.root / "config").mkdir(parents=True); self.cache.mkdir(parents=True)
        (self.cache / "company_tickers.json").write_bytes(tickers_doc(self.NAMES))
        (self.root / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "x", "name_zh": "測試層", "capturers": [{"symbol": s} for s in [*self.NAMES, "SIVE.ST"]]}]}), encoding="utf-8")
        self.calls, self.sleeps = [], []
        self.subs = {1633978: recent([("425", "2026-11-02", "0001193125-26-442758", "d163169d425.htm")]), 723125: recent([]), 1045810: recent([])}
    def fetch(self, fail=()):
        def go(url):
            self.calls.append(url)
            if "/submissions/" in url:
                cik = int(url.rsplit("CIK", 1)[1][:10])
                if cik in fail: raise OSError("HTTP 500")
                return json.dumps({"cik": cik, "filings": {"recent": self.subs[cik]}}).encode()
            raise AssertionError(url)
        return go
    def run_job(self, now=NOW, **kw):
        return offslot.collect_sec_filings(self.root, now, fetch=kw.pop("fetch", None) or self.fetch(), limiter=offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: sum(self.sleeps), sleep_fn=self.sleeps.append), cache_dir=self.cache, **kw)
    def payload(self, now=NOW): return offslot.load_fresh_cache(self.root, "sec_filings", now)["payload"]

class JobAndSealTests(JobBase):
    def test_job_reads_retries_deadline_budget_and_seal_cache(self):
        self.assertIn("sec_filings", offslot.COLLECTOR_ORDER); self.assertLess(offslot.COLLECTOR_ORDER.index("sec_filings"), offslot.COLLECTOR_ORDER.index("sec_universe"))
        res = self.run_job(); recs = self.payload()["records"]
        self.assertEqual((res["status"], res["requests"], res["names"], self.payload()["complete"]), ("OK", 3, 3, True))
        self.assertTrue(all("/submissions/" in c for c in self.calls)); self.assertGreaterEqual(sum(self.sleeps), 2 / 8.0 - 1e-9)
        self.assertEqual(recs["LITE"]["ma"], [["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]]); self.assertNotIn("ma", recs["MU"])
        self.assertEqual(self.run_job()["status"], "SKIPPED_FRESH")
        got = blocks.deep_cards(self.root, NOW, ["LITE", "MU"])
        self.assertEqual((got["LITE"]["ma"], set(got["MU"])), ([["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]], {"ly"}))
        self.assertNotIn("ma", blocks.deep_cards(self.root, NOW + timedelta(days=5), ["LITE"]).get("LITE", {}))
        t = NOW + timedelta(days=1); rfail = self.run_job(t, fetch=self.fetch(fail=(1633978,)))
        self.assertEqual((rfail["status"], rfail["failed"], self.payload(t)["records"]["LITE"]["ma"][0][0], self.payload(t)["records"]["LITE"]["f"]), ("PARTIAL", 1, "425", 1))
        for _ in range(2): t += timedelta(days=1); self.run_job(t, fetch=self.fetch(fail=(1633978,)))
        self.assertEqual(self.payload(t)["records"]["LITE"], {"st": "FETCH_FAILED", "f": 3})
    def test_deadline_and_request_budget(self):
        ticks = iter(range(0, 10000, 100)); res = self.run_job(deadline=250.0, clock_fn=lambda: float(next(ticks)))
        self.assertEqual((res["status"], len(self.calls), self.payload()["complete"]), ("PARTIAL", 2, False))
        self.assertEqual(offslot.collect_sec_filings(self.root, NOW, fetch=self.fetch(), cache_dir=self.cache, force=True, deadline=10.0, clock_fn=lambda: 0.0)["status"], "SKIPPED_DEADLINE")
    def test_partial_budget_stop_and_atm_order_seal(self):
        old = offslot.SEC_FILINGS_MAX_REQUESTS; offslot.SEC_FILINGS_MAX_REQUESTS = 1
        try: res = self.run_job()
        finally: offslot.SEC_FILINGS_MAX_REQUESTS = old
        self.assertEqual((res["status"], res["failed"], res["processed"], self.payload()["complete"]), ("PARTIAL", 0, 1, False))
        self.assertTrue(all("f" not in r for r in self.payload()["records"].values()))
        self.assertEqual((self.run_job()["status"], self.run_job()["status"]), ("OK", "SKIPPED_FRESH"))
        self.subs[1633978] = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm"), ("S-3", "2026-06-01", "0000000001-26-000021", "s3.htm"), ("10-Q", "2026-11-05", "0000000001-26-000010", "q.htm")])
        docs = {t12.EDGAR + "1633978/000000000126000020/atm.htm": ATM_424B5, t12.EDGAR + "1633978/000000000126000021/s3.htm": S3_COVER, t12.EDGAR + "1633978/000000000126000010/q.htm": TENQ_SALE}
        inner = self.fetch(); self.run_job(NOW + timedelta(days=2), force=True, fetch=lambda u: docs[u].encode() if u in docs else inner(u))
        got_atm = blocks.deep_cards(self.root, NOW + timedelta(days=2), ["LITE", "MU"], {"LITE": 1.0e9})
        self.assertEqual((got_atm["LITE"]["atm"]["ab"], sorted(got_atm["LITE"]["atm"]), self.payload(NOW + timedelta(days=2))["requests"]), (["ATM_OVERHANG", 15.0], ["ab", "p", "q", "sh"], 6)); self.assertNotIn("atm", got_atm["MU"])
        docs2 = {t12.EDGAR + "1633978/000000000126000050/index.json": json.dumps({"directory": {"item": [{"name": "d1ex991.htm"}]}}),
                 t12.EDGAR + "1633978/000000000126000050/k701.htm": "<p>Item 7.01.</p>", t12.EDGAR + "1633978/000000000126000050/d1ex991.htm": "<p>" + POSITIVE[1] + "</p>"}
        self.subs[1633978] = recent([("8-K", "2026-11-20", "0000000001-26-000050", "k701.htm", "7.01")])
        self.run_job(NOW + timedelta(days=4), force=True, fetch=lambda u: docs2[u].encode() if u in docs2 else inner(u))
        got_on = blocks.deep_cards(self.root, NOW + timedelta(days=4), ["LITE", "MU"])
        self.assertEqual((got_on["LITE"]["on"], self.payload(NOW + timedelta(days=4))["requests"]), ([["2026-11-20", POSITIVE[1], 85e6, None, "1633978/000000000126000050/d1ex991.htm"]], 6)); self.assertNotIn("on", got_on["MU"])
        self.assertLessEqual(self.payload(NOW + timedelta(days=4))["requests"] / 8.0, 1.0)

class ParsersTests(unittest.TestCase):
    def test_mergers_atm_tenq_and_reason_thresholds(self):
        rows = recent([("8-K","2026-11-20","0000000001-26-000001","a.htm"),("425","2026-11-02","0001193125-26-442758","d163169d425.htm"),("DEFM14A","2026-11-10","0001193125-26-500000","defm.htm"),("S-4","2026-08-01","0001193125-26-000002","old.htm")])
        self.assertEqual(t12.ma_filings(rows, 1633978, TODAY), [["DEFM14A", "2026-11-10", "1633978/000119312526500000/defm.htm"], ["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]])
        self.assertEqual((t12.ma_filings(recent([("8-K","2026-11-20","0000000001-26-000001","a.htm")]), 1, TODAY), t12.company_record(recent([("10-Q","2026-11-01","0000000001-26-000003","q.htm")]), 1, TODAY, None)), ([], {}))
        self.assertEqual(t12.ma_filings(recent([("425","2026-11-02","123","x.htm"),("425","2026-11-03","0001193125-26-442758","dir/x.htm"),("SC TO-T","2026-11-04","0001193125-26-442759","tender.htm")]), 7, TODAY),
                         [["SC TO-T", "2026-11-04", "7/000119312526442759/tender.htm"], ["425", "2026-11-03", "7/000119312526442758/x.htm"]])
        self.assertEqual((t12.shelf_cap(S3_COVER), t12.shelf_cap(S3_COVER_INITIAL), t12.shelf_cap("<p>Automatic shelf registration of an unspecified amount of securities.</p>")), (5e8, 3e8, None))
        ar = recent([("424B5","2026-10-01","0000000001-26-000020","atm.htm"),("S-3","2026-06-01","0000000001-26-000021","s3.htm")])
        docs = {t12.EDGAR + DOC20: ATM_424B5, t12.EDGAR + "5/000000000126000021/s3.htm": S3_COVER}
        self.assertEqual(t12.shelf_and_prospectus(ar, 5, TODAY, lambda u: docs[u].encode()), {"sh": ["S-3", "2026-06-01", "5/000000000126000021/s3.htm", 5e8], "p": ["2026-10-01", DOC20, 1, 1.5e8]})
        docs[t12.EDGAR + DOC20] = PLAIN_424B5; self.assertEqual(t12.shelf_and_prospectus(ar, 5, TODAY, lambda u: docs[u].encode())["p"][2:], [0, None])
        self.assertEqual(t12.shelf_and_prospectus(recent([("S-3ASR","2026-05-01","0000000001-26-000030","asr.htm"),("424B5","2024-10-01","0000000001-24-000031","old.htm")]), 5, TODAY, lambda u: (_ for _ in ()).throw(AssertionError(u))), {"sh": ["S-3ASR", "2026-05-01", "5/000000000126000030/asr.htm", None]})
        self.assertEqual((t12.shelf_and_prospectus(recent([("S-3","2022-01-01","0000000001-22-000001","x.htm")]), 5, TODAY, None), t12.company_record(recent([("8-K","2026-11-01","0000000001-26-000002","k.htm")]), 5, TODAY, None)), ({}, {}))
        r424 = recent([("424B5","2026-10-01","0000000001-26-000020","atm.htm")])
        self.assertEqual(t12.shelf_and_prospectus(r424, 5, TODAY, lambda u: ("<p>" + "Prospectus supplement for notes. " * 400 + 'We may sell in "at the market" offerings within the meaning of Rule 415(a)(4).</p>').encode())["p"][2:], [0, None])
        self.assertEqual(t12.shelf_and_prospectus(r424, 5, TODAY, lambda u: ATM_424B5.replace("<p>", "<p>" + "x " * 20).encode())["p"][2], 1)
        prev = {"pv": t12.PARSER_VERSION, "atm": {"p": ["2026-10-01", DOC20, 1, 1.5e8]}}
        self.assertEqual(t12.shelf_and_prospectus(r424, 5, TODAY, None, prev)["p"], prev["atm"]["p"])
        with self.assertRaises(TypeError): t12.shelf_and_prospectus(r424, 5, TODAY, None, {**prev, "pv": t12.PARSER_VERSION - 1})
        qr = recent([("10-Q","2026-11-05","0000000001-26-000010","q.htm")]); gotq = t12.quarterly_atm_sales(qr, 5, TODAY, None, lambda u: TENQ_SALE.encode())
        self.assertEqual((t12.quarterly_atm_sales(qr, 5, TODAY, FACTS_TAG, None), (gotq[0], gotq[2], gotq[3], gotq[4])), (["2026-11-05", None, 7.0e7, "tag", DOC10], ("2026-11-05", 45.2e6, "text", DOC10)))
        self.assertIn("sold 1,200,000 shares", gotq[1]); self.assertIsNone(t12.quarterly_atm_sales(qr, 5, TODAY, None, lambda u: TENQ_QUIET.encode()))
        self.assertEqual(t12.atm_sales_sentence("<p>We are party to a sales agreement for the sale of up to $500 million of common stock in at-the-market offerings; we sold shares during the quarter under the at-the-market program for gross proceeds of $55.0 million.</p>")[1], 55.0e6)
        self.assertIsNone(t12.atm_sales_sentence("<p>The at-the-market sales agreement allows sales of up to $500 million and shares were sold during the quarter.</p>")[1])
        lt, la = t12.atm_sales_sentence("<p>" + "Under the at-the-market sales agreement with several agents covering many classes of securities " * 3 + "we sold 278,114 shares for gross proceeds of $55.0 million and more.</p>")
        self.assertTrue(la == 55.0e6 and "$55.0 million" in lt and len(lt) <= 202 and lt.startswith("…"), lt)
        self.assertIn("$9 million", t12.atm_sales_sentence("<p>The at-the-market program sold shares " + "of common stock " * 30 + "for gross proceeds of $9 million.</p>")[0])
        t_end = t12.atm_sales_sentence("<p>The at-the-market program sold shares for gross proceeds of $9 million " + "under many terms " * 30 + "end.</p>")[0]
        self.assertTrue(t_end.endswith("…") and "$9 million" in t_end and " " + t_end[-2] != "  ", t_end)
        self.assertIsNone(t12.quarterly_atm_sales(recent([("10-Q","2026-05-05","0000000001-26-000011","q.htm")]), 5, TODAY, FACTS_TAG, None))
        cr, cdocs, reads = recent([("424B5","2026-10-01","0000000001-26-000020","atm.htm"),("10-Q","2026-11-05","0000000001-26-000010","q.htm")]), {t12.EDGAR + DOC20: ATM_424B5, t12.EDGAR + DOC10: TENQ_SALE}, []
        self.assertEqual(sorted(t12.company_record(cr, 5, TODAY, lambda u: reads.append(u) or cdocs[u].encode())["atm"]), ["p", "q"])
        cdocs[t12.EDGAR + DOC20] = PLAIN_424B5; reads.clear()
        self.assertEqual((sorted(t12.company_record(cr, 5, TODAY, lambda u: reads.append(u) or cdocs[u].encode())["atm"]), len(reads)), (["p"], 1))
        sh_r = recent([("S-3ASR","2026-05-01","0000000001-26-000030","asr.htm"),("10-Q","2026-11-05","0000000001-26-000010","q.htm")]); cdocs[t12.EDGAR + "5/000000000126000030/asr.htm"] = ""
        self.assertEqual(sorted(t12.company_record(sh_r, 5, TODAY, lambda u: cdocs[u].encode())["atm"]), ["q", "sh"])
        atm = lambda cap: {"p": ["2026-10-01", "5/1/a.htm", 1, cap]}
        self.assertEqual((blocks.atm_reason(atm(5.0e8), 1e9), blocks.atm_reason(atm(1.0e8), 1e9), blocks.atm_reason(atm(1.0e7), 1e9), blocks.atm_reason(atm(1.0e8), None), blocks.atm_reason({"q": ["2026-11-05", None, 1.0, "tag", None]}, 1e9), blocks.atm_reason({"p": ["2026-10-01", "5/1/a.htm", 0, None]}, 1e9), blocks.atm_reason({"sh": ["S-3", "2026-06-01", "5/1/s.htm", 5e8]}, 1e9)),
                         (["ATM_BLOCK", 50.0], ["ATM_OVERHANG", 10.0], None, ["ATM_CAPACITY_UNKNOWN", None], ["ATM_CAPACITY_UNKNOWN", None], None, None))
    def test_order_news_and_fail_soft(self):
        for s in NEGATIVE: self.assertEqual(t12.order_sentences(f"<p>{s}</p>", "Micron Technology Inc"), [], s)
        got = {s[0]: s for sent in POSITIVE for s in t12.order_sentences(f"<p>{sent}</p>", "Micron Technology Inc")}
        self.assertEqual((sorted(got), (got[POSITIVE[0]][1], got[POSITIVE[0]][2]), (got[POSITIVE[1]][1], got[POSITIVE[1]][2]), (got[POSITIVE[3]][1], got[POSITIVE[3]][2])),
                         (sorted(POSITIVE), (1.2e9, "Dell Technologies Inc"), (85e6, None), (None, "Lockheed Martin Corporation")))
        ents = t12.order_sentences("<p>Our total backlog reached a record $63.7&nbsp;billion at the end of the quarter, up strongly from last year.</p>")
        self.assertEqual((ents[0][1], "&nbsp;" in ents[0][0], t12.order_sentences("<p>Backlog &nbsp; $ 31,114,966 &nbsp; $ 51,885,113 &nbsp; $ 21,944,092 &nbsp; $ 36,166,706</p>"), t12.order_sentences("<p>The Company received a purchase order from Acme Holdings.</p>", "Acme Holdings Inc")),
                         (63.7e9, False, [], []))
        long_s = t12.order_sentences("<p>We received a purchase order from Amazon Inc. " + "for components " * 40 + "worth $5 million.</p>")[0][0]
        self.assertTrue(long_s.endswith("…") and len(long_s) <= t12.SENTENCE_MAX + 1)
        rows = recent([("8-K","2026-11-20","0000000001-26-000050","k701.htm","7.01,9.01"),("8-K","2026-11-18","0000000001-26-000051","k202.htm","2.02"),("8-K","2026-11-10","0000000001-26-000052","k101.htm","1.01"),("8-K","2026-08-01","0000000001-26-000053","kold.htm","7.01")])
        base = t12.EDGAR + "5/"; docs = {base + "000000000126000050/index.json": json.dumps({"directory": {"item": [{"name": "k701.htm"}, {"name": "d1ex991.htm"}, {"name": "d1ex992.htm"}]}}), base + "000000000126000050/k701.htm": "<p>Item 7.01 Regulation FD. See Exhibit 99.1.</p>", base + "000000000126000050/d1ex991.htm": f"<p>{POSITIVE[1]} {NEGATIVE[0]}</p>", base + "000000000126000052/index.json": json.dumps({"directory": {"item": [{"name": "k101.htm"}]}}), base + "000000000126000052/k101.htm": f"<p>{NEGATIVE[1]} {POSITIVE[3]}</p>"}
        reads = []; news, seen = t12.order_news(rows, 5, TODAY, lambda u: reads.append(u) or docs[u].encode(), "Micron Technology Inc")
        self.assertEqual(([(n[0], n[1], n[2], n[4]) for n in news], seen), ([("2026-11-20", POSITIVE[1], 85e6, "5/000000000126000050/d1ex991.htm"), ("2026-11-10", POSITIVE[3], None, "5/000000000126000052/k101.htm")], ["000000000126000050", "000000000126000052"]))
        self.assertNotIn(t12.EDGAR + "5/000000000126000051/k202.htm", reads); self.assertFalse(any("000000000126000053" in u for u in reads))
        self.assertEqual(t12.order_news(rows, 5, TODAY, lambda u: (_ for _ in ()).throw(AssertionError(u)), "Micron Technology Inc", {"pv": t12.PARSER_VERSION, "on": news, "nx": seen})[0], news)
        rec = t12.company_record(rows, 5, TODAY, lambda u: docs[u].encode(), None, None, "Micron Technology Inc")
        self.assertEqual((len(rec["on"]), rec["nx"], t12.company_record(recent([("8-K","2026-11-20","0000000001-26-000060","k.htm","9.01")]), 5, TODAY, None)), (2, ["000000000126000050", "000000000126000052"], {}))
        rfail = recent([("424B5","2026-10-01","0000000001-26-000020","atm.htm"),("S-3","2026-06-01","0000000001-26-000021","s3.htm"),("8-K","2026-11-20","0000000001-26-000050","k701.htm","7.01")])
        rec_f = t12.company_record(rfail, 5, TODAY, lambda u: (_ for _ in ()).throw(OSError("HTTP 404")) if u.endswith(("atm.htm", "index.json")) else {"s3.htm": S3_COVER, "k701.htm": f"<p>{POSITIVE[1]}</p>"}[u.rsplit("/", 1)[1]].encode(), None, None, "Micron Technology Inc")
        self.assertEqual((rec_f["atm"], rec_f["on"][0][1]), ({"sh": ["S-3", "2026-06-01", "5/000000000126000021/s3.htm", 5e8]}, POSITIVE[1])); self.assertNotIn("nx", rec_f)
        for error in (sec_lock.SecLockBusy("busy"), TimeoutError("SEC_FILINGS_BUDGET_EXHAUSTED")):
            with self.assertRaises(type(error)): t12.company_record(recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm")]), 5, TODAY, lambda _u, err=error: (_ for _ in ()).throw(err))

if __name__ == "__main__": unittest.main()
