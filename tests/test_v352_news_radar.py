"""v3.5.2 T2: the news_radar collector job. Recorded/synthetic fixtures only (injected fetchers), no network, no KV."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import v345_collect as offslot  # noqa: E402
import v352_news_radar as radar  # noqa: E402

NOW = datetime(2026, 11, 30, 4, 0, tzinfo=timezone.utc)
CIK = {"A": 1090872, "ON": 1097864, "IT": 749251, "MU": 723125, "TGT": 27419, "NVDA": 1045810, "AAOI": 1158114}
TICKERS = json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": [
    [1090872, "Agilent Technologies, Inc.", "A", "NYSE"], [1097864, "ON Semiconductor Corp", "ON", "Nasdaq"], [749251, "Gartner Inc", "IT", "NYSE"],
    [723125, "MICRON TECHNOLOGY INC", "MU", "Nasdaq"], [27419, "TARGET Corp", "TGT", "NYSE"], [1045810, "NVIDIA CORP", "NVDA", "Nasdaq"],
    [1158114, "Applied Optoelectronics, Inc.", "AAOI", "Nasdaq"], [900001, "Zeta Systems Inc", "ZETA", "Nasdaq"], [900002, "Zeta Systems Corp", "ZETB", "Nasdaq"]]}).encode()


def rss(*items: tuple[str, str, str]) -> bytes:
    body = "".join(f"<item><title>{t}</title><link>https://n.example/{k}</link><guid>{k}</guid><pubDate>{d}</pubDate></item>" for t, k, d in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


def atom(*entries: tuple[str, str]) -> bytes:
    body = "".join(f"<entry><title>{t}</title><id>urn:tag:sec.gov,2008:accession-number={a}</id><updated>2026-11-30T09:30:00+08:00</updated></entry>" for t, a in entries)
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>x</title>{body}</feed>'.encode()


TODAY_H = "Mon, 30 Nov 2026 02:00:00 GMT"
GOOGLE = rss(("Micron Technology (NASDAQ: MU) lifts HBM output - Reuters", "g1", TODAY_H), ("Target date funds see inflows - Bloomberg", "g2", TODAY_H),
             ("Applied Optoelectronics wins a big order - Barrons", "g3", TODAY_H), ("Sivers laser demand $SIVE - X", "g4", TODAY_H),
             ("Old story about Micron Technology - Y", "g5", "Fri, 20 Nov 2026 02:00:00 GMT"))
WIRE = rss(("NVIDIA CORP announces a supply agreement (NASDAQ: NVDA)", "w1", TODAY_H), ("Micron Technology announces a notes offering", "w2", TODAY_H))
SEC8K = atom(("8-K - NVIDIA CORP (0001045810) (Filer)", "0001045810-26-000001"))
SEC4 = atom(("4 - MICRON TECHNOLOGY INC (0000723125) (Issuer)", "0000723125-26-000002"), ("4 - Doe John (0001234567) (Reporting)", "0000723125-26-000002"))
SEC13D = atom()


class Web:
    """Fake public web: robots.txt per host, feed per host (bytes, or an exception to raise), call log."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.hosts = {"news.google.com": GOOGLE, "www.globenewswire.com": WIRE, "www.prnewswire.com": rss(), "feed.businesswire.com": rss(),
                      "www.cnbc.com": rss(), "feeds.content.dowjones.io": rss(), "www.nasdaq.com": rss(), "feeds.finance.yahoo.com": rss()}
        self.robots: dict[str, bytes | Exception] = {}

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        host = url.split("/")[2]
        what = self.robots.get(host, b"User-agent: *\nAllow: /\n") if url.endswith("/robots.txt") else self.hosts[host]
        if isinstance(what, Exception):
            raise what
        return what

    def count(self, host: str, *, robots: bool = False) -> int:
        return sum(1 for u in self.calls if u.split("/")[2] == host and u.endswith("/robots.txt") == robots)


def http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x.example/", code, "err", {}, None)  # type: ignore[arg-type]


class RadarCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "V213Runtime"
        (self.root / "config").mkdir(parents=True)
        shutil.copy(ROOT / "config" / "news-radar-v1.json", self.root / "config")
        self.tickers = Path(tmp.name) / "Cache" / "company_tickers_exchange.json"
        self.tickers.parent.mkdir(parents=True)
        self.tickers.write_bytes(TICKERS)
        self.fresh_tickers()
        self.web = Web()
        self.sec_calls: list[str] = []
        self.sec_feeds = {"type=8-K": SEC8K, "type=4&": SEC4, "type=SC%2013D": SEC13D, "type=SCHEDULE%2013D": SEC13D}

    def sec(self, url: str) -> bytes:
        self.sec_calls.append(url)
        if url.endswith("company_tickers_exchange.json"):
            return TICKERS
        return next(body for marker, body in self.sec_feeds.items() if marker in url)

    def fresh_tickers(self) -> None:
        # The ticker file age is read from its real mtime against the injected clock: pin it one hour before NOW so the tests do not depend on today's date.
        stamp = (NOW - timedelta(hours=1)).timestamp()
        os.utime(self.tickers, (stamp, stamp))

    def run_job(self, now: datetime = NOW, **kw):
        kw.setdefault("candidates", ["MU", "NVDA"])
        return radar.collect(self.root, now, force=True, fetch=self.web, sec_fetch=self.sec, sleep_fn=lambda s: None, tickers_file=self.tickers, **kw)

    def payload(self) -> dict:
        return offslot.load_fresh_cache(self.root, "news_radar", NOW + timedelta(days=30), ignore_age=True)["payload"]

    def heat(self) -> dict[int, dict]:
        return {r["cik"]: r for r in self.payload()["heat"]}


class MappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.m = radar.Matcher(offslot.parse_sec_universe(TICKERS), json.loads((ROOT / "config" / "news-radar-v1.json").read_text(encoding="utf-8")))

    def test_short_and_common_tickers_need_a_cashtag_or_company_name(self):
        for text in ("A new report says IT spending is up, so turn ON the lights", "ALL ON IT", "Strength on Semiconductor stocks", "Target date funds", "A Micron rumour"):
            self.assertEqual(self.m.find(text), set(), text)
        self.assertEqual(self.m.find("$A beats estimates"), {CIK["A"]})
        self.assertEqual(self.m.find("$ON and $IT rally"), {CIK["ON"], CIK["IT"]})
        self.assertEqual(self.m.find("Gartner (NYSE: IT) cuts outlook"), {CIK["IT"]})
        self.assertEqual(self.m.find("ON Semiconductor wins a design"), {CIK["ON"]})
        self.assertEqual(self.m.find("Target (NYSE: TGT) misses"), {CIK["TGT"]})

    def test_company_names_match_with_a_capital_and_not_as_common_words(self):
        self.assertEqual(self.m.find("Micron Technology rallies"), {CIK["MU"]})
        self.assertEqual(self.m.find("micron technology rallies"), set())
        self.assertEqual(self.m.find("Agilent Technologies and Applied Optoelectronics"), {CIK["A"], CIK["AAOI"]})

    def test_exchange_tags_in_any_case_and_single_word_names_need_a_tag_or_a_candidate(self):
        self.assertEqual(self.m.find("Micron (Nasdaq: MU) rises"), {CIK["MU"]})
        self.assertEqual(self.m.find("Gartner says demand is up"), set())
        self.assertEqual(self.m.drops["SINGLE_WORD_UNCONFIRMED"], 1)
        self.assertEqual(self.m.find("Gartner (NYSE: IT) says demand is up"), {CIK["IT"]})
        self.m.trusted = {CIK["IT"]}
        self.assertEqual(self.m.find("Gartner says demand is up"), {CIK["IT"]})

    def test_unknown_tags_and_ambiguous_names_are_dropped_and_counted(self):
        self.assertEqual(self.m.find("$ZZZZ moons, Zeta Systems jumps, $ZETA is one"), {900001})
        self.assertEqual(dict(self.m.drops), {"UNMAPPED": 1, "AMBIGUOUS": 1})


class JobTests(RadarCase):
    def test_end_to_end_heat_gates_and_counts(self):
        res = self.run_job()
        self.assertEqual(res["status"], "OK")
        heat = self.heat()
        self.assertEqual(heat[CIK["NVDA"]]["sources"], ["sec_8k", "wire"])
        self.assertTrue(heat[CIK["NVDA"]]["eight_k"] and heat[CIK["NVDA"]]["gate_ok"])
        self.assertEqual(heat[CIK["MU"]]["sources"], ["media", "sec_form4", "wire"])
        self.assertEqual(heat[CIK["MU"]]["mentions"], 3)      # one Google headline (the old one is dropped), one wire release, one Form 4
        self.assertTrue(heat[CIK["MU"]]["gate_ok"] and not heat[CIK["MU"]]["eight_k"])
        self.assertEqual((heat[CIK["AAOI"]]["sources"], heat[CIK["AAOI"]]["gate_ok"]), (["media"], False))   # one source, no 8-K: not eligible for the pool
        self.assertNotIn(CIK["TGT"], heat)                    # "Target date funds" is not the company
        self.assertNotIn(1234567, heat)                       # the Form 4 reporting person row is not the issuer
        self.assertEqual(self.payload()["dropped_per_document"], {"NO_COMPANY": 24, "OLD_ITEM": 12, "SEC_ROLE": 2, "UNMAPPED": 12})   # per fetched document: 12 Google URLs share one fixture, 2 Form 4 pages
        self.assertEqual(self.payload()["heat"][0]["gate_ok"], True)   # gated names first
        self.assertEqual(heat[CIK["NVDA"]]["first_seen"], "2026-11-30T01:30:00Z")   # the Atom +08:00 stamp, in UTC

    def test_nothing_is_stored_but_counts_ids_and_times_and_no_kv_or_stray_files(self):
        before = {p for p in self.root.rglob("*")}
        self.run_job()
        new = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p not in before and p.is_file()}
        allowed = ("data/cache/news_radar/", "data/cache/news_radar/latest.json", "data/v342-publication/sec-fair-access.lock")
        self.assertTrue(all(n.startswith(allowed[0]) or n in allowed for n in new), new)
        files = list((self.root / "data" / "cache" / "news_radar").rglob("*.json"))
        blob = " ".join(p.read_text(encoding="utf-8") for p in files)   # the response cache included
        for text in ("Micron Technology (NASDAQ", "Reuters", "supply agreement", "n.example", "<item>", "<title>", "<entry>", "HBM"):
            self.assertNotIn(text, blob)
        cached = [json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "data" / "cache" / "news_radar" / "http").glob("*.json")]
        self.assertTrue(cached and all(set(doc) <= {"at", "obs", "body"} for doc in cached))
        self.assertTrue(all("body" in doc or "obs" in doc for doc in cached) and all(doc["body"].startswith("User-agent") for doc in cached if "body" in doc))   # text only for robots.txt
        self.assertEqual(offslot.run_all(self.root, collectors=(), now=NOW)["real_kv_puts"], 0)

    def test_a_second_run_does_not_double_count_and_the_response_cache_saves_requests(self):
        self.run_job()
        first = self.heat()[CIK["MU"]]["mentions"]
        calls = len(self.web.calls) + len(self.sec_calls)
        self.run_job(NOW + timedelta(minutes=10))
        self.assertEqual(self.heat()[CIK["MU"]]["mentions"], first)
        self.assertEqual(len(self.web.calls) + len(self.sec_calls), calls + 3)   # every TTL still fresh: only the 3 of 15 Google queries the bound of 12 left over
        self.assertEqual(offslot.run_all(self.root, collectors=("news_radar",), now=NOW + timedelta(minutes=20), sec_batch_size=1)["results"][0]["status"], "SKIPPED_FRESH")

    def test_request_bounds_per_source_group(self):
        res = self.run_job(candidates=[f"S{i}" for i in range(10)])
        self.assertEqual(self.payload()["sources"]["google_news"]["requests"], 12)       # 13 layer + 10 ticker queries, bound 12
        self.assertEqual(self.payload()["sources"]["google_news"]["reason"], "BOUND")
        self.assertEqual(self.payload()["sources"]["yahoo_symbol"]["requests"], 6)
        self.assertLessEqual(self.payload()["sources"]["sec_8k"]["requests"], 2)
        self.run_job(NOW, candidates=[f"S{i}" for i in range(10)])                          # same hour: the 12 cached queries are not asked again, the rest is
        self.assertEqual(self.payload()["sources"]["google_news"]["requests"], 11)
        res = self.run_job(NOW + timedelta(days=1), limit=1, candidates=["MU"])
        self.assertTrue(all(v.get("requests", 0) <= 1 for v in self.payload()["sources"].values()), self.payload()["sources"])
        self.assertEqual([self.payload()["sources"][k]["requests"] for k in ("sec_8k", "sec_form4", "sec_13d")], [1, 1, 1])   # --limit caps each group, none starves another
        self.assertEqual(res["status"], "OK")

    def test_the_serenity_archive_gives_cashtags_and_is_off_without_the_archive(self):
        self.run_job()
        self.assertEqual(self.payload()["sources"]["serenity"], {"status": "OFF", "reason": "ARCHIVE_ABSENT"})
        archive = self.root / "data" / "cache" / "serenity_archive.json"
        posts = [{"createdAtISO": "2026-11-29T12:00:00Z", "text": "Adding $AAOI and $SIVE, a bottleneck", "id": "1"},
                 {"createdAtISO": "2026-11-29T12:00:00Z", "text": "RT $TGT", "id": "2", "isRetweet": True},
                 {"createdAtISO": "2026-10-01T12:00:00Z", "text": "$NVDA long ago", "id": "3"}]
        archive.write_text(json.dumps({"posts": posts}), encoding="utf-8")
        self.run_job(NOW + timedelta(hours=1))
        self.assertEqual(self.heat()[CIK["AAOI"]]["sources"], ["media", "serenity"])
        self.assertTrue(self.heat()[CIK["AAOI"]]["gate_ok"])
        self.assertNotIn(CIK["TGT"], self.heat())
        self.assertEqual(self.heat()[CIK["NVDA"]]["mentions"], 2)    # the October post is outside the 7-day window

    def test_there_is_no_reddit_no_key_and_no_social_source(self):
        text = (ROOT / "scripts" / "v352_news_radar.py").read_text(encoding="utf-8") + (ROOT / "config" / "news-radar-v1.json").read_text(encoding="utf-8")
        for word in ("reddit", "oauth", "stocktwits", "api_key", "client_secret", "twitter.com"):
            self.assertNotIn(word, text.lower())
        self.assertNotIn("x.com/", text.lower())

    def test_a_disabled_feed_is_off_and_never_requested(self):
        cfg = radar.load_config(self.root)
        cfg["rss"]["feeds"]["yahoo_symbol"]["enabled"] = False
        self.run_job(config=cfg)
        self.assertEqual(self.payload()["sources"]["yahoo_symbol"], {"status": "OFF", "reason": "DISABLED"})
        self.assertEqual(self.web.count("feeds.finance.yahoo.com") + self.web.count("feeds.finance.yahoo.com", robots=True), 0)


class BreakerTests(RadarCase):
    def test_breaker_state_machine(self):
        cfg = radar.load_config(self.root)
        state: dict = {}
        for _ in range(2):
            radar.breaker_record(state, False, NOW, cfg, "HTTPError")
        self.assertFalse(radar.breaker_open(state, NOW))
        radar.breaker_record(state, False, NOW, cfg, "HTTPError")
        self.assertTrue(radar.breaker_open(state, NOW + timedelta(hours=5.9)))
        self.assertFalse(radar.breaker_open(state, NOW + timedelta(hours=6)))      # cooldown over: one trial run
        radar.breaker_record(state, False, NOW + timedelta(hours=6), cfg, "HTTPError")   # trial fails: open again at once
        self.assertTrue(radar.breaker_open(state, NOW + timedelta(hours=7)))
        radar.breaker_record(state, True, NOW + timedelta(hours=12), cfg)
        self.assertEqual(state, {})

    def test_a_feed_that_answers_429_trips_only_its_own_breaker_and_is_skipped_never_fatal(self):
        self.web.hosts["www.prnewswire.com"] = http_error(429)
        for hour in range(3):
            res = self.run_job(NOW + timedelta(hours=hour))
            self.assertEqual(res["status"], "OK")
            self.assertEqual(self.payload()["sources"]["prnewswire"]["status"], "FAILED")
        self.assertIn("open_until", self.payload()["breakers"]["prnewswire"])
        self.assertNotIn("globenewswire", self.payload()["breakers"])
        seen = self.web.count("www.prnewswire.com")
        self.run_job(NOW + timedelta(hours=3))
        self.assertEqual(self.payload()["sources"]["prnewswire"]["status"], "BREAKER_OPEN")
        self.assertEqual(self.web.count("www.prnewswire.com"), seen)                    # no request while open
        self.assertEqual(self.heat()[CIK["NVDA"]]["sources"], ["sec_8k", "wire"])       # the other feeds went on
        self.web.hosts["www.prnewswire.com"] = rss()
        self.run_job(NOW + timedelta(hours=10))                                            # cooldown over: trial succeeds and closes it
        self.assertEqual(self.payload()["sources"]["prnewswire"]["status"], "OK")
        self.assertNotIn("prnewswire", self.payload()["breakers"])

    def test_a_dead_source_group_stops_after_three_consecutive_failures_in_one_run(self):
        self.web.hosts["news.google.com"] = http_error(403)
        self.run_job()
        google = self.payload()["sources"]["google_news"]
        self.assertEqual((google["status"], google["requests"], google["reason"]), ("FAILED", 3, "RUN_FAIL_LIMIT"))

    def test_a_garbled_document_counts_as_a_failure_not_a_crash(self):
        self.web.hosts["www.cnbc.com"] = b"<html><body>not a feed"
        self.web.hosts["feeds.content.dowjones.io"] = b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>'
        self.assertEqual(self.run_job()["status"], "OK")
        self.assertEqual(self.payload()["sources"]["cnbc"]["status"], "FAILED")
        self.assertEqual(self.payload()["sources"]["marketwatch"]["status"], "FAILED")

    def test_sec_busy_is_not_a_feed_failure(self):
        with mock.patch.object(radar.sec_lock, "sec_fair_access", side_effect=radar.sec_lock.SecLockBusy("busy")):
            res = self.run_job()
        self.assertEqual(self.payload()["sources"]["sec_8k"]["reason"], "SEC_BUSY")
        self.assertNotIn("sec_8k", self.payload()["breakers"])
        self.assertEqual(res["status"], "OK")


class RobotsTests(RadarCase):
    def test_a_disallowed_feed_is_skipped_and_counted_without_a_data_request(self):
        self.web.robots["www.cnbc.com"] = b"User-agent: *\nDisallow: /\n"
        self.web.robots["feeds.finance.yahoo.com"] = http_error(403)      # 401/403 on robots.txt: nothing may be fetched
        self.web.robots["www.nasdaq.com"] = http_error(404)               # no robots.txt: allowed
        self.web.robots["www.prnewswire.com"] = http_error(503)           # unreadable: skipped this run, counted
        self.run_job()
        src = self.payload()["sources"]
        self.assertEqual((src["cnbc"]["reason"], src["yahoo_symbol"]["reason"], src["prnewswire"]["reason"]), ("ROBOTS_DISALLOWED", "ROBOTS_DISALLOWED", "ROBOTS_UNREADABLE"))
        self.assertEqual(src["nasdaq_symbol"]["status"], "OK")
        self.assertEqual(self.web.count("www.cnbc.com"), 0)
        self.assertEqual(self.web.count("feeds.finance.yahoo.com"), 0)
        self.assertEqual(self.web.count("www.prnewswire.com"), 0)

    def test_a_path_rule_filters_single_urls_and_robots_is_cached(self):
        self.web.robots["news.google.com"] = b"User-agent: *\nDisallow: /rss/search?q=%22MU%22\n"
        self.run_job()
        self.assertEqual(self.payload()["sources"]["google_news"].get("robots_disallowed"), 1)
        self.run_job(NOW + timedelta(hours=1))
        self.assertEqual(self.web.count("news.google.com", robots=True), 1)       # 24 h cache

    def test_a_bom_and_percent_encoding_do_not_change_the_rules(self):
        ua = "Investor Intelligence news radar/1.0"
        ok = lambda body, path: radar.robots_allows(body, ua, "https://h.example" + path)  # noqa: E731
        self.assertFalse(ok("﻿User-agent: *\nDisallow: /\n", "/x"))                                # a BOM before the first field
        with tempfile.TemporaryDirectory() as tmp:                                                      # and through the cached download
            body = radar.cached_robots(Path(tmp), "https://h.example/robots.txt", 24, datetime(2026, 11, 30, tzinfo=timezone.utc), lambda u: b"\xef\xbb\xbfUser-agent: *\nDisallow: /\n")
        self.assertFalse(ok(body, "/x"))
        self.assertFalse(ok("User-agent: *\nDisallow: /a%3cd.html\n", "/a%3Cd.html"))                 # hex case
        self.assertFalse(ok("User-agent: *\nDisallow: /foo/bar/ツ\n", "/foo/bar/%E3%83%84"))          # UTF-8 against its escape
        self.assertFalse(ok("User-agent: *\nDisallow: /foo/bar/%E3%83%84\n", "/foo/bar/ツ"))
        self.assertFalse(ok("User-agent: *\nDisallow: /%7Efoo\n", "/~foo"))                           # an unreserved escape is the character
        self.assertTrue(ok("User-agent: *\nDisallow: /a%2Fb\n", "/a/b"))                             # %2F stays distinct from "/"
        self.assertTrue(ok("User-agent: *\nDisallow: /rss/\n", "/news"))

    def test_rfc9309_longest_match_tie_goes_to_allow_and_wildcards(self):
        ua = "Investor Intelligence news radar/1.0"
        ok = lambda body, path: radar.robots_allows(body, ua, "https://h.example" + path)  # noqa: E731
        self.assertFalse(ok("User-agent: *\nAllow: /\nDisallow: /rss/\n", "/rss/x"))                  # first-match parsers say allowed
        self.assertTrue(ok("User-agent: *\nAllow: /\nDisallow: /rss/\n", "/news"))
        self.assertTrue(ok("User-agent: *\nDisallow: /rss/\nAllow: /rss/public\n", "/rss/public/a.xml"))
        self.assertFalse(ok("User-agent: *\nDisallow: /rss/\nAllow: /rss/public\n", "/rss/private"))
        self.assertTrue(ok("User-agent: *\nDisallow: /a\nAllow: /a\n", "/a/b"))                      # same length: Allow wins
        self.assertTrue(ok("User-agent: *\nAllow: /a\nDisallow: /a\n", "/a/b"))
        self.assertFalse(ok("User-agent: *\nDisallow: /*?q=\n", "/rss/search?q=MU&hl=en"))             # wildcard
        self.assertTrue(ok("User-agent: *\nDisallow: /*?q=\n", "/rss/search"))
        self.assertFalse(ok("User-agent: *\nDisallow: /*.xml$\n", "/feed/a.xml"))                       # end anchor
        self.assertTrue(ok("User-agent: *\nDisallow: /*.xml$\n", "/feed/a.xml?x=1"))
        self.assertFalse(ok("User-agent: *\nDisallow: /fish*\n", "/fish/salmon"))
        self.assertTrue(ok("User-agent: *\nDisallow: /fish*\nAllow: /fish/salmon$\n", "/fish/salmon"))  # longer Allow
        self.assertTrue(ok("User-agent: *\nDisallow:\n", "/anything"))                                  # empty Disallow
        self.assertTrue(ok("", "/anything"))
        self.assertTrue(ok("User-agent: other\nDisallow: /\n", "/anything"))                            # no group for us, no *
        self.assertFalse(ok("# c\nUser-agent: *  # all\nDisallow: / # everything\n", "/x"))
        self.assertFalse(ok("User-agent: *\nDisallow: /Rss/\n", "/Rss/x"))
        self.assertTrue(ok("User-agent: *\nDisallow: /Rss/\n", "/rss/x"))                              # paths are case sensitive
        self.assertTrue(ok("User-agent: investor\nAllow: /\n\nUser-agent: *\nDisallow: /\n", "/x"))     # the named group beats *
        self.assertFalse(ok("User-agent: a\nUser-agent: investor\nDisallow: /p\n\nUser-agent: *\nAllow: /\n", "/p/q"))   # two agents share one group

    def test_the_fetcher_refuses_other_hosts_plain_http_and_credentials(self):
        fetch = radar.http_fetcher(frozenset({"news.google.com"}), "ua")
        for url in ("https://evil.example/x", "http://news.google.com/rss", "https://u:p@news.google.com/rss", "https://news.google.com:8443/rss"):
            with self.assertRaises(ValueError):
                fetch(url)


class StoreAndWiringTests(RadarCase):
    def test_the_rolling_window_prunes_old_day_files_and_counts_each_item_once(self):
        hdir = self.root / "heat"
        hdir.mkdir()
        today = date(2026, 11, 30)
        for days, key in ((7, "wire|old|1"), (6, "wire|edge|2"), (1, "media|y|3")):
            day = today - timedelta(days=days)
            (hdir / f"{day}.json").write_text(json.dumps({"items": {key: "2026-11-24T00:00:00Z"}}), encoding="utf-8")
        held = radar.merge_heat(hdir, today, 7, [("media", "y", 3, "2026-11-30T00:00:00Z"), ("media", "n", 4, "2026-11-30T00:00:00Z")])
        self.assertEqual(sorted(held), ["media|n|4", "media|y|3", "wire|edge|2"])
        self.assertEqual(sorted(p.name for p in hdir.iterdir()), ["2026-11-24.json", "2026-11-29.json", "2026-11-30.json"])
        self.assertEqual(json.loads((hdir / "2026-11-30.json").read_text(encoding="utf-8"))["items"], {"media|n|4": "2026-11-30T00:00:00Z"})

    def test_the_deadline_stops_robots_and_feed_requests(self):
        self.run_job(deadline=0.0, clock_fn=lambda: 1.0)
        src = self.payload()["sources"]
        self.assertEqual((src["cnbc"], src["google_news"]), ({"status": "OFF", "reason": "DEADLINE"},) * 2)
        self.assertEqual(self.web.calls, [])

    def test_a_bad_ticker_map_body_does_not_replace_the_good_file(self):
        self.tickers.write_bytes(TICKERS)
        old = 0.0
        import os
        os.utime(self.tickers, (old, old))                    # stale: a refresh is attempted
        orig = self.sec
        self.sec = lambda url: b"<html>maintenance</html>" if url.endswith("company_tickers_exchange.json") else orig(url)   # type: ignore[method-assign]
        self.run_job()
        self.assertEqual(self.tickers.read_bytes(), TICKERS)
        self.assertEqual(self.payload()["sources"]["sec_8k"]["status"], "OK")

    def test_the_missing_ticker_map_is_fetched_once_through_the_sec_path(self):
        self.tickers.unlink()
        self.run_job()
        self.assertEqual(sum(u.endswith("company_tickers_exchange.json") for u in self.sec_calls), 1)
        self.assertTrue(self.tickers.is_file())

    def test_no_ticker_map_turns_the_text_sources_off_but_not_the_sec_feeds(self):
        self.tickers.unlink()
        self.tickers.write_bytes(b"not json")
        self.fresh_tickers()
        res = self.run_job()
        src = self.payload()["sources"]
        self.assertEqual((src["google_news"], src["serenity"]), ({"status": "OFF", "reason": "NO_TICKER_MAP"}, {"status": "OFF", "reason": "NO_TICKER_MAP"}))
        self.assertEqual(src["sec_8k"]["status"], "OK")
        self.assertEqual(self.heat()[CIK["NVDA"]]["sources"], ["sec_8k"])
        self.assertEqual(res["status"], "OK")

    def test_registered_before_the_resumable_jobs_and_dispatched_without_kv(self):
        order = offslot.COLLECTOR_ORDER
        self.assertIn("news_radar", offslot.COLLECTOR_SPECS)
        self.assertLess(order.index("news_radar"), order.index("universe_prices"))
        with mock.patch.object(offslot, "collect_news_radar", return_value={"collector": "news_radar", "status": "OK"}) as job:
            res = offslot.run_all(self.root, collectors=("news_radar",), now=NOW)
        self.assertEqual((res["results"], res["real_kv_puts"]), ([{"collector": "news_radar", "status": "OK"}], 0))
        job.assert_called_once()

    def test_a_crashing_radar_is_isolated_and_the_next_job_still_runs(self):
        later = {"collector": "universe_prices", "status": "OK"}
        with mock.patch.object(radar, "collect", side_effect=RuntimeError("boom")), mock.patch.object(offslot, "collect_universe_prices", return_value=later):
            res = offslot.run_all(self.root, collectors=("news_radar", "universe_prices"), now=NOW)
        self.assertEqual(res["results"], [{"collector": "news_radar", "status": "FAILED_SOURCE", "error": "RuntimeError"}, later])
        self.assertEqual(res["failed"], 0)


if __name__ == "__main__":
    unittest.main()
