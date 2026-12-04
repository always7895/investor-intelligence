"""v4.0 Tier-3 intel: source policy, fetch gate (robots, pacing, breaker), normalizers, anti-pump synthesis, wide-band estimates, Tier-1 veto firewall."""
from __future__ import annotations

import json, re, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import workbench_intel as wi  # noqa: E402

CFG = wi.load_sources()
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
ago = lambda d: NOW - timedelta(days=d)
item = lambda title, fam="reddit", tier=3, author="a1", days=1, url="https://www.reddit.com/r/x/1", text="": {
    "title": title, "text": text, "url": url, "ts": ago(days), "author": author, "family": fam, "tier": tier, "source_id": fam}


def test_policy_is_free_loopback_free_and_tiered():
    tiers = {s["tier"] for s in CFG["sources"].values()}
    assert tiers == set(wi.TIERS) and CFG["paid_apis"] is False and CFG["cloud_inference"] == "DISABLED" and wi.NEVER_OVERRIDE_TIER1_VETO
    fam = {sid: s["family"] for sid, s in CFG["sources"].items()}
    assert {"sec_submissions", "tw_mops", "jp_edinet", "kr_opendart", "hk_hkexnews"} <= {k for k, s in CFG["sources"].items() if s["tier"] == "official"}
    assert {"reddit_json", "hn_algolia", "substack_rss", "google_news_rss", "serenity_archive"} <= {k for k, s in CFG["sources"].items() if s["tier"] == "public_social_web"}
    assert fam["reddit_json"] == fam["reddit_rss"] and all(s["url"].startswith("https://") or s["kind"] == "local_archive" or s["url"].startswith("{") for s in CFG["sources"].values())
    assert "%LOCALAPPDATA%" in CFG["output_root"] and "v213-snapshots" not in json.dumps(CFG)
    assert wi.build_url(CFG, "hn_algolia", q="Micron HBM") == "https://hn.algolia.com/api/v1/search_by_date?query=Micron%20HBM&tags=story"


def _gate(responses):
    t, sleeps, calls = [0.0], [], []
    def get(url):
        calls.append(url); r = responses(url)
        if isinstance(r, Exception): raise r
        return r
    col = wi.Collector(CFG, get, clock=lambda: t[0], sleep=lambda d: (sleeps.append(d), t.__setitem__(0, t[0] + d)))
    return col, sleeps, calls


def test_collector_robots_pacing_breaker_and_hosts():
    col, sleeps, calls = _gate(lambda u: b"User-agent: *\nDisallow: /private" if u.endswith("robots.txt") else b"{}")
    assert col.fetch("hn_algolia", "https://hn.algolia.com/api/v1/search?q=a") == ("OK", b"{}")
    assert col.fetch("hn_algolia", "https://hn.algolia.com/private/x")[0] == "ROBOTS_DISALLOW"
    assert col.fetch("hn_algolia", "https://hn.algolia.com/api/v1/search?q=b")[0] == "OK"
    assert calls.count("https://hn.algolia.com/robots.txt") == 1 and sum(sleeps) >= 2 * CFG["min_interval_s"] - 1e-9
    with pytest.raises(ValueError, match="WORKBENCH_HOST_REFUSED"): col.fetch("hn_algolia", "https://evil.example.com/api")
    with pytest.raises(ValueError): col.fetch("reddit_json", "http://www.reddit.com/r/x.json")
    assert col.fetch("substack_rss", "https://acme.substack.com/feed")[0] == "OK" and col.fetch("serenity_archive", "https://x.invalid/")[0] == "DISABLED"
    with pytest.raises(ValueError): col.fetch("substack_rss", "https://acme.substack.com.evil.example/feed")
    bad, _, _ = _gate(lambda u: b"" if u.endswith("robots.txt") else OSError("HTTP 500"))
    states = [bad.fetch("reddit_rss", "https://www.reddit.com/r/semiconductors/new/.rss")[0] for _ in range(4)]
    assert states == ["FAILED:OSError"] * 3 + ["BREAKER_OPEN"]
    down, _, _ = _gate(lambda u: OSError("unreachable"))
    assert down.fetch("hn_algolia", "https://hn.algolia.com/api/v1/x")[0] == "ROBOTS_DISALLOW"


REDDIT = {"data": {"children": [{"data": {"title": "Micron HBM", "selftext": "body", "permalink": "/r/semiconductors/comments/1/x/", "created_utc": 1796300000, "author": "u1"}}]}}
HN = {"hits": [{"title": "HBM supply", "url": "https://example.com/a", "created_at": "2026-12-01T00:00:00Z", "author": "pg", "objectID": "9"},
               {"title": "Ask HN", "url": None, "created_at": "2026-12-01T00:00:00Z", "author": "x", "objectID": "10"}]}
RSS = "<rss><channel><item><title>T</title><link>https://acme.substack.com/p/1</link><pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate><description>&lt;b&gt;x&lt;/b&gt;</description></item></channel></rss>"
ATOM = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>A</title><link href="https://www.reddit.com/r/x/2"/><updated>2026-12-02T00:00:00Z</updated><author><name>bob</name></author></entry></feed>'


@pytest.mark.parametrize("sid,raw,want", [
    ("reddit_json", json.dumps(REDDIT), [("Micron HBM", "https://www.reddit.com/r/semiconductors/comments/1/x/", "u1", 3, "reddit")]),
    ("hn_algolia", json.dumps(HN), [("HBM supply", "https://example.com/a", "pg", 3, "hackernews"), ("Ask HN", "https://news.ycombinator.com/item?id=10", "x", 3, "hackernews")]),
    ("substack_rss", RSS, [("T", "https://acme.substack.com/p/1", None, 3, "substack")]),
    ("reddit_rss", ATOM, [("A", "https://www.reddit.com/r/x/2", "bob", 3, "reddit")]),
    ("prnewswire", RSS, [("T", "https://acme.substack.com/p/1", None, 2, "wire_prnewswire")]),
])
def test_normalizers(sid, raw, want):
    got = wi.normalize(sid, raw.encode(), CFG)
    assert [(r["title"], r["url"], r["author"], r["tier"], r["family"]) for r in got] == want and all(r["ts"] is not None for r in got)


def test_normalizer_refuses_dtd_and_unknown_kind():
    with pytest.raises(ValueError, match="DTD"): wi.normalize("substack_rss", '<!DOCTYPE x [<!ENTITY a "b">]><rss/>', CFG)
    with pytest.raises(ValueError, match="KIND"): wi.normalize("sec_submissions", "{}", CFG)


ITEMS = [item("Micron raised HBM output 30% for Q1 2027 per supplier checks", days=2),
         item("Micron HBM lines to expand 40% in 2027", days=3),                                     # same author, same family: repeat
         item("Micron HBM supply to increase 50% in 2027", fam="hackernews", author="pg", days=10, url="https://news.ycombinator.com/item?id=1"),
         item("$MU $NVDA $AMD $TSLA $SMCI to grow 100% in 2027", author="p1"),
         item("Micron to the moon, up 300% by 2027", author="p2"),
         item("Micron HBM to grow 20% in 2027", author="p3", days=120),
         item("Micron is great, up 20%", author="p4"),
         item("Micron raised HBM output 30% for Q1 2027 per supplier checks", author="p5", days=4),
         item("Micron cut capex 10% next year", fam="wire_prnewswire", tier=2, author=None, days=20, url="https://www.prnewswire.com/x")]


def test_synthesize_filters_decay_and_events():
    out = wi.synthesize_intel(ITEMS, ["Micron", "MU"], NOW, CFG)
    assert out["dropped"] == {"SINGLE_AUTHOR_REPEAT": 1, "CASHTAG_FLOOD": 1, "PUMP_LANGUAGE": 1, "STALE_OR_UNDATED": 1, "NO_STRUCTURED_EVENT": 1, "DUPLICATE_TITLE": 1}
    ev = {e["family"]: e for e in out["events"]}
    assert (ev["reddit"]["magnitude"], ev["reddit"]["timeframe"], ev["reddit"]["weight"], ev["hackernews"]["weight"]) == (30.0, "Q1 2027", 0.25, 0.125)
    assert (ev["wire_prnewswire"]["direction"], ev["wire_prnewswire"]["weight"], out["families"], out["by_tier"]) == (-1, 0.3, ["hackernews", "reddit", "wire_prnewswire"], {"2": 1, "3": 2})
    assert all(e["url"] and e["quote"] and e["entity"] for e in out["events"])
    assert wi.extract_events({**ITEMS[0], "url": ""}, ["Micron"]) == []


def test_estimates_need_two_families_and_wide_band():
    social = [e for e in wi.synthesize_intel(ITEMS, ["Micron"], NOW, CFG)["events"] if e["tier"] == 3]
    est = wi.estimate_missing("hbm_growth", None, social, CFG, keyword="HBM")
    assert (est["basis"], est["value"], est["band_pct"], est["confirmed"], est["corroboration_families"]) == ("TIER3_ESTIMATE", 40.0, 80.0, False, ["hackernews", "reddit"])
    assert (est["low"], est["high"]) == (8.0, 72.0) and all(q["url"].startswith("https://") and q["quote"] for q in est["quotes"])
    assert wi.estimate_missing("hbm_growth", None, [e for e in social if e["family"] == "reddit"], CFG)["basis"] == "MISSING"
    assert wi.estimate_missing("hbm_growth", 25.0, social, CFG) == {"metric": "hbm_growth", "basis": "TIER1", "value": 25.0, "confirmed": True}
    t2 = [{**social[0], "tier": 2, "family": "wire_globenewswire"}, social[1]]
    assert (wi.estimate_missing("g", None, t2, CFG)["basis"], wi.estimate_missing("g", None, t2, CFG)["band_pct"]) == ("TIER3_ESTIMATE", 80.0)   # one Tier-2 family is not enough
    t22 = [{**social[0], "tier": 2, "family": "wire_globenewswire"}, {**social[1], "tier": 2, "family": "wire_prnewswire"}]
    assert (wi.estimate_missing("g", None, t22, CFG)["basis"], wi.estimate_missing("g", None, t22, CFG)["band_pct"]) == ("TIER2_ESTIMATE", 40.0)
    assert wi.estimate_missing("g", None, social, CFG, entity="Nvidia")["basis"] == "MISSING" and wi.estimate_missing("g", None, social, CFG, entity="micron")["basis"] == "TIER3_ESTIMATE"
    assert wi.estimate_missing("g", None, social, CFG, keyword="HBM(")["basis"] == "MISSING"   # a literal keyword, never a regex


def test_tier1_veto_never_overridden_and_collect():
    gate = wi.final_gate(["DILUTION_BLOCK"], [{"tier": 3, "clears_veto": True, "direction": 1}, {"tier": 2, "clears_veto": True}, {"tier": 3, "direction": -1}])
    assert (gate["vetoed"], gate["ignored_override_attempts"], gate["cautions"], gate["rule"]) == (True, 2, 1, "NEVER_OVERRIDE_TIER1_VETO")
    assert wi.final_gate([], [{"tier": 3, "direction": 1}])["vetoed"] is False
    assert wi.final_gate(["X"], [{"tier": None, "clears_veto": True, "direction": -1}])["ignored_override_attempts"] == 1
    body = json.dumps({"hits": [{"title": "Micron HBM supply to increase 50% in 2027", "url": "https://example.com/z", "created_at": "2026-12-01T00:00:00Z", "author": "pg"}]}).encode()
    col, _, _ = _gate(lambda u: b"" if u.endswith("robots.txt") else (b"not json" if "bad" in u else body))
    out = wi.collect(CFG, col, [("hn_algolia", {"q": "Micron"}), ("hn_algolia", {"q": "bad"})], ["Micron"], NOW)
    assert len(out["events"]) == 1 and sorted(out["fetch_status"].values()) == ["OK", "PARSE_FAILED:JSONDecodeError"]


class _HTTP(Exception):
    def __init__(self, code): super().__init__(f"HTTP {code}"); self.code = code


def test_robots_transient_errors_not_cached_and_404_allows():
    seq = iter([_HTTP(429), _HTTP(503), b"User-agent: *\nDisallow: /private"])
    col, _, calls = _gate(lambda u: next(seq) if u.endswith("robots.txt") else b"{}")
    url = "https://hn.algolia.com/api/v1/search?q=a"
    assert [col.fetch("hn_algolia", url)[0] for _ in range(4)] == ["ROBOTS_DISALLOW", "ROBOTS_DISALLOW", "OK", "OK"]
    assert calls.count("https://hn.algolia.com/robots.txt") == 3 and col.robots["hn.algolia.com"].startswith("User-agent")
    for code in (404, 410):
        gone, _, gcalls = _gate(lambda u, c=code: _HTTP(c) if u.endswith("robots.txt") else b"{}")
        assert [gone.fetch("hn_algolia", url)[0] for _ in range(2)] == ["OK", "OK"] and gcalls.count("https://hn.algolia.com/robots.txt") == 1
    forbidden, _, _ = _gate(lambda u: _HTTP(403) if u.endswith("robots.txt") else b"{}")
    assert forbidden.fetch("hn_algolia", url)[0] == "ROBOTS_DISALLOW" and "hn.algolia.com" not in forbidden.robots


def test_build_url_full_url_param_and_https_check():
    assert wi.build_url(CFG, "issuer_ir_rss", ir_rss_url="https://ir.acme.com/rss?x=1&y=a+b#top") == "https://ir.acme.com/rss?x=1&y=a+b#top"
    for bad in ("http://ir.acme.com/rss", "https://user@ir.acme.com/rss", "javascript:alert(1)"):
        with pytest.raises(ValueError): wi.build_url(CFG, "issuer_ir_rss", ir_rss_url=bad)
    assert wi.build_url(CFG, "reddit_rss", sub="a/b?c") == "https://www.reddit.com/r/a%2Fb%3Fc/new/.rss"   # a plain parameter stays fully quoted


def test_feed_cdata_dtd_and_unsafe_links():
    cdata = "<rss><channel><item><title><![CDATA[Why <!DOCTYPE html> matters]]></title><link>https://acme.substack.com/p/2</link></item>" \
            "<item><title>bad</title><link>javascript:alert(1)</link></item><item><title>plain</title><link>http://acme.substack.com/p/3</link></item></channel></rss>"
    assert [r["url"] for r in wi.normalize("substack_rss", cdata, CFG)] == ["https://acme.substack.com/p/2"]
    with pytest.raises(ValueError, match="DTD"): wi.parse_feed('<!doctype rss [<!entity x "y">]><rss/>')


@pytest.mark.parametrize("text,entity,want", [
    ("Micron unveils cutting-edge HBM with 30% density gain in 2027", "Micron", None),
    ("Micron mission statement mentions 30% in 2027", "Micron", None),
    ("Micron recording studio 30% booked in 2027", "Micron", None),
    ("Micron cutting HBM capex 10% in 2027", "Micron", -1),
    ("NOW raised FY2027 subscription guidance 10%", "NOW", 1),
    ("Shares are now up 10% and guidance was raised for 2027", "NOW", None),
    ("$now raised guidance 10% for 2027", "NOW", 1),
    ("All suppliers raised prices 10% in 2027", "ALL", None),
    ("micron raised output 30% in 2027", "Micron", 1),
])
def test_direction_words_and_short_tickers(text, entity, want):
    ev = wi.extract_events(item(text), [entity])
    assert (ev[0]["direction"] if ev else None) == want


def test_parse_feed_refuses_comment_pi_smuggled_dtd_and_runs_expat_first(monkeypatch):
    smuggled = ('<!-- <![CDATA[ --><!DOCTYPE rss [<!ENTITY x "EXPANDED_SECRET">]><!-- ]]> -->'
                '<rss><channel><item><title>&x;</title><link>https://acme.substack.com/p/1</link></item></channel></rss>')
    pi_smuggled = '<?pi <![CDATA[ ?><!DOCTYPE rss [<!ENTITY x "SECRET">]><rss><channel><item><title>&x;</title></item></channel></rss>'
    real_fromstring = wi.ET.fromstring
    def guard_fromstring(xml_text):
        raise AssertionError("ET.fromstring must not run when DTD/entity is present")
    monkeypatch.setattr(wi.ET, "fromstring", guard_fromstring)
    for bad in (smuggled, pi_smuggled):
        with pytest.raises(ValueError, match="FEED_DTD_REFUSED"): wi.parse_feed(bad)
    with pytest.raises(wi.ET.ParseError): wi.parse_feed("<rss><unclosed>")

    # Even if the regex pre-check were bypassed, Expat catches DTD/entity BEFORE ET.fromstring runs
    monkeypatch.setattr(wi, "re", SimpleNamespace(sub=re.sub, search=lambda *a, **k: None, S=re.S, I=re.I))
    with pytest.raises(ValueError, match="FEED_DTD_REFUSED"):
        wi.parse_feed('<!DOCTYPE rss [<!ENTITY x "SECRET">]><rss><channel><item><title>&x;</title></item></channel></rss>')
    monkeypatch.setattr(wi, "re", re)

    monkeypatch.setattr(wi.ET, "fromstring", real_fromstring)
    ok = ('<?xml version="1.0"?><rss><!-- comment with <![CDATA[ --><channel><item>'
          '<title><![CDATA[Why <!DOCTYPE html> matters]]></title><link>https://acme.substack.com/p/4</link></item></channel></rss>')
    assert [r["url"] for r in wi.normalize("substack_rss", ok, CFG)] == ["https://acme.substack.com/p/4"]

    col, _, _ = _gate(lambda u: b"" if u.endswith("robots.txt") else (smuggled.encode() if "dtd" in u else b"<rss><broken>"))
    out = wi.collect(CFG, col, [("substack_rss", {"pub": "dtd"}), ("substack_rss", {"pub": "bad"})], ["Micron"], NOW)
    assert out["fetch_status"] == {"https://dtd.substack.com/feed": "PARSE_FAILED:ValueError", "https://bad.substack.com/feed": "PARSE_FAILED:ParseError"}


def test_estimate_missing_tier2_ignores_tier3_noise():
    base = {"entity": "Micron", "direction": 1, "unit": "%", "quote": "Micron HBM output grew in 2027", "url": "https://example.com/1"}
    events = [
        {**base, "tier": 2, "family": "wire_globenewswire", "magnitude": 20.0, "url": "https://www.globenewswire.com/1"},
        {**base, "tier": 2, "family": "wire_prnewswire", "magnitude": 22.0, "url": "https://www.prnewswire.com/1"},
        {**base, "tier": 3, "family": "reddit", "magnitude": 300.0, "url": "https://www.reddit.com/r/x/1"},
        {**base, "tier": 3, "family": "hackernews", "magnitude": 400.0, "url": "https://news.ycombinator.com/item?id=1"},
        {**base, "tier": 3, "family": "substack", "magnitude": 500.0, "url": "https://acme.substack.com/p/1"},
    ]
    est = wi.estimate_missing("hbm_growth", None, events, CFG, keyword="HBM", entity="Micron")
    assert (est["basis"], est["value"], est["band_pct"], est["low"], est["high"]) == ("TIER2_ESTIMATE", 21.0, 40.0, 12.6, 29.4)
    assert est["corroboration_families"] == ["wire_globenewswire", "wire_prnewswire"]
    assert len(est["quotes"]) == 2 and all(q["tier"] == 2 for q in est["quotes"])

    est_t3 = wi.estimate_missing("hbm_growth", None, events[1:], CFG, keyword="HBM", entity="Micron")
    assert est_t3["basis"] == "TIER3_ESTIMATE" and est_t3["corroboration_families"] == ["hackernews", "reddit", "substack", "wire_prnewswire"]
