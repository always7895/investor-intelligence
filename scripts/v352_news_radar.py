#!/usr/bin/env python3
"""v3.5.2 T2 free news radar: an off-slot collector job (v345_collect.py, name `news_radar`).

Free public sources only, no API key, no login, no social source: the SEC current-filings Atom feeds (8-K, Form 4, SC 13D), public RSS/Atom
feeds (Google News queries, GlobeNewswire / PR Newswire / Business Wire, CNBC, MarketWatch, Nasdaq and Yahoo per-symbol headlines; all in
config/news-radar-v1.json with an enabled flag each) and the cashtags of the local Serenity public archive. Only headline, link and time are
read; only counts, source groups and timestamps are kept (never text: the response cache holds the parsed observations, ids and times, never a feed body;
only robots.txt bodies are cached as text). Each feed has its own circuit breaker and a TTL cache, respects robots.txt
(non-SEC), paces itself per host, and a failing feed is counted and skipped, never fatal. Output: data/cache/news_radar/latest.json (stamped cache,
rolling 7-day heat list) plus data/cache/news_radar/heat/YYYY-MM-DD.json; local only, no KV, no LINE. Heat is a gate input for the candidate
pool (a company needs >= 2 independent source groups or an 8-K), never a score.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import v345_collect as oc  # noqa: E402
import v345_sec_lock as sec_lock  # noqa: E402

CONFIG = "config/news-radar-v1.json"
SCHEMA = "V352_NEWS_RADAR_V1"
MAX_FEED_BYTES = 2 * 1024 * 1024
SEC_FEED_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={type}&company=&dateb=&owner=include&start={start}&count={count}&output=atom"
_A = "{http://www.w3.org/2005/Atom}"
_TITLE = re.compile(r"^(?P<form>.+?) - (?P<name>.+) \((?P<cik>\d{10})\) \((?P<role>[^()]+)\)$")
_CASHTAG = re.compile(r"(?<![\w$])\$([A-Za-z][A-Za-z0-9.\-]{0,7})(?![A-Za-z0-9])")
_EXCH = re.compile(r"\b(?i:NASDAQ|NYSE(?: American| Arca)?|NYSEARCA|NYSEAMERICAN|AMEX|CBOE|OTCMKTS|OTC)\s*:\s*([A-Z][A-Z0-9.\-]{0,7})(?![A-Za-z0-9])")
_TOKEN = re.compile(r"[A-Za-z0-9&]+(?:'s)?")
_SUFFIX = frozenset(("inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "llc", "lp", "holdings", "holding", "group", "sa", "nv", "ag"))
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")


class _Bound(Exception):
    """The per-run request bound of a source group is spent."""


def load_config(root: Path) -> dict[str, Any]:
    return json.loads((Path(root) / CONFIG).read_text(encoding="utf-8"))


def _h12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _dt(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        moment = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            moment = parsedate_to_datetime(raw.strip())
        except (TypeError, ValueError, IndexError):
            return None
    return moment.astimezone(timezone.utc) if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


# ---- cache + circuit breaker -------------------------------------------------------------------------------------------------------------------------

def _cache_file(cdir: Path, url: str) -> Path:
    return Path(cdir) / (hashlib.sha256(url.encode("utf-8")).hexdigest()[:32] + ".json")


def cache_read(cdir: Path, url: str, ttl_hours: float, now: datetime) -> dict[str, Any] | None:
    try:
        doc = json.loads(_cache_file(cdir, url).read_text(encoding="utf-8"))
        at = oc._parse_utc(doc.get("at"))
        return doc if at is not None and 0 <= (now - at).total_seconds() <= ttl_hours * 3600.0 else None
    except (OSError, ValueError, AttributeError):
        return None


def cache_write(cdir: Path, url: str, now: datetime, value: dict[str, Any]) -> None:
    oc.atomic_write_json(_cache_file(cdir, url), {"at": oc._iso(now), **value})


def cached_robots(cdir: Path, url: str, ttl_hours: float, now: datetime, get: Callable[[str], bytes]) -> str:
    """robots.txt body (the only text kept on disk; a policy file, not content), cached for `ttl_hours`. Errors propagate."""
    hit = cache_read(cdir, url, ttl_hours, now)
    if hit is not None and isinstance(hit.get("body"), str):
        return hit["body"]
    body = get(url).decode("utf-8-sig", "replace")   # a BOM must not glue itself to the first field name
    cache_write(cdir, url, now, {"body": body})
    return body


_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def _norm_path(path: str) -> str:
    """RFC 9309 2.2.2: compare paths after percent-encoding normalisation: non-ASCII UTF-8 octets are percent-encoded, escapes of unreserved characters are decoded, other escapes are upper-cased."""
    raw, out, i = path.encode("utf-8"), [], 0
    while i < len(raw):
        c = raw[i]
        if c == 0x25 and i + 2 < len(raw) + 0 and re.fullmatch(rb"[0-9A-Fa-f]{2}", raw[i + 1:i + 3]):
            v = int(raw[i + 1:i + 3], 16)
            out.append(chr(v) if chr(v) in _UNRESERVED else f"%{v:02X}")
            i += 3
        elif c >= 0x80:
            out.append(f"%{c:02X}")
            i += 1
        else:
            out.append(chr(c))
            i += 1
    return "".join(out)


def robots_allows(body: str, user_agent: str, url: str) -> bool:
    """RFC 9309: the group of the longest user-agent token contained in ours (else `*`; groups of the same agent merge); the longest matching rule wins,
    Allow wins a tie; `*` matches any run, a trailing `$` anchors the end; an empty Disallow allows everything."""
    groups: dict[str, list[tuple[bool, str]]] = {}
    agents: list[str] = []
    in_rules = False
    for line in body.lstrip("﻿").splitlines():
        field, sep, value = line.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if not sep:
            continue
        if field == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif field in ("allow", "disallow") and agents:
            in_rules = True
            for agent in agents:
                groups[agent].append((field == "allow", value))
    ua = user_agent.lower()
    named = [a for a in groups if a != "*" and a and a in ua]
    rules = groups.get(max(named, key=len)) if named else groups.get("*")
    parsed = urllib.parse.urlparse(url)
    target = _norm_path((parsed.path or "/") + ("?" + parsed.query if parsed.query else ""))
    best_len, allowed = -1, True
    for allow, pattern in rules or ():
        if not pattern:
            continue
        pattern = _norm_path(pattern)
        rx = re.escape(pattern.removesuffix("$")).replace("\\*", ".*") + ("$" if pattern.endswith("$") else "")
        if re.match(rx, target) and (len(pattern) > best_len or (len(pattern) == best_len and allow)):
            best_len, allowed = len(pattern), allow
    return allowed


def breaker_open(state: dict[str, Any], now: datetime) -> bool:
    until = oc._parse_utc(state.get("open_until"))
    return until is not None and now < until


def breaker_record(state: dict[str, Any], ok: bool, now: datetime, cfg: dict[str, Any], error: str | None = None) -> None:
    """Success closes it; `fail_threshold` failed runs in a row open it for `cooldown_hours` (then one trial run is allowed)."""
    if ok:
        state.clear()
        return
    state["fails"] = int(state.get("fails", 0)) + 1
    state["last_error"] = error or "FAILED"
    if state["fails"] >= cfg["breaker"]["fail_threshold"]:
        state["open_until"] = oc._iso(now + timedelta(hours=cfg["breaker"]["cooldown_hours"]))


# ---- company mapping ---------------------------------------------------------------------------------------------------------------------------------

def name_key(name: str) -> tuple[str, ...]:
    words = re.findall(r"[a-z0-9&]+", name.lower().replace("'", ""))
    while words and words[-1] in _SUFFIX:
        words.pop()
    return tuple(words)


class Matcher:
    """Cashtags / exchange tags / company names -> CIK from the SEC ticker map. Unknown tags are dropped and counted (UNMAPPED); a ticker or name that
    belongs to several CIKs is dropped (AMBIGUOUS). Confusables guard: a bare ticker is never matched (it needs a cashtag or an exchange tag); a single-word
    name needs >= 5 letters, a capital first letter and must not be a common word; a name that starts with a short or common word (ON Semiconductor) must
    be written in capitals there."""

    def __init__(self, records: list[dict[str, Any]], cfg: dict[str, Any]) -> None:
        self.drops: Counter[str] = Counter()
        self.t2c: dict[str, int | None] = {}
        self.names: dict[tuple[str, ...], set[int]] = {}
        self.conf_words = frozenset(cfg["confusable_words"])
        conf_names = frozenset(cfg["confusable_names"])
        for rec in records:
            for ticker in rec["tickers"]:
                self.t2c[ticker] = rec["cik"] if self.t2c.get(ticker, rec["cik"]) == rec["cik"] else None
            key = name_key(rec["name"])
            if key and not (len(key) == 1 and (len(key[0]) < 5 or key[0] in conf_names)):
                self.names.setdefault(key, set()).add(rec["cik"])
        self.maxn = min(4, max((len(k) for k in self.names), default=1))
        self.trusted: set[int] = set()   # CIKs of the tracked candidate symbols: a single-word name is believed only for these or next to a cashtag / exchange tag

    def cik_of(self, ticker: str) -> int | None:
        return self.t2c.get(ticker.upper().rstrip("."), self.t2c.get(ticker.upper().rstrip(".").replace(".", "-")))

    def _tag(self, raw: str) -> int | None:
        cik = self.cik_of(raw)
        if cik is None:
            self.drops["AMBIGUOUS" if raw.upper().rstrip(".") in self.t2c else "UNMAPPED"] += 1
        return cik

    def find(self, text: str, *, names: bool = True) -> set[int]:
        found: set[int] = set()
        for rx in (_CASHTAG, _EXCH):
            for match in rx.finditer(text):
                cik = self._tag(match.group(1))
                if cik is not None:
                    found.add(cik)
        if not names:
            return found
        believed = found | self.trusted
        tokens = [m.group() for m in _TOKEN.finditer(text)]
        norm = [t.lower().removesuffix("'s") for t in tokens]
        i = 0
        while i < len(tokens):
            for n in range(min(self.maxn, len(tokens) - i), 0, -1):
                ciks = self.names.get(tuple(norm[i:i + n]))
                raw = tokens[i].removesuffix("'s")
                if ciks is None or not raw[0].isupper() or ((norm[i] in self.conf_words or len(norm[i]) <= 3) and raw != raw.upper()):
                    continue
                if len(ciks) != 1:
                    self.drops["AMBIGUOUS"] += 1
                elif n > 1 or ciks <= believed:
                    found |= ciks
                else:
                    self.drops["SINGLE_WORD_UNCONFIRMED"] += 1
                i += n - 1
                break
            i += 1
        return found


# ---- parsers (headline, link, time only) -------------------------------------------------------------------------------------------------------------

def _xml(text: str) -> ET.Element:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:   # no entity expansion from a remote document
        raise ValueError("RADAR_XML_DTD_REFUSED")
    return ET.fromstring(text)


def _ct(elem: ET.Element, name: str) -> str:
    for child in elem:
        if child.tag.rsplit("}", 1)[-1] == name and child.text:
            return child.text.strip()
    return ""


def parse_sec_atom(text: str, group: str, roles: list[str], now: datetime, drops: Counter[str]) -> list[tuple[str, str, int, str]]:
    out = []
    for entry in _xml(text).iter(_A + "entry"):
        title = (entry.findtext(_A + "title") or "").strip()
        match = _TITLE.match(title)
        if match is None:
            drops["SEC_TITLE"] += 1
        elif match["role"] not in roles:
            drops["SEC_ROLE"] += 1   # the same Form 4 / 13D appears once per party; only the issuer / subject row counts
        else:
            ident = entry.findtext(_A + "id") or title
            out.append((group, _h12(ident.split("accession-number=")[-1]), int(match["cik"]), oc._iso(_dt(entry.findtext(_A + "updated")) or now)))
    return out


def parse_feed(text: str) -> list[dict[str, Any]]:
    """RSS 2.0 items and Atom entries -> {title, key, ts}. No summary or content is read."""
    rows = []
    for elem in _xml(text).iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag == "item":
            link, ident, stamp = _ct(elem, "link"), _ct(elem, "guid"), _ct(elem, "pubDate") or _ct(elem, "date")
        elif tag == "entry":
            link = next((c.get("href", "") for c in elem if c.tag.rsplit("}", 1)[-1] == "link"), "")
            ident, stamp = _ct(elem, "id"), _ct(elem, "updated") or _ct(elem, "published")
        else:
            continue
        rows.append({"title": _ct(elem, "title"), "key": _h12(link or ident), "ts": _dt(stamp)})
    return rows


def headline_obs(text: str, group: str, matcher: Matcher, now: datetime, max_age_days: float, drops: Counter[str], strip_publisher: bool) -> list[tuple[str, str, int, str]]:
    out = []
    for row in parse_feed(text):
        ts = row["ts"]
        if ts is None:
            drops["NO_TIME"] += 1
        elif now - ts > timedelta(days=max_age_days):
            drops["OLD_ITEM"] += 1
        else:
            title = row["title"].rsplit(" - ", 1)[0] if strip_publisher else row["title"]
            ciks = matcher.find(title)
            drops["NO_COMPANY"] += 0 if ciks else 1
            out.extend((group, row["key"], cik, oc._iso(min(ts, now))) for cik in sorted(ciks))
    return out


def serenity_obs(path: Path, now: datetime, matcher: Matcher, cfg: dict[str, Any], drops: Counter[str]) -> list[tuple[str, str, int, str]] | None:
    """Cashtags of original posts of the local archive (data/cache/serenity_archive.json, refreshed by the existing Serenity job); None = archive absent."""
    import serenity_signals as ss

    if not path.is_file() or path.stat().st_size > cfg["serenity"]["max_bytes"]:
        return None
    posts = json.loads(path.read_text(encoding="utf-8")).get("posts", [])
    out = []
    for post in posts if isinstance(posts, list) else []:
        stamp = ss.parse_time(post.get("createdAtISO")) if isinstance(post, dict) else None
        if stamp is None or stamp > now or now - stamp > timedelta(days=cfg["window_days"]) or ss.source_kind(post) == "REPOST":
            continue
        out.extend((cfg["serenity"]["group"], _h12(ss.post_key(post)), cik, oc._iso(stamp)) for cik in sorted(matcher.find(str(post.get("text") or ""), names=False)))
    return out


# ---- heat store --------------------------------------------------------------------------------------------------------------------------------------

def merge_heat(hdir: Path, today: date, window_days: int, new: list[tuple[str, str, int, str]]) -> dict[str, str]:
    """Adds the observations to today's daily file (an item already held in any file of the window is not counted twice), prunes day files older than the
    window, and returns every item of the window as {"group|id|cik": ts}."""
    hdir.mkdir(parents=True, exist_ok=True)
    first = today - timedelta(days=window_days - 1)
    held: dict[str, str] = {}
    mine: dict[str, str] = {}
    for item in sorted(hdir.iterdir()):
        if not _DAY.fullmatch(item.name) or not item.is_file():
            continue
        try:
            if date.fromisoformat(item.stem) < first:
                item.unlink()
                continue
            items = json.loads(item.read_text(encoding="utf-8"))["items"]
        except (OSError, ValueError, KeyError):
            continue
        held.update(items)
        if item.stem == today.isoformat():
            mine = dict(items)
    for group, ident, cik, ts in new:
        key = f"{group}|{ident}|{cik}"
        if key not in held:
            held[key] = mine[key] = ts
    oc.atomic_write_json(hdir / f"{today.isoformat()}.json", {"schema": SCHEMA, "day": today.isoformat(), "items": mine})
    return held


def heat_rows(items: dict[str, str], cap: int) -> tuple[list[dict[str, Any]], int]:
    by_cik: dict[int, dict[str, Any]] = {}
    for key, ts in items.items():
        group, _, cik = key.split("|")
        row = by_cik.setdefault(int(cik), {"cik": int(cik), "mentions": 0, "sources": set(), "first_seen": ts, "last_seen": ts})
        row["mentions"] += 1
        row["sources"].add(group)
        row["first_seen"], row["last_seen"] = min(row["first_seen"], ts), max(row["last_seen"], ts)
    rows = []
    for row in by_cik.values():
        row["eight_k"] = "sec_8k" in row["sources"]
        row["sources"] = sorted(row["sources"])
        row["n_sources"] = len(row["sources"])
        row["gate_ok"] = row["eight_k"] or row["n_sources"] >= 2   # pool-entry gate input (T4): >= 2 independent source groups or an 8-K
        rows.append(row)
    rows.sort(key=lambda r: (not r["gate_ok"], -r["n_sources"], -r["mentions"], r["cik"]))
    return rows[:cap], max(0, len(rows) - cap)


# ---- network ------------------------------------------------------------------------------------------------------------------------------------------

def http_fetcher(hosts: frozenset[str], user_agent: str) -> Callable[[str], bytes]:
    """Public RSS/robots GET: https only, host allow-list (also for redirects), size cap, no cookies, no credentials."""
    def check(url: str) -> None:
        p = urllib.parse.urlparse(url)
        if p.scheme != "https" or p.hostname not in hosts or p.port not in (None, 443) or p.username or p.password:
            raise ValueError("RADAR_URL_REFUSED")

    class SameHosts(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            check(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(SameHosts)

    def fetch(url: str) -> bytes:
        check(url)
        with opener.open(urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/plain;q=0.5"}), timeout=20) as resp:
            raw = resp.read(MAX_FEED_BYTES + 1)
        if len(raw) > MAX_FEED_BYTES:
            raise ValueError("RADAR_PAYLOAD_TOO_LARGE")
        return raw

    return fetch


def sec_fetcher() -> Callable[[str], bytes]:
    """SEC: the identity headers the other SEC jobs use; the ticker map URL, or the getcurrent feed (the one SEC query URL these jobs allow)."""
    plain = oc.sec_http_fetcher()

    def fetch(url: str) -> bytes:
        p = urllib.parse.urlparse(url)
        if p.scheme != "https" or p.hostname != "www.sec.gov" or p.port not in (None, 443) or p.username or p.password or p.fragment:
            raise ValueError("SEC_URL_REFUSED")
        if not p.query:
            return plain(url)
        if p.path != "/cgi-bin/browse-edgar" or urllib.parse.parse_qs(p.query).get("action") != ["getcurrent"]:
            raise ValueError("SEC_URL_REFUSED")
        from sec_contact_headers import sec_identity_headers

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                raise ValueError("SEC_REDIRECT_REFUSED")

        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, headers=sec_identity_headers()), timeout=30) as resp:
            raw = resp.read(MAX_FEED_BYTES + 1)
        if len(raw) > MAX_FEED_BYTES:
            raise ValueError("SEC_PAYLOAD_TOO_LARGE")
        return raw

    return fetch


def candidate_symbols(runtime: Path) -> list[str]:
    """US symbols of the tracked layer capturers (config/bottleneck-layers-v3.json), for the per-ticker queries and per-symbol feeds."""
    try:
        layers = json.loads((Path(runtime) / "config" / "bottleneck-layers-v3.json").read_text(encoding="utf-8"))["layers"]
    except (OSError, ValueError, KeyError):
        return []
    return sorted({c["symbol"] for layer in layers for c in layer.get("capturers", []) if c.get("symbol") and "." not in c["symbol"]})


# ---- the job -------------------------------------------------------------------------------------------------------------------------------------------

def collect(
    root: Path,
    now: datetime,
    *,
    force: bool = False,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    fetch: Callable[[str], bytes] | None = None,
    sec_fetch: Callable[[str], bytes] | None = None,
    max_rps: float = oc.DEFAULT_SEC_RPS,
    limit: int | None = None,
    tickers_file: Path | None = None,
    candidates: list[str] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`limit` caps the network requests of every source group (dry runs). Writes only data/cache/news_radar, the stamped cache, the SEC lock and (as the
    universe_prices job does) the shared SEC ticker file in the companyfacts cache dir, refreshed at most daily and only with a body that parses."""
    runtime = Path(root).resolve()
    cfg = config or load_config(runtime)
    if not force and oc.load_fresh_cache(runtime, "news_radar", now, max_age_hours=cfg["refresh_hours"]) is not None:
        return {"collector": "news_radar", "status": "SKIPPED_FRESH"}
    base = oc._assert_inside(runtime, runtime / "data" / "cache" / "news_radar")
    http_dir = base / "http"
    prev = oc.load_fresh_cache(runtime, "news_radar", now, ignore_age=True)
    breakers: dict[str, dict[str, Any]] = dict((prev["payload"].get("breakers") or {}) if prev and isinstance(prev.get("payload"), dict) else {})
    started = clock_fn()
    drops: Counter[str] = Counter()
    summary: dict[str, dict[str, Any]] = {}
    obs: list[tuple[str, str, int, str]] = []
    rate = oc.SecRateLimiter(max_rps=max_rps)
    sec = sec_fetch

    def cap(n: int) -> int:
        return n if limit is None else min(n, limit)

    def out_of_time() -> bool:
        return (deadline is not None and clock_fn() >= deadline) or clock_fn() - started > cfg["max_seconds"]

    def sec_get(url: str) -> bytes:
        nonlocal sec
        sec = sec or sec_fetcher()
        rate.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=oc.SEC_LOCK_WAIT_SECONDS):
            return sec(url)

    web = fetch or http_fetcher(frozenset(urllib.parse.urlparse(u).hostname for f in cfg["rss"]["feeds"].values() for u in (f.get("urls") or [f.get("url", "")]) if u), cfg["user_agent"])
    last_at: dict[str, float] = {}

    def paced(url: str) -> bytes:
        host = urllib.parse.urlparse(url).hostname or ""
        wait = cfg["rss"]["min_interval_seconds"] - (clock_fn() - last_at.get(host, -1e9))
        if wait > 0:
            sleep_fn(wait)
        last_at[host] = clock_fn()
        return web(url)

    def run_group(key: str, urls: list[tuple[str, float]], get: Callable[[str], bytes], parse: Callable[[str], list[tuple[str, str, int, str]]], bound: int) -> None:
        state = breakers.setdefault(key, {})
        if breaker_open(state, now):
            summary[key] = {"status": "BREAKER_OPEN", "until": state["open_until"]}
            return
        s = summary[key] = {"status": "OK", "requests": 0, "cache": 0, "fail": 0, "ok": 0, "items": 0}

        def net(url: str) -> bytes:
            if s["requests"] >= bound:
                raise _Bound()
            s["requests"] += 1
            return get(url)

        consecutive, error = 0, None
        for url, ttl in urls:
            if out_of_time():
                s["reason"] = "DEADLINE"
                break
            try:
                hit = cache_read(http_dir, url, ttl, now)
                if hit is not None and isinstance(hit.get("obs"), list):
                    found, how = [tuple(o) for o in hit["obs"]], "cache"
                else:   # only the parsed observations are cached, never the feed body
                    found, how = parse(net(url).decode("utf-8", "replace")), "net"
                    cache_write(http_dir, url, now, {"obs": found})
            except _Bound:
                s["reason"] = "BOUND"
                break
            except sec_lock.SecLockBusy:
                s["reason"], s["requests"] = "SEC_BUSY", s["requests"] - 1
                break
            except Exception as err:  # noqa: BLE001 - one bad feed document or request never stops the run
                s["fail"], consecutive, error = s["fail"] + 1, consecutive + 1, type(err).__name__
                if consecutive >= cfg["breaker"]["fail_threshold"]:
                    s["reason"] = "RUN_FAIL_LIMIT"
                    break
                continue
            s["cache" if how == "cache" else "ok"] += 1
            consecutive = 0
            s["items"] += len(found)
            obs.extend(found)
        if s["ok"] + s["fail"]:
            breaker_record(state, s["ok"] > 0, now, cfg, error)
        s["status"] = "FAILED" if s["fail"] and not (s["ok"] or s["cache"]) else "PARTIAL" if s["fail"] else "OK"
        if error:
            s["error"] = error

    # SEC ticker map (the file the universe_prices job keeps; refreshed here when older than a day)
    lines = Path(tickers_file) if tickers_file else oc.companyfacts_cache_dir(runtime) / "company_tickers_exchange.json"
    try:
        if not lines.is_file() or not 0 <= (now - datetime.fromtimestamp(lines.stat().st_mtime, timezone.utc)).total_seconds() < 24 * 3600:
            raw = sec_get(oc.SEC_TICKERS_EXCHANGE_URL)
            oc.parse_sec_universe(raw)   # a bad 200 body must not replace the file other jobs read
            oc.atomic_write_bytes(lines, raw)
    except Exception:  # noqa: BLE001 - busy lock, network or identity error: use the file we have, else the text sources are off (counted)
        pass
    try:
        matcher = Matcher(oc.parse_sec_universe(lines.read_bytes()), cfg) if lines.is_file() else None
    except (OSError, ValueError, KeyError):
        matcher = None

    # 1) SEC current-filings feeds (CIK is in the entry title; shared fair-access lock and rate limiter)
    sec_cfg = cfg["sec"]
    budget = sec_cfg["requests_per_run"]
    for key, feed in sec_cfg["feeds"].items():
        if not feed["enabled"]:
            summary[key] = {"status": "OFF", "reason": "DISABLED"}
            continue
        urls = [(SEC_FEED_URL.format(type=urllib.parse.quote(t), start=i * sec_cfg["feed_count"], count=sec_cfg["feed_count"]), feed["ttl_hours"]) for t in feed["types"] for i in range(feed["pages"])]
        run_group(key, urls, sec_get, lambda body, k=key, f=feed: parse_sec_atom(body, k, f["roles"], now, drops), min(budget, cap(len(urls))))
        budget = max(0, budget - summary[key].get("requests", 0))

    # 2) public RSS/Atom feeds (need the ticker map; robots.txt respected)
    robots: dict[str, str] = {}
    ua = cfg["user_agent"]

    def robots_ok(url: str) -> bool:
        host = urllib.parse.urlparse(url).hostname or ""
        if host not in robots:
            def rget(u: str) -> bytes:
                try:
                    return paced(u)
                except urllib.error.HTTPError as err:
                    if err.code in (401, 403):
                        return b"User-agent: *\nDisallow: /\n"
                    if 400 <= err.code < 500:
                        return b""
                    raise
            robots[host] = cached_robots(http_dir, f"https://{host}/robots.txt", cfg["rss"]["robots_ttl_hours"], now, rget)
        return robots_allows(robots[host], ua, url)

    symbols = candidates if candidates is not None else candidate_symbols(runtime)
    if matcher is not None:
        matcher.trusted = {c for c in map(matcher.cik_of, symbols) if c is not None}
    for key, feed in cfg["rss"]["feeds"].items():
        if not feed["enabled"]:
            summary[key] = {"status": "OFF", "reason": "DISABLED"}
            continue
        if matcher is None:
            summary[key] = {"status": "OFF", "reason": "NO_TICKER_MAP"}
            continue
        if breaker_open(breakers.get(key, {}), now):
            summary[key] = {"status": "BREAKER_OPEN", "until": breakers[key]["open_until"]}
            continue
        if out_of_time():   # robots.txt requests are requests too
            summary[key] = {"status": "OFF", "reason": "DEADLINE"}
            continue
        if feed["kind"] == "google_query":
            urls = [(feed["url"].format(q=urllib.parse.quote_plus(q + " when:2d")), feed["ttl_hours"]) for q in feed["queries"].values()]
            urls += [(feed["url"].format(q=urllib.parse.quote_plus(f'"{s}" stock when:2d')), feed["candidate_ttl_hours"]) for s in symbols]
        elif feed["kind"] == "symbol":
            urls = [(feed["url"].format(s=urllib.parse.quote(s)), feed["ttl_hours"]) for s in symbols]
        else:
            urls = [(u, feed["ttl_hours"]) for u in feed["urls"]]
        try:
            allowed = [(u, t) for u, t in urls if robots_ok(u)]
        except Exception as err:  # noqa: BLE001 - robots.txt unreadable: skip the feed this run (counted), try again next run
            summary[key] = {"status": "OFF", "reason": "ROBOTS_UNREADABLE", "error": type(err).__name__}
            continue
        if not allowed:
            summary[key] = {"status": "OFF", "reason": "ROBOTS_DISALLOWED"}
            continue
        run_group(key, allowed, paced, lambda body, k=key, f=feed: headline_obs(body, f["group"], matcher, now, cfg["item_max_age_days"], drops, k == "google_news"), cap(feed["requests_per_run"]))
        if len(allowed) < len(urls):
            summary[key]["robots_disallowed"] = len(urls) - len(allowed)

    # 3) Serenity public archive cashtags (local file; no network)
    if cfg["serenity"]["enabled"] and matcher is not None:
        found = serenity_obs(runtime / cfg["serenity"]["archive"], now, matcher, cfg, drops)
        summary["serenity"] = {"status": "OFF", "reason": "ARCHIVE_ABSENT"} if found is None else {"status": "OK", "items": len(found)}
        obs.extend(found or [])
    elif cfg["serenity"]["enabled"]:
        summary["serenity"] = {"status": "OFF", "reason": "NO_TICKER_MAP"}
    if matcher is not None:
        drops.update(matcher.drops)

    for old in http_dir.glob("*.json") if http_dir.is_dir() else ():   # the response cache only needs to outlive the longest TTL
        if now.timestamp() - old.stat().st_mtime > 2 * 86400:
            old.unlink()
    items = merge_heat(base / "heat", now.date(), cfg["window_days"], obs)
    rows, truncated = heat_rows(items, cfg["heat_rows_max"])
    payload = {"schema": SCHEMA, "asof": oc._iso(now), "window_days": cfg["window_days"], "heat": rows, "heat_truncated": truncated,
               "sources": summary, "breakers": {k: v for k, v in breakers.items() if v}, "dropped_per_document": dict(sorted(drops.items()))}
    oc.write_stamped_cache(runtime, "news_radar", payload, now=now, max_age_hours=oc.COLLECTOR_SPECS["news_radar"]["max_age_hours"])
    live = [v for v in summary.values() if v["status"] in ("OK", "PARTIAL")]
    return {"collector": "news_radar", "status": "OK" if live else "DEGRADED", "heat_rows": len(rows), "gate_ok": sum(r["gate_ok"] for r in rows), "new_observations": len(obs),
            "requests": sum(v.get("requests", 0) for v in summary.values()), "sources": {k: v["status"] + (":" + v["reason"] if v.get("reason") else "") for k, v in summary.items()},
            "dropped_per_document": dict(sorted(drops.items()))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the news radar once (dry run against a scratch runtime root; nothing is published).")
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=None, help="max network requests per source group")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(collect(args.runtime_root, oc._utc_now(), force=args.force, limit=args.limit), sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
