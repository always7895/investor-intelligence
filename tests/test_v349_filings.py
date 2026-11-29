"""v3.4.9 (9, 10, 12): the cohort's SEC filings read from submissions and filing documents: merger notes, shelf / 424B5 / ATM sales, order announcements.
Synthetic filers, no network. The job runs under the SEC limiter (<= 8 req/s), the shared deadline and the request cap, and never writes KV."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sec_filings_t12 as t12  # noqa: E402
import v345_collect as offslot  # noqa: E402
import v349_seal_blocks as blocks  # noqa: E402

NOW = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc)
TODAY = NOW.date()


def recent(rows):
    """rows: (form, filed, accession, primary document[, items])."""
    return {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "accessionNumber": [r[2] for r in rows],
            "primaryDocument": [r[3] for r in rows], "items": [r[4] if len(r) > 4 else "" for r in rows]}


class MergerNotes(unittest.TestCase):
    def test_a_425_gives_a_note_with_its_date_and_filing_path_and_none_gives_nothing(self):
        rows = recent([("8-K", "2026-11-20", "0000000001-26-000001", "a.htm"), ("425", "2026-11-02", "0001193125-26-442758", "d163169d425.htm"),
                       ("DEFM14A", "2026-11-10", "0001193125-26-500000", "defm.htm"), ("S-4", "2026-08-01", "0001193125-26-000002", "old.htm")])
        self.assertEqual(t12.ma_filings(rows, 1633978, TODAY), [["DEFM14A", "2026-11-10", "1633978/000119312526500000/defm.htm"],
                                                             ["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]])   # newest first; the August S-4 is outside 30 days
        self.assertEqual(t12.ma_filings(recent([("8-K", "2026-11-20", "0000000001-26-000001", "a.htm")]), 1, TODAY), [])
        self.assertEqual(t12.company_record(recent([("10-Q", "2026-11-01", "0000000001-26-000003", "q.htm")]), 1, TODAY, None), {})   # nothing found: no key at all

    def test_a_bad_accession_is_skipped_and_a_directory_in_the_document_name_is_cut(self):
        rows = recent([("425", "2026-11-02", "123", "x.htm"), ("425", "2026-11-03", "0001193125-26-442758", "dir/x.htm"), ("SC TO-T", "2026-11-04", "0001193125-26-442759", "tender.htm")])
        self.assertEqual(t12.ma_filings(rows, 7, TODAY), [["SC TO-T", "2026-11-04", "7/000119312526442759/tender.htm"], ["425", "2026-11-03", "7/000119312526442758/x.htm"]])


def tickers_doc(names):
    return json.dumps({str(i): {"cik_str": cik, "ticker": t, "title": t} for i, (t, cik) in enumerate(names.items())}).encode()


class JobBase(unittest.TestCase):
    NAMES = {"MU": 723125, "LITE": 1633978, "NVDA": 1045810}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "runtime"
        (self.root / "config").mkdir(parents=True)
        self.cache = Path(self.tmp.name) / "Cache" / "sec_companyfacts"
        self.cache.mkdir(parents=True)
        (self.cache / "company_tickers.json").write_bytes(tickers_doc(self.NAMES))
        symbols = [*self.NAMES, "SIVE.ST"]
        (self.root / "config" / "bottleneck-layers-v3.json").write_text(
            json.dumps({"layers": [{"id": "x", "name_zh": "測試層", "capturers": [{"symbol": s} for s in symbols]}]}), encoding="utf-8")
        self.calls: list[str] = []
        self.sleeps: list[float] = []
        self.subs = {1633978: recent([("425", "2026-11-02", "0001193125-26-442758", "d163169d425.htm")]), 723125: recent([]), 1045810: recent([])}

    def fetch(self, fail=()):
        def go(url):
            self.calls.append(url)
            if "/submissions/" in url:
                cik = int(url.rsplit("CIK", 1)[1][:10])
                if cik in fail:
                    raise OSError("HTTP 500")
                return json.dumps({"cik": cik, "filings": {"recent": self.subs[cik]}}).encode()
            raise AssertionError(url)
        return go

    def run_job(self, now=NOW, **kw):
        limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: sum(self.sleeps), sleep_fn=self.sleeps.append)
        return offslot.collect_sec_filings(self.root, now, fetch=kw.pop("fetch", None) or self.fetch(), limiter=limiter, cache_dir=self.cache, **kw)

    def payload(self, now=NOW):
        return offslot.load_fresh_cache(self.root, "sec_filings", now)["payload"]


class Job(JobBase):
    def test_the_job_reads_each_us_name_once_under_the_limiter_and_keeps_only_found_facts(self):
        res = self.run_job()
        self.assertEqual((res["status"], res["requests"], res["names"]), ("OK", 3, 3))        # SIVE.ST (non-US) is not read
        self.assertTrue(all("/submissions/" in c for c in self.calls))
        self.assertGreaterEqual(sum(self.sleeps), 2 / 8.0 - 1e-9)                               # never faster than 8 requests a second
        recs = self.payload()["records"]
        self.assertEqual(recs["LITE"]["ma"], [["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]])
        self.assertNotIn("ma", recs["MU"])
        self.assertTrue(self.payload()["complete"])
        self.assertEqual(self.run_job()["status"], "SKIPPED_FRESH")

    def test_a_failure_keeps_the_last_good_record_and_three_failures_mark_it(self):
        self.run_job()
        t = NOW + timedelta(days=1)
        res = self.run_job(t, fetch=self.fetch(fail=(1633978,)))
        self.assertEqual((res["status"], res["failed"]), ("PARTIAL", 1))
        self.assertEqual(self.payload(t)["records"]["LITE"]["ma"][0][0], "425")              # the last good record stays, counted as one failure
        self.assertEqual(self.payload(t)["records"]["LITE"]["f"], 1)
        for _ in range(2):
            t += timedelta(days=1)
            self.run_job(t, fetch=self.fetch(fail=(1633978,)))
        self.assertEqual(self.payload(t)["records"]["LITE"], {"st": "FETCH_FAILED", "f": 3})

    def test_a_deadline_stops_the_run_partial_and_too_little_time_skips_it(self):
        ticks = iter(range(0, 10000, 100))
        res = self.run_job(deadline=250.0, clock_fn=lambda: float(next(ticks)))              # the third name starts after the deadline
        self.assertEqual(res["status"], "PARTIAL")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse(self.payload()["complete"])
        skipped = offslot.collect_sec_filings(self.root, NOW, fetch=self.fetch(), cache_dir=self.cache, force=True, deadline=10.0, clock_fn=lambda: 0.0)
        self.assertEqual(skipped["status"], "SKIPPED_DEADLINE")

    def test_a_partial_run_is_resumed_not_skipped_and_an_exhausted_request_budget_is_a_run_stop_not_a_failure(self):
        old = offslot.SEC_FILINGS_MAX_REQUESTS
        offslot.SEC_FILINGS_MAX_REQUESTS = 1
        try:
            res = self.run_job()
        finally:
            offslot.SEC_FILINGS_MAX_REQUESTS = old
        self.assertEqual((res["status"], res["failed"], res["processed"]), ("PARTIAL", 0, 1))
        self.assertTrue(all("f" not in r for r in self.payload()["records"].values()))      # no company is charged for the run's budget
        self.assertFalse(self.payload()["complete"])
        self.assertEqual(self.run_job()["status"], "OK")                                      # the PARTIAL cache does not block the next run
        self.assertEqual(self.run_job()["status"], "SKIPPED_FRESH")                           # a complete one does

    def test_the_job_is_in_the_collector_order_before_the_long_universe_job(self):
        self.assertIn("sec_filings", offslot.COLLECTOR_ORDER)
        self.assertLess(offslot.COLLECTOR_ORDER.index("sec_filings"), offslot.COLLECTOR_ORDER.index("sec_universe"))


class Seal(JobBase):
    def test_the_ma_key_comes_from_the_fresh_cache_only(self):
        self.run_job()
        got = blocks.deep_cards(self.root, NOW, ["LITE", "MU"])
        self.assertEqual(got["LITE"]["ma"], [["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]])
        self.assertEqual(set(got["MU"]), {"ly"})                                              # no merger form: no 併購 key
        self.assertNotIn("ma", blocks.deep_cards(self.root, NOW + timedelta(days=5), ["LITE"]).get("LITE", {}))   # a cache older than 72 h is not sealed



S3_COVER = "<html><body>PROSPECTUS We may offer and sell from time to time, in one or more offerings, securities up to an aggregate offering price of $500,000,000. See Risk Factors.</body></html>"
S3_COVER_INITIAL = "We may offer securities having an aggregate initial offering price of up to $300 million."
ATM_424B5 = ("<p>We have entered into a sales agreement with a sales agent relating to shares of our common stock offered by this prospectus supplement. "
             "Sales may be made in at-the-market offerings. We may offer and sell shares having an aggregate offering price of up to $150,000,000.</p>")
PLAIN_424B5 = "<p>We are offering 5,000,000 shares of common stock in an underwritten public offering. The underwriters have an option to purchase additional shares.</p>"
TENQ_SALE = ("<p>Liquidity. We are party to an Equity Distribution Agreement. During the three months ended September 30, 2026, we sold 1,200,000 shares of common stock "
             "under the at-the-market program for gross proceeds of $45.2 million. Other text follows.</p>")
TENQ_QUIET = "<p>We have an at-the-market program but did not sell any shares during the quarter. We may sell shares in the future.</p>"
FACTS_TAG = {"facts": {"us-gaap": {"ProceedsFromIssuanceOfCommonStockAtTheMarketOffering": {"units": {"USD": [
    {"val": 7.0e7, "form": "10-Q", "filed": "2026-11-05", "accn": "0000000001-26-000010", "end": "2026-09-30"}]}}}}}
DOC20 = "5/000000000126000020/atm.htm"
DOC10 = "5/000000000126000010/q.htm"


class AtmText(unittest.TestCase):
    def test_shelf_cap_reads_the_cover_ceiling_only(self):
        self.assertEqual(t12.shelf_cap(S3_COVER), 5e8)
        self.assertEqual(t12.shelf_cap(S3_COVER_INITIAL), 3e8)
        self.assertIsNone(t12.shelf_cap("<p>Automatic shelf registration of an unspecified amount of securities.</p>"))

    def test_an_atm_prospectus_is_flagged_with_its_program_size_and_an_ordinary_offering_is_not(self):
        rows = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm"), ("S-3", "2026-06-01", "0000000001-26-000021", "s3.htm")])
        docs = {t12.EDGAR + DOC20: ATM_424B5, t12.EDGAR + "5/000000000126000021/s3.htm": S3_COVER}
        got = t12.shelf_and_prospectus(rows, 5, TODAY, lambda url: docs[url].encode())
        self.assertEqual(got, {"sh": ["S-3", "2026-06-01", "5/000000000126000021/s3.htm", 5e8], "p": ["2026-10-01", DOC20, 1, 1.5e8]})
        docs[t12.EDGAR + DOC20] = PLAIN_424B5
        self.assertEqual(t12.shelf_and_prospectus(rows, 5, TODAY, lambda url: docs[url].encode())["p"][2:], [0, None])

    def test_an_automatic_shelf_has_no_ceiling_and_a_shelf_older_than_three_years_or_no_filing_gives_nothing(self):
        rows = recent([("S-3ASR", "2026-05-01", "0000000001-26-000030", "asr.htm"), ("424B5", "2024-10-01", "0000000001-24-000031", "old.htm")])
        got = t12.shelf_and_prospectus(rows, 5, TODAY, lambda url: (_ for _ in ()).throw(AssertionError(url)))   # nothing is read: an ASR has no cover ceiling, the 424B5 is over a year old
        self.assertEqual(got, {"sh": ["S-3ASR", "2026-05-01", "5/000000000126000030/asr.htm", None]})
        self.assertEqual(t12.shelf_and_prospectus(recent([("S-3", "2022-01-01", "0000000001-22-000001", "x.htm")]), 5, TODAY, None), {})
        self.assertEqual(t12.company_record(recent([("8-K", "2026-11-01", "0000000001-26-000002", "k.htm")]), 5, TODAY, None), {})   # none: no atm key

    def test_the_atm_words_far_below_the_cover_are_a_plan_of_distribution_not_a_program(self):
        generic = "<p>" + "Prospectus supplement for notes. " * 400 + 'We may sell in "at the market" offerings within the meaning of Rule 415(a)(4).</p>'
        rows = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm")])
        self.assertEqual(t12.shelf_and_prospectus(rows, 5, TODAY, lambda url: generic.encode())["p"][2:], [0, None])
        self.assertEqual(t12.shelf_and_prospectus(rows, 5, TODAY, lambda url: ATM_424B5.replace("<p>", "<p>" + "x " * 20).encode())["p"][2], 1)   # the cover words still count

    def test_documents_already_read_for_the_same_path_are_not_read_again(self):
        rows = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm")])
        prev = {"pv": t12.PARSER_VERSION, "atm": {"p": ["2026-10-01", DOC20, 1, 1.5e8]}}
        self.assertEqual(t12.shelf_and_prospectus(rows, 5, TODAY, None, prev)["p"], prev["atm"]["p"])   # get=None would raise if it were called
        with self.assertRaises(TypeError):                                                              # a record of another parser version is never reused
            t12.shelf_and_prospectus(rows, 5, TODAY, None, {**prev, "pv": t12.PARSER_VERSION - 1})

    def test_a_ten_q_sale_is_a_tag_or_a_sentence_and_a_quiet_quarter_is_nothing(self):
        q = recent([("10-Q", "2026-11-05", "0000000001-26-000010", "q.htm")])
        self.assertEqual(t12.quarterly_atm_sales(q, 5, TODAY, FACTS_TAG, None), ["2026-11-05", None, 7.0e7, "tag", DOC10])   # the tag wins, no text read
        got = t12.quarterly_atm_sales(q, 5, TODAY, None, lambda url: TENQ_SALE.encode())
        self.assertEqual((got[0], got[2], got[3], got[4]), ("2026-11-05", 45.2e6, "text", DOC10))
        self.assertIn("sold 1,200,000 shares", got[1])
        self.assertIsNone(t12.quarterly_atm_sales(q, 5, TODAY, None, lambda url: TENQ_QUIET.encode()))
        cap = "<p>We are party to a sales agreement for the sale of up to $500 million of common stock in at-the-market offerings; we sold shares during the quarter under the at-the-market program for gross proceeds of $55.0 million.</p>"
        self.assertEqual(t12.atm_sales_sentence(cap)[1], 55.0e6)                                  # the cap is never the amount
        vague = "<p>The at-the-market sales agreement allows sales of up to $500 million and shares were sold during the quarter.</p>"
        self.assertIsNone(t12.atm_sales_sentence(vague)[1])                                       # ambiguous: no amount
        long = "<p>" + "Under the at-the-market sales agreement with several agents covering many classes of securities " * 3 + "we sold 278,114 shares for gross proceeds of $55.0 million and more.</p>"
        text, amount = t12.atm_sales_sentence(long)
        self.assertTrue(amount == 55.0e6 and "$55.0 million" in text and len(text) <= 202 and text.startswith("…"), text)
        text = t12.atm_sales_sentence("<p>The at-the-market program sold shares " + "of common stock " * 30 + "for gross proceeds of $9 million.</p>")[0]
        self.assertTrue("$9 million" in text, text)
        text = t12.atm_sales_sentence("<p>The at-the-market program sold shares for gross proceeds of $9 million " + "under many terms " * 30 + "end.</p>")[0]
        self.assertTrue(text.endswith("…") and "$9 million" in text and " " + text[-2] != "  ", text)
        old = recent([("10-Q", "2026-05-05", "0000000001-26-000011", "q.htm")])
        self.assertIsNone(t12.quarterly_atm_sales(old, 5, TODAY, FACTS_TAG, None))                      # a 10-Q older than 135 days is no current disclosure

    def test_the_company_record_reads_the_ten_q_only_for_an_atm_name(self):
        rows = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm"), ("10-Q", "2026-11-05", "0000000001-26-000010", "q.htm")])
        docs = {t12.EDGAR + DOC20: ATM_424B5, t12.EDGAR + DOC10: TENQ_SALE}
        reads = []
        rec = t12.company_record(rows, 5, TODAY, lambda url: reads.append(url) or docs[url].encode())
        self.assertEqual(sorted(rec["atm"]), ["p", "q"])
        docs[t12.EDGAR + DOC20] = PLAIN_424B5
        reads.clear()
        rec = t12.company_record(rows, 5, TODAY, lambda url: reads.append(url) or docs[url].encode())
        self.assertEqual((sorted(rec["atm"]), len(reads)), (["p"], 1))                                  # no ATM, no shelf, no tag: the 10-Q is not opened
        shelf = recent([("S-3ASR", "2026-05-01", "0000000001-26-000030", "asr.htm"), ("10-Q", "2026-11-05", "0000000001-26-000010", "q.htm")])
        docs[t12.EDGAR + "5/000000000126000030/asr.htm"] = ""
        rec = t12.company_record(shelf, 5, TODAY, lambda url: docs[url].encode())
        self.assertEqual(sorted(rec["atm"]), ["q", "sh"])                                               # a shelf name's 10-Q is read: the sale sentence is found


class AtmReason(unittest.TestCase):
    def test_the_thesis_phase_thresholds_and_the_unknown_case(self):
        sale = {"q": ["2026-11-05", None, 1.0, "tag", None]}
        atm = lambda cap: {"p": ["2026-10-01", "5/1/a.htm", 1, cap]}   # noqa: E731
        self.assertEqual(blocks.atm_reason(atm(5.0e8), 1e9), ["ATM_BLOCK", 50.0])
        self.assertEqual(blocks.atm_reason(atm(1.0e8), 1e9), ["ATM_OVERHANG", 10.0])
        self.assertIsNone(blocks.atm_reason(atm(1.0e7), 1e9))                                           # below 5 % of the market cap: no flag
        self.assertEqual(blocks.atm_reason(atm(1.0e8), None), ["ATM_CAPACITY_UNKNOWN", None])           # no market cap: shown, never safe
        self.assertEqual(blocks.atm_reason(sale, 1e9), ["ATM_CAPACITY_UNKNOWN", None])
        self.assertIsNone(blocks.atm_reason({"p": ["2026-10-01", "5/1/a.htm", 0, None]}, 1e9))          # an ordinary 424B5 is no ATM
        self.assertIsNone(blocks.atm_reason({"sh": ["S-3", "2026-06-01", "5/1/s.htm", 5e8]}, 1e9))      # a shelf alone is no ATM


class AtmSeal(JobBase):
    def test_the_job_seals_atm_with_the_block_reason_from_the_sealed_market_cap_and_none_gives_no_key(self):
        self.subs[1633978] = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm"), ("S-3", "2026-06-01", "0000000001-26-000021", "s3.htm"),
                                     ("10-Q", "2026-11-05", "0000000001-26-000010", "q.htm")])
        docs = {t12.EDGAR + "1633978/000000000126000020/atm.htm": ATM_424B5, t12.EDGAR + "1633978/000000000126000021/s3.htm": S3_COVER,
                t12.EDGAR + "1633978/000000000126000010/q.htm": TENQ_SALE}
        inner = self.fetch()
        self.run_job(fetch=lambda url: docs[url].encode() if url in docs else inner(url))
        got = blocks.deep_cards(self.root, NOW, ["LITE", "MU"], {"LITE": 1.0e9})
        self.assertEqual(got["LITE"]["atm"]["ab"], ["ATM_OVERHANG", 15.0])
        self.assertEqual(sorted(got["LITE"]["atm"]), ["ab", "p", "q", "sh"])
        self.assertNotIn("atm", got["MU"])
        self.assertEqual(self.payload()["requests"], 6)                                                 # 3 submissions + S-3 + 424B5 + 10-Q



# labelled set (item 12): every NEGATIVE must be dropped (zero false positives); the POSITIVES are real order / supply / award announcements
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


class OrderNews(unittest.TestCase):
    def test_zero_false_positives_on_the_labelled_negatives_and_the_real_awards_are_kept(self):
        for sentence in NEGATIVE:
            self.assertEqual(t12.order_sentences(f"<p>{sentence}</p>", "Micron Technology Inc"), [], sentence)
        got = {s[0]: s for sentence in POSITIVE for s in t12.order_sentences(f"<p>{sentence}</p>", "Micron Technology Inc")}
        self.assertEqual(sorted(got), sorted(POSITIVE))
        self.assertEqual((got[POSITIVE[0]][1], got[POSITIVE[0]][2]), (1.2e9, "Dell Technologies Inc"))
        self.assertEqual((got[POSITIVE[1]][1], got[POSITIVE[1]][2]), (85e6, None))                       # an amount alone is enough
        self.assertEqual((got[POSITIVE[3]][1], got[POSITIVE[3]][2]), (None, "Lockheed Martin Corporation"))   # a customer name alone is enough

    def test_html_entities_are_decoded_and_a_table_row_is_no_sentence(self):
        got = t12.order_sentences("<p>Our total backlog reached a record $63.7&nbsp;billion at the end of the quarter, up strongly from last year.</p>")
        self.assertEqual((got[0][1], "&nbsp;" in got[0][0]), (63.7e9, False))                              # the unit survives the entity
        self.assertEqual(t12.order_sentences("<p>Backlog &nbsp; $ 31,114,966 &nbsp; $ 51,885,113 &nbsp; $ 21,944,092 &nbsp; $ 36,166,706</p>"), [])

    def test_the_registrant_is_never_its_own_customer(self):
        self.assertEqual(t12.order_sentences("<p>The Company received a purchase order from Acme Holdings.</p>", "Acme Holdings Inc"), [])

    def test_a_long_sentence_is_cut_at_a_word_and_marked(self):
        got = t12.order_sentences("<p>We received a purchase order from Amazon Inc. " + "for components " * 40 + "worth $5 million.</p>")
        self.assertTrue(got[0][0].endswith("…") and len(got[0][0]) <= t12.SENTENCE_MAX + 1)

    def rows(self):
        return recent([("8-K", "2026-11-20", "0000000001-26-000050", "k701.htm", "7.01,9.01"), ("8-K", "2026-11-18", "0000000001-26-000051", "k202.htm", "2.02"),
                       ("8-K", "2026-11-10", "0000000001-26-000052", "k101.htm", "1.01"), ("8-K", "2026-08-01", "0000000001-26-000053", "kold.htm", "7.01")])

    def docs(self):
        base = t12.EDGAR + "5/"
        return {base + "000000000126000050/index.json": json.dumps({"directory": {"item": [{"name": "k701.htm"}, {"name": "d1ex991.htm"}, {"name": "d1ex992.htm"}]}}),
                base + "000000000126000050/k701.htm": "<p>Item 7.01 Regulation FD. See Exhibit 99.1.</p>",
                base + "000000000126000050/d1ex991.htm": "<p>" + POSITIVE[1] + " " + NEGATIVE[0] + "</p>",
                base + "000000000126000052/index.json": json.dumps({"directory": {"item": [{"name": "k101.htm"}]}}),
                base + "000000000126000052/k101.htm": "<p>" + NEGATIVE[1] + " " + POSITIVE[3] + "</p>"}

    def test_8k_items_1_01_7_01_8_01_inside_60_days_with_their_ex99_each_read_once(self):
        docs, reads = self.docs(), []
        get = lambda url: reads.append(url) or docs[url].encode()   # noqa: E731
        news, seen = t12.order_news(self.rows(), 5, TODAY, get, "Micron Technology Inc")
        self.assertEqual([(n[0], n[1], n[2], n[4]) for n in news], [("2026-11-20", POSITIVE[1], 85e6, "5/000000000126000050/d1ex991.htm"),
                                                                  ("2026-11-10", POSITIVE[3], None, "5/000000000126000052/k101.htm")])   # newest first, dated, with the document path
        self.assertNotIn(t12.EDGAR + "5/000000000126000051/k202.htm", reads)                          # Item 2.02 only: never opened
        self.assertFalse(any("000000000126000053" in u for u in reads))                                # older than 60 days: never opened
        self.assertEqual(seen, ["000000000126000050", "000000000126000052"])
        prev = {"pv": t12.PARSER_VERSION, "on": news, "nx": seen}
        again, _ = t12.order_news(self.rows(), 5, TODAY, lambda url: (_ for _ in ()).throw(AssertionError(url)), "Micron Technology Inc", prev)
        self.assertEqual(again, news)                                                                  # nothing is read twice and the kept sentences stay

    def test_the_company_record_carries_on_and_the_processed_accessions_and_none_gives_no_key(self):
        docs = self.docs()
        rec = t12.company_record(self.rows(), 5, TODAY, lambda url: docs[url].encode(), None, None, "Micron Technology Inc")
        self.assertEqual((len(rec["on"]), rec["nx"]), (2, ["000000000126000050", "000000000126000052"]))
        quiet = t12.company_record(recent([("8-K", "2026-11-20", "0000000001-26-000060", "k.htm", "9.01")]), 5, TODAY, None)   # 9.01 (exhibits) is no classified item
        self.assertEqual(quiet, {})


class OrderNewsSeal(JobBase):
    def test_the_job_seals_on_with_the_filing_date_and_link_and_the_kv_budget_is_unchanged(self):
        docs = {t12.EDGAR + "1633978/000000000126000050/index.json": json.dumps({"directory": {"item": [{"name": "d1ex991.htm"}]}}),
                t12.EDGAR + "1633978/000000000126000050/k701.htm": "<p>Item 7.01.</p>", t12.EDGAR + "1633978/000000000126000050/d1ex991.htm": "<p>" + POSITIVE[1] + "</p>"}
        self.subs[1633978] = recent([("8-K", "2026-11-20", "0000000001-26-000050", "k701.htm", "7.01")])
        inner = self.fetch()
        self.run_job(fetch=lambda url: docs[url].encode() if url in docs else inner(url))
        got = blocks.deep_cards(self.root, NOW, ["LITE", "MU"])
        self.assertEqual(got["LITE"]["on"], [["2026-11-20", POSITIVE[1], 85e6, None, "1633978/000000000126000050/d1ex991.htm"]])
        self.assertNotIn("on", got["MU"])
        self.assertEqual(self.payload()["requests"], 6)                                              # 3 submissions + index + primary + Ex.99
        self.assertLessEqual(self.payload()["requests"] / 8.0, 1.0)



class FailSoft(unittest.TestCase):
    def test_one_unreadable_document_costs_only_that_document_and_is_tried_again(self):
        rows = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm"), ("S-3", "2026-06-01", "0000000001-26-000021", "s3.htm"),
                       ("8-K", "2026-11-20", "0000000001-26-000050", "k701.htm", "7.01")])

        def get(url):
            if url.endswith("atm.htm") or url.endswith("index.json"):
                raise OSError("HTTP 404")
            return {"s3.htm": S3_COVER, "k701.htm": "<p>" + POSITIVE[1] + "</p>"}[url.rsplit("/", 1)[1]].encode()
        rec = t12.company_record(rows, 5, TODAY, get, None, None, "Micron Technology Inc")
        self.assertEqual(rec["atm"], {"sh": ["S-3", "2026-06-01", "5/000000000126000021/s3.htm", 5e8]})   # the 424B5 is missing, the shelf stays
        self.assertEqual(rec["on"][0][1], POSITIVE[1])                                                    # the primary 8-K is read although its index is not
        self.assertNotIn("nx", rec)                                                                       # an accession that was not fully read is read again next run

    def test_a_busy_lock_and_an_exhausted_budget_stop_the_company(self):
        import v345_sec_lock as sec_lock
        rows = recent([("424B5", "2026-10-01", "0000000001-26-000020", "atm.htm")])
        for error in (sec_lock.SecLockBusy("busy"), TimeoutError("SEC_FILINGS_BUDGET_EXHAUSTED")):
            def get(url, error=error):
                raise error
            with self.assertRaises(type(error)):
                t12.company_record(rows, 5, TODAY, get)


if __name__ == "__main__":
    unittest.main()
