"""v3.5.2 T2: news_radar collector job (recorded/synthetic fixtures, no network, no KV)."""
from __future__ import annotations
import json, os, shutil, sys, tempfile, unittest, urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import v345_collect as offslot, v352_news_radar as radar  # noqa: E402

NOW = datetime(2026, 11, 30, 4, 0, tzinfo=timezone.utc)
CIK = {"A": 1090872, "ON": 1097864, "IT": 749251, "MU": 723125, "TGT": 27419, "NVDA": 1045810, "AAOI": 1158114}
TICKERS = json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": [
    [1090872, "Agilent Technologies, Inc.", "A", "NYSE"], [1097864, "ON Semiconductor Corp", "ON", "Nasdaq"], [749251, "Gartner Inc", "IT", "NYSE"],
    [723125, "MICRON TECHNOLOGY INC", "MU", "Nasdaq"], [27419, "TARGET Corp", "TGT", "NYSE"], [1045810, "NVIDIA CORP", "NVDA", "Nasdaq"],
    [1158114, "Applied Optoelectronics, Inc.", "AAOI", "Nasdaq"], [900001, "Zeta Systems Inc", "ZETA", "Nasdaq"], [900002, "Zeta Systems Corp", "ZETB", "Nasdaq"]]}).encode()
def rss(*items): return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{"".join(f"<item><title>{t}</title><link>https://n.example/{k}</link><guid>{k}</guid><pubDate>{d}</pubDate></item>" for t, k, d in items)}</channel></rss>'.encode()
def atom(*entries): return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>x</title>{"".join(f"<entry><title>{t}</title><id>urn:tag:sec.gov,2008:accession-number={a}</id><updated>2026-11-30T09:30:00+08:00</updated></entry>" for t, a in entries)}</feed>'.encode()

TODAY_H = "Mon, 30 Nov 2026 02:00:00 GMT"
GOOGLE = rss(("Micron Technology (NASDAQ: MU) lifts HBM output - Reuters", "g1", TODAY_H), ("Target date funds see inflows - Bloomberg", "g2", TODAY_H),
             ("Applied Optoelectronics wins a big order - Barrons", "g3", TODAY_H), ("Sivers laser demand $SIVE - X", "g4", TODAY_H), ("Old story about Micron Technology - Y", "g5", "Fri, 20 Nov 2026 02:00:00 GMT"))
WIRE = rss(("NVIDIA CORP announces a supply agreement (NASDAQ: NVDA)", "w1", TODAY_H), ("Micron Technology announces a notes offering", "w2", TODAY_H))
SEC8K, SEC13D = atom(("8-K - NVIDIA CORP (0001045810) (Filer)", "0001045810-26-000001")), atom()
SEC4 = atom(("4 - MICRON TECHNOLOGY INC (0000723125) (Issuer)", "0000723125-26-000002"), ("4 - Doe John (0001234567) (Reporting)", "0000723125-26-000002"))
http_error = lambda code: urllib.error.HTTPError("https://x.example/", code, "err", {}, None)

class Web:
    def __init__(self) -> None:
        self.calls, self.robots = [], {}
        self.hosts = {"news.google.com": GOOGLE, "www.globenewswire.com": WIRE, "www.prnewswire.com": rss(), "feed.businesswire.com": rss(), "www.cnbc.com": rss(), "feeds.content.dowjones.io": rss(), "www.nasdaq.com": rss(), "feeds.finance.yahoo.com": rss()}
    def __call__(self, url: str) -> bytes:
        self.calls.append(url); host = url.split("/")[2]
        what = self.robots.get(host, b"User-agent: *\nAllow: /\n") if url.endswith("/robots.txt") else self.hosts[host]
        if isinstance(what, Exception): raise what
        return what
    def count(self, host: str, *, robots: bool = False) -> int: return sum(1 for u in self.calls if u.split("/")[2] == host and u.endswith("/robots.txt") == robots)

class RadarCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root, self.tickers = Path(tmp.name) / "V213Runtime", Path(tmp.name) / "Cache/company_tickers_exchange.json"
        (self.root / "config").mkdir(parents=True); shutil.copy(ROOT / "config/news-radar-v1.json", self.root / "config")
        self.tickers.parent.mkdir(parents=True); self.tickers.write_bytes(TICKERS); self.fresh_tickers()
        self.web, self.sec_calls, self.sec_feeds = Web(), [], {"type=8-K": SEC8K, "type=4&": SEC4, "type=SC%2013D": SEC13D, "type=SCHEDULE%2013D": SEC13D}
    def sec(self, url: str) -> bytes:
        self.sec_calls.append(url)
        return TICKERS if url.endswith("company_tickers_exchange.json") else next(b for m, b in self.sec_feeds.items() if m in url)
    def fresh_tickers(self) -> None: stamp = (NOW - timedelta(hours=1)).timestamp(); os.utime(self.tickers, (stamp, stamp))
    def run_job(self, now: datetime = NOW, **kw):
        kw.setdefault("candidates", ["MU", "NVDA"])
        return radar.collect(self.root, now, force=True, fetch=self.web, sec_fetch=self.sec, sleep_fn=lambda s: None, tickers_file=self.tickers, **kw)
    def payload(self) -> dict: return offslot.load_fresh_cache(self.root, "news_radar", NOW + timedelta(days=30), ignore_age=True)["payload"]
    def heat(self) -> dict[int, dict]: return {r["cik"]: r for r in self.payload()["heat"]}

class MappingTests(unittest.TestCase):
    def test_ticker_company_exchange_and_ambiguous_matching(self):
        cfg = json.loads((ROOT / "config/news-radar-v1.json").read_text(encoding="utf-8")); univ = offslot.parse_sec_universe(TICKERS)
        m = radar.Matcher(univ, cfg)
        for txt in ("A new report says IT spending is up, so turn ON the lights", "ALL ON IT", "Strength on Semiconductor stocks", "Target date funds", "A Micron rumour", "micron technology rallies"):
            self.assertEqual(m.find(txt), set(), txt)
        for txt, exp in (("$A beats estimates", {CIK["A"]}), ("$ON and $IT rally", {CIK["ON"], CIK["IT"]}), ("Gartner (NYSE: IT) cuts outlook", {CIK["IT"]}), ("ON Semiconductor wins a design", {CIK["ON"]}), ("Target (NYSE: TGT) misses", {CIK["TGT"]}),
                         ("Micron Technology rallies", {CIK["MU"]}), ("Agilent Technologies and Applied Optoelectronics", {CIK["A"], CIK["AAOI"]}), ("Micron (Nasdaq: MU) rises", {CIK["MU"]}), ("Gartner (NYSE: IT) says demand is up", {CIK["IT"]})):
            self.assertEqual(m.find(txt), exp, txt)
        self.assertEqual((m.find("Gartner says demand is up"), m.drops["SINGLE_WORD_UNCONFIRMED"]), (set(), 1))
        m.trusted = {CIK["IT"]}; self.assertEqual(m.find("Gartner says demand is up"), {CIK["IT"]})
        m2 = radar.Matcher(univ, cfg)
        self.assertEqual((m2.find("$ZZZZ moons, Zeta Systems jumps, $ZETA is one"), dict(m2.drops)), ({900001}, {"UNMAPPED": 1, "AMBIGUOUS": 1}))

class JobAndArchiveTests(RadarCase):
    def test_heat_no_text_persistence_caching_and_archive(self):
        before = {p for p in self.root.rglob("*")}
        self.assertEqual(self.run_job()["status"], "OK"); heat = self.heat(); pay = self.payload()
        self.assertEqual((heat[CIK["NVDA"]]["sources"], heat[CIK["NVDA"]]["eight_k"], heat[CIK["NVDA"]]["gate_ok"], heat[CIK["NVDA"]]["first_seen"]), (["sec_8k", "wire"], True, True, "2026-11-30T01:30:00Z"))
        self.assertEqual((heat[CIK["MU"]]["sources"], heat[CIK["MU"]]["mentions"], heat[CIK["MU"]]["gate_ok"], heat[CIK["MU"]]["eight_k"]), (["media", "sec_form4", "wire"], 3, True, False))
        self.assertEqual((heat[CIK["AAOI"]]["sources"], heat[CIK["AAOI"]]["gate_ok"]), (["media"], False)); self.assertNotIn(CIK["TGT"], heat); self.assertNotIn(1234567, heat)
        self.assertEqual((pay["dropped_per_document"], pay["heat"][0]["gate_ok"], pay["sources"]["serenity"]), ({"NO_COMPANY": 24, "OLD_ITEM": 12, "SEC_ROLE": 2, "UNMAPPED": 12}, True, {"status": "OFF", "reason": "ARCHIVE_ABSENT"}))
        new = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p not in before and p.is_file()}
        self.assertTrue(all(n.startswith("data/cache/news_radar/") or n in ("data/cache/news_radar/latest.json", "data/v342-publication/sec-fair-access.lock") for n in new), new)
        blob = " ".join(p.read_text(encoding="utf-8") for p in (self.root / "data/cache/news_radar").rglob("*.json"))
        for word in ("Micron Technology (NASDAQ", "Reuters", "supply agreement", "n.example", "<item>", "<title>", "<entry>", "HBM"): self.assertNotIn(word, blob)
        cached = [json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "data/cache/news_radar/http").glob("*.json")]
        self.assertTrue(cached and all(set(d) <= {"at", "obs", "body"} and ("body" in d or "obs" in d) and (d["body"].startswith("User-agent") if "body" in d else True) for d in cached))
        self.assertEqual(offslot.run_all(self.root, collectors=(), now=NOW)["real_kv_puts"], 0)
        first_m, calls = self.heat()[CIK["MU"]]["mentions"], len(self.web.calls) + len(self.sec_calls)
        self.run_job(NOW + timedelta(minutes=10))
        self.assertEqual((self.heat()[CIK["MU"]]["mentions"], len(self.web.calls) + len(self.sec_calls)), (first_m, calls + 3))
        self.assertEqual(offslot.run_all(self.root, collectors=("news_radar",), now=NOW + timedelta(minutes=20), sec_batch_size=1)["results"][0]["status"], "SKIPPED_FRESH")
        (self.root / "data/cache/serenity_archive.json").write_text(json.dumps({"posts": [{"createdAtISO": "2026-11-29T12:00:00Z", "text": "Adding $AAOI and $SIVE, a bottleneck", "id": "1"}, {"createdAtISO": "2026-11-29T12:00:00Z", "text": "RT $TGT", "id": "2", "isRetweet": True}, {"createdAtISO": "2026-10-01T12:00:00Z", "text": "$NVDA long ago", "id": "3"}]}), encoding="utf-8")
        self.run_job(NOW + timedelta(hours=1)); h2 = self.heat()
        self.assertEqual((h2[CIK["AAOI"]]["sources"], h2[CIK["AAOI"]]["gate_ok"], h2[CIK["NVDA"]]["mentions"]), (["media", "serenity"], True, 2)); self.assertNotIn(CIK["TGT"], h2)
    def test_bounds_and_clean_social_check(self):
        self.run_job(candidates=[f"S{i}" for i in range(10)]); s = self.payload()["sources"]
        self.assertEqual((s["google_news"]["requests"], s["google_news"]["reason"], s["yahoo_symbol"]["requests"]), (12, "BOUND", 6)); self.assertLessEqual(s["sec_8k"]["requests"], 2)
        self.run_job(NOW, candidates=[f"S{i}" for i in range(10)]); self.assertEqual(self.payload()["sources"]["google_news"]["requests"], 11)
        res = self.run_job(NOW + timedelta(days=1), limit=1, candidates=["MU"]); s2 = self.payload()["sources"]
        self.assertEqual((res["status"], [s2[k]["requests"] for k in ("sec_8k", "sec_form4", "sec_13d")]), ("OK", [1, 1, 1])); self.assertTrue(all(v.get("requests", 0) <= 1 for v in s2.values()), s2)
        txt = ((ROOT / "scripts/v352_news_radar.py").read_text(encoding="utf-8") + (ROOT / "config/news-radar-v1.json").read_text(encoding="utf-8")).lower()
        for word in ("reddit", "oauth", "stocktwits", "api_key", "client_secret", "twitter.com", "x.com/"): self.assertNotIn(word, txt)
    def test_disabled_feed(self):
        cfg = radar.load_config(self.root); cfg["rss"]["feeds"]["yahoo_symbol"]["enabled"] = False; self.run_job(config=cfg)
        self.assertEqual((self.payload()["sources"]["yahoo_symbol"], self.web.count("feeds.finance.yahoo.com") + self.web.count("feeds.finance.yahoo.com", robots=True)), ({"status": "OFF", "reason": "DISABLED"}, 0))

class BreakerRobotsAndStoreTests(RadarCase):
    def test_breakers(self):
        cfg, state = radar.load_config(self.root), {}
        for _ in range(2): radar.breaker_record(state, False, NOW, cfg, "HTTPError")
        self.assertFalse(radar.breaker_open(state, NOW)); radar.breaker_record(state, False, NOW, cfg, "HTTPError")
        self.assertTrue(radar.breaker_open(state, NOW + timedelta(hours=5.9))); self.assertFalse(radar.breaker_open(state, NOW + timedelta(hours=6)))
        radar.breaker_record(state, False, NOW + timedelta(hours=6), cfg, "HTTPError"); self.assertTrue(radar.breaker_open(state, NOW + timedelta(hours=7)))
        radar.breaker_record(state, True, NOW + timedelta(hours=12), cfg); self.assertEqual(state, {})
        self.web.hosts["www.prnewswire.com"] = http_error(429)
        for hour in range(3): self.assertEqual((self.run_job(NOW + timedelta(hours=hour))["status"], self.payload()["sources"]["prnewswire"]["status"]), ("OK", "FAILED"))
        self.assertIn("open_until", self.payload()["breakers"]["prnewswire"]); self.assertNotIn("globenewswire", self.payload()["breakers"])
        seen = self.web.count("www.prnewswire.com"); self.run_job(NOW + timedelta(hours=3))
        self.assertEqual((self.payload()["sources"]["prnewswire"]["status"], self.web.count("www.prnewswire.com"), self.heat()[CIK["NVDA"]]["sources"]), ("BREAKER_OPEN", seen, ["sec_8k", "wire"]))
        self.web.hosts["www.prnewswire.com"] = rss(); self.run_job(NOW + timedelta(hours=10))
        self.assertEqual(self.payload()["sources"]["prnewswire"]["status"], "OK"); self.assertNotIn("prnewswire", self.payload()["breakers"])
    def test_dead_group_garbled_and_sec_busy(self):
        self.web.hosts["news.google.com"] = http_error(403); self.web.hosts["www.cnbc.com"] = b"<html><body>not a feed"; self.web.hosts["feeds.content.dowjones.io"] = b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>'
        self.assertEqual(self.run_job()["status"], "OK"); src = self.payload()["sources"]
        self.assertEqual(((src["google_news"]["status"], src["google_news"]["requests"], src["google_news"]["reason"]), src["cnbc"]["status"], src["marketwatch"]["status"]), (("FAILED", 3, "RUN_FAIL_LIMIT"), "FAILED", "FAILED"))
        self.setUp()
        with mock.patch.object(radar.sec_lock, "sec_fair_access", side_effect=radar.sec_lock.SecLockBusy("busy")): res = self.run_job()
        self.assertEqual((self.payload()["sources"]["sec_8k"]["reason"], res["status"]), ("SEC_BUSY", "OK")); self.assertNotIn("sec_8k", self.payload()["breakers"])
    def test_robots_rfc9309_and_fetcher_security(self):
        self.web.robots.update({"www.cnbc.com": b"User-agent: *\nDisallow: /\n", "feeds.finance.yahoo.com": http_error(403), "www.nasdaq.com": http_error(404), "www.prnewswire.com": http_error(503), "news.google.com": b"User-agent: *\nDisallow: /rss/search?q=%22MU%22\n"})
        self.run_job(); src = self.payload()["sources"]
        self.assertEqual((src["cnbc"]["reason"], src["yahoo_symbol"]["reason"], src["prnewswire"]["reason"], src["nasdaq_symbol"]["status"], src["google_news"].get("robots_disallowed")), ("ROBOTS_DISALLOWED", "ROBOTS_DISALLOWED", "ROBOTS_UNREADABLE", "OK", 1))
        self.assertEqual((self.web.count("www.cnbc.com"), self.web.count("feeds.finance.yahoo.com"), self.web.count("www.prnewswire.com")), (0, 0, 0))
        self.run_job(NOW + timedelta(hours=1)); self.assertEqual(self.web.count("news.google.com", robots=True), 1)
        ua = "Investor Intelligence news radar/1.0"; ok = lambda body, path: radar.robots_allows(body, ua, "https://h.example" + path)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(ok(radar.cached_robots(Path(tmp), "https://h.example/robots.txt", 24, datetime(2026, 11, 30, tzinfo=timezone.utc), lambda u: b"\xef\xbb\xbfUser-agent: *\nDisallow: /\n"), "/x"))
        for body, path, exp in (("\ufeffUser-agent: *\nDisallow: /\n", "/x", False), ("User-agent: *\nDisallow: /a%3cd.html\n", "/a%3Cd.html", False), ("User-agent: *\nDisallow: /foo/bar/ツ\n", "/foo/bar/%E3%83%84", False),
                                ("User-agent: *\nDisallow: /foo/bar/%E3%83%84\n", "/foo/bar/ツ", False), ("User-agent: *\nDisallow: /%7Efoo\n", "/~foo", False), ("User-agent: *\nDisallow: /a%2Fb\n", "/a/b", True),
                                ("User-agent: *\nDisallow: /rss/\n", "/news", True), ("User-agent: *\nAllow: /\nDisallow: /rss/\n", "/rss/x", False), ("User-agent: *\nAllow: /\nDisallow: /rss/\n", "/news", True),
                                ("User-agent: *\nDisallow: /rss/\nAllow: /rss/public\n", "/rss/public/a.xml", True), ("User-agent: *\nDisallow: /rss/\nAllow: /rss/public\n", "/rss/private", False),
                                ("User-agent: *\nDisallow: /a\nAllow: /a\n", "/a/b", True), ("User-agent: *\nAllow: /a\nDisallow: /a\n", "/a/b", True), ("User-agent: *\nDisallow: /*?q=\n", "/rss/search?q=MU&hl=en", False),
                                ("User-agent: *\nDisallow: /*?q=\n", "/rss/search", True), ("User-agent: *\nDisallow: /*.xml$\n", "/feed/a.xml", False), ("User-agent: *\nDisallow: /*.xml$\n", "/feed/a.xml?x=1", True),
                                ("User-agent: *\nDisallow: /fish*\n", "/fish/salmon", False), ("User-agent: *\nDisallow: /fish*\nAllow: /fish/salmon$\n", "/fish/salmon", True), ("User-agent: *\nDisallow:\n", "/anything", True),
                                ("", "/anything", True), ("User-agent: other\nDisallow: /\n", "/anything", True), ("# c\nUser-agent: *  # all\nDisallow: / # everything\n", "/x", False),
                                ("User-agent: *\nDisallow: /Rss/\n", "/Rss/x", False), ("User-agent: *\nDisallow: /Rss/\n", "/rss/x", True), ("User-agent: investor\nAllow: /\n\nUser-agent: *\nDisallow: /\n", "/x", True),
                                ("User-agent: a\nUser-agent: investor\nDisallow: /p\n\nUser-agent: *\nAllow: /\n", "/p/q", False)):
            self.assertEqual(ok(body, path), exp, (body, path))
        fetch = radar.http_fetcher(frozenset({"news.google.com"}), "ua")
        for url in ("https://evil.example/x", "http://news.google.com/rss", "https://u:p@news.google.com/rss", "https://news.google.com:8443/rss"):
            with self.assertRaises(ValueError): fetch(url)
    def test_rolling_window_deadline_tickers_map_and_dispatch(self):
        hdir, today = self.root / "heat", date(2026, 11, 30); hdir.mkdir()
        for days, key in ((7, "wire|old|1"), (6, "wire|edge|2"), (1, "media|y|3")): (hdir / f"{today - timedelta(days=days)}.json").write_text(json.dumps({"items": {key: "2026-11-24T00:00:00Z"}}), encoding="utf-8")
        held = radar.merge_heat(hdir, today, 7, [("media", "y", 3, "2026-11-30T00:00:00Z"), ("media", "n", 4, "2026-11-30T00:00:00Z")])
        self.assertEqual((sorted(held), sorted(p.name for p in hdir.iterdir()), json.loads((hdir / "2026-11-30.json").read_text(encoding="utf-8"))["items"]),
                         (["media|n|4", "media|y|3", "wire|edge|2"], ["2026-11-24.json", "2026-11-29.json", "2026-11-30.json"], {"media|n|4": "2026-11-30T00:00:00Z"}))
        self.run_job(deadline=0.0, clock_fn=lambda: 1.0); src = self.payload()["sources"]
        self.assertEqual((src["cnbc"], src["google_news"], self.web.calls), ({"status": "OFF", "reason": "DEADLINE"}, {"status": "OFF", "reason": "DEADLINE"}, []))
        self.setUp(); self.tickers.write_bytes(TICKERS); os.utime(self.tickers, (0.0, 0.0)); orig = self.sec
        self.sec = lambda u: b"<html>maintenance</html>" if u.endswith("company_tickers_exchange.json") else orig(u)
        self.run_job(); self.assertEqual((self.tickers.read_bytes(), self.payload()["sources"]["sec_8k"]["status"]), (TICKERS, "OK"))
        self.__dict__.pop("sec", None); self.setUp(); self.tickers.unlink(); self.run_job()
        self.assertEqual((sum(u.endswith("company_tickers_exchange.json") for u in self.sec_calls), self.tickers.is_file()), (1, True))
        self.setUp(); self.tickers.write_bytes(b"not json"); self.fresh_tickers(); res = self.run_job(); s2 = self.payload()["sources"]
        self.assertEqual((s2["google_news"], s2["serenity"], s2["sec_8k"]["status"], self.heat()[CIK["NVDA"]]["sources"], res["status"]),
                         ({"status": "OFF", "reason": "NO_TICKER_MAP"}, {"status": "OFF", "reason": "NO_TICKER_MAP"}, "OK", ["sec_8k"], "OK"))
        self.setUp(); self.assertIn("news_radar", offslot.COLLECTOR_SPECS); self.assertLess(offslot.COLLECTOR_ORDER.index("news_radar"), offslot.COLLECTOR_ORDER.index("universe_prices"))
        with mock.patch.object(offslot, "collect_news_radar", return_value={"collector": "news_radar", "status": "OK"}) as job:
            r_ok = offslot.run_all(self.root, collectors=("news_radar",), now=NOW)
        self.assertEqual((r_ok["results"], r_ok["real_kv_puts"]), ([{"collector": "news_radar", "status": "OK"}], 0)); job.assert_called_once()
        later = {"collector": "universe_prices", "status": "OK"}
        with mock.patch.object(radar, "collect", side_effect=RuntimeError("boom")), mock.patch.object(offslot, "collect_universe_prices", return_value=later):
            r_iso = offslot.run_all(self.root, collectors=("news_radar", "universe_prices"), now=NOW)
        self.assertEqual((r_iso["results"], r_iso["failed"]), ([{"collector": "news_radar", "status": "FAILED_SOURCE", "error": "RuntimeError"}, later], 0))

if __name__ == "__main__": unittest.main()
