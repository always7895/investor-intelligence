#!/usr/bin/env python3
"""v3.5.2 T2 free news radar: an off-slot collector job (v345_collect.py, name `news_radar`)."""
from __future__ import annotations

import argparse, json, re, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import core_primitives as cp, v345_collect as oc, v345_sec_lock as sec_lock  # noqa: E402

CONFIG, SCHEMA, MAX_FEED_BYTES = "config/news-radar-v1.json", "V352_NEWS_RADAR_V1", 2 * 1024 * 1024
SEC_FEED_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={type}&company=&dateb=&owner=include&start={start}&count={count}&output=atom"
_A, _TITLE = "{http://www.w3.org/2005/Atom}", re.compile(r"^(?P<form>.+?) - (?P<name>.+) \((?P<cik>\d{10})\) \((?P<role>[^()]+)\)$")
_CASHTAG = re.compile(r"(?<![\w$])\$([A-Za-z][A-Za-z0-9.\-]{0,7})(?![A-Za-z0-9])")
_EXCH = re.compile(r"\b(?i:NASDAQ|NYSE(?: American| Arca)?|NYSEARCA|NYSEAMERICAN|AMEX|CBOE|OTCMKTS|OTC)\s*:\s*([A-Z][A-Z0-9.\-]{0,7})(?![A-Za-z0-9])")
_TOKEN = re.compile(r"[A-Za-z0-9&]+(?:'s)?")
_SUFFIX = frozenset(("inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "llc", "lp", "holdings", "holding", "group", "sa", "nv", "ag"))
_DAY, _UNRESERVED = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$"), frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")

class _Bound(Exception): pass

load_config = lambda root: json.loads((Path(root) / CONFIG).read_text(encoding="utf-8"))
_h12 = lambda text: cp.sha256_hex(text)[:12]
_dt = cp.parse_utc_flex
_cache_file = lambda cdir, url: Path(cdir) / (cp.sha256_hex(url)[:32] + ".json")

def cache_read(cdir: Path, url: str, ttl_hours: float, now: datetime) -> dict[str, Any] | None:
    try:
        doc = json.loads(_cache_file(cdir, url).read_text(encoding="utf-8")); at = oc._parse_utc(doc.get("at"))
        return doc if at is not None and 0 <= (now - at).total_seconds() <= ttl_hours * 3600.0 else None
    except (OSError, ValueError, AttributeError): return None

cache_write = lambda cdir, url, now, value: oc.atomic_write_json(_cache_file(cdir, url), {"at": oc._iso(now), **value})

def cached_robots(cdir: Path, url: str, ttl_hours: float, now: datetime, get: Callable[[str], bytes]) -> str:
    if (hit := cache_read(cdir, url, ttl_hours, now)) is not None and isinstance(hit.get("body"), str): return hit["body"]
    body = get(url).decode("utf-8-sig", "replace"); cache_write(cdir, url, now, {"body": body}); return body

def _norm_path(path: str) -> str:
    raw, out, i = path.encode("utf-8"), [], 0
    while i < len(raw):
        c = raw[i]
        if c == 0x25 and i + 2 < len(raw) and re.fullmatch(rb"[0-9A-Fa-f]{2}", raw[i + 1:i + 3]): v = int(raw[i + 1:i + 3], 16); out.append(chr(v) if chr(v) in _UNRESERVED else f"%{v:02X}"); i += 3
        elif c >= 0x80: out.append(f"%{c:02X}"); i += 1
        else: out.append(chr(c)); i += 1
    return "".join(out)

def robots_allows(body: str, user_agent: str, url: str) -> bool:
    groups, agents, in_rules = {}, [], False
    for line in body.lstrip("\ufeff").splitlines():
        field, sep, val = line.split("#", 1)[0].partition(":"); field, val = field.strip().lower(), val.strip()
        if not sep: continue
        if field == "user-agent":
            if in_rules: agents, in_rules = [], False
            agents.append(val.lower()); groups.setdefault(val.lower(), [])
        elif field in ("allow", "disallow") and agents:
            in_rules = True
            for a in agents: groups[a].append((field == "allow", val))
    ua = user_agent.lower(); named = [a for a in groups if a != "*" and a and a in ua]
    rules = groups.get(max(named, key=len)) if named else groups.get("*")
    p = urllib.parse.urlparse(url); target = _norm_path((p.path or "/") + ("?" + p.query if p.query else "")); best_len, allowed = -1, True
    for allow, pat in rules or ():
        if not pat: continue
        pat = _norm_path(pat); rx = re.escape(pat.removesuffix("$")).replace("\\*", ".*") + ("$" if pat.endswith("$") else "")
        if re.match(rx, target) and (len(pat) > best_len or (len(pat) == best_len and allow)): best_len, allowed = len(pat), allow
    return allowed

breaker_open = lambda state, now: (u := oc._parse_utc(state.get("open_until"))) is not None and now < u

def breaker_record(state: dict[str, Any], ok: bool, now: datetime, cfg: dict[str, Any], error: str | None = None) -> None:
    if ok: state.clear(); return
    state["fails"], state["last_error"] = int(state.get("fails", 0)) + 1, error or "FAILED"
    if state["fails"] >= cfg["breaker"]["fail_threshold"]: state["open_until"] = oc._iso(now + timedelta(hours=cfg["breaker"]["cooldown_hours"]))

def name_key(name: str) -> tuple[str, ...]:
    words = re.findall(r"[a-z0-9&]+", name.lower().replace("'", ""))
    while words and words[-1] in _SUFFIX: words.pop()
    return tuple(words)

class Matcher:
    def __init__(self, records: list[dict[str, Any]], cfg: dict[str, Any]) -> None:
        self.drops: Counter[str] = Counter(); self.t2c: dict[str, int | None] = {}; self.names: dict[tuple[str, ...], set[int]] = {}
        self.conf_words, conf_names = frozenset(cfg["confusable_words"]), frozenset(cfg["confusable_names"])
        for rec in records:
            for t in rec["tickers"]: self.t2c[t] = rec["cik"] if self.t2c.get(t, rec["cik"]) == rec["cik"] else None
            key = name_key(rec["name"])
            if key and not (len(key) == 1 and (len(key[0]) < 5 or key[0] in conf_names)): self.names.setdefault(key, set()).add(rec["cik"])
        self.maxn, self.trusted = min(4, max((len(k) for k in self.names), default=1)), set()

    def cik_of(self, ticker: str) -> int | None:
        u = ticker.upper().rstrip("."); return self.t2c.get(u, self.t2c.get(u.replace(".", "-")))

    def _tag(self, raw: str) -> int | None:
        if (cik := self.cik_of(raw)) is None: self.drops["AMBIGUOUS" if raw.upper().rstrip(".") in self.t2c else "UNMAPPED"] += 1
        return cik

    def find(self, text: str, *, names: bool = True) -> set[int]:
        found = {c for rx in (_CASHTAG, _EXCH) for m in rx.finditer(text) if (c := self._tag(m.group(1))) is not None}
        if not names: return found
        believed, tokens = found | self.trusted, [m.group() for m in _TOKEN.finditer(text)]; norm, i = [t.lower().removesuffix("'s") for t in tokens], 0
        while i < len(tokens):
            for n in range(min(self.maxn, len(tokens) - i), 0, -1):
                ciks, raw = self.names.get(tuple(norm[i:i + n])), tokens[i].removesuffix("'s")
                if ciks is None or not raw[0].isupper() or ((norm[i] in self.conf_words or len(norm[i]) <= 3) and raw != raw.upper()): continue
                if len(ciks) != 1: self.drops["AMBIGUOUS"] += 1
                elif n > 1 or ciks <= believed: found |= ciks
                else: self.drops["SINGLE_WORD_UNCONFIRMED"] += 1
                i += n - 1; break
            i += 1
        return found

def _xml(text: str) -> ET.Element:
    if "<!DOCTYPE" in text or "<!ENTITY" in text: raise ValueError("RADAR_XML_DTD_REFUSED")
    return ET.fromstring(text)

_ct = lambda elem, name: next((c.text.strip() for c in elem if c.tag.rsplit("}", 1)[-1] == name and c.text), "")

def parse_sec_atom(text: str, group: str, roles: list[str], now: datetime, drops: Counter[str]) -> list[tuple[str, str, int, str]]:
    out = []
    for e in _xml(text).iter(_A + "entry"):
        title = (e.findtext(_A + "title") or "").strip(); m = _TITLE.match(title)
        if m is None: drops["SEC_TITLE"] += 1
        elif m["role"] not in roles: drops["SEC_ROLE"] += 1
        else: out.append((group, _h12((e.findtext(_A + "id") or title).split("accession-number=")[-1]), int(m["cik"]), oc._iso(_dt(e.findtext(_A + "updated")) or now)))
    return out

def parse_feed(text: str) -> list[dict[str, Any]]:
    rows = []
    for elem in _xml(text).iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag == "item": link, ident, stamp = _ct(elem, "link"), _ct(elem, "guid"), _ct(elem, "pubDate") or _ct(elem, "date")
        elif tag == "entry":
            link, ident, stamp = next((c.get("href", "") for c in elem if c.tag.rsplit("}", 1)[-1] == "link"), ""), _ct(elem, "id"), _ct(elem, "updated") or _ct(elem, "published")
        else: continue
        rows.append({"title": _ct(elem, "title"), "key": _h12(link or ident), "ts": _dt(stamp)})
    return rows

def headline_obs(text: str, group: str, matcher: Matcher, now: datetime, max_age_days: float, drops: Counter[str], strip_publisher: bool) -> list[tuple[str, str, int, str]]:
    out = []
    for r in parse_feed(text):
        if (ts := r["ts"]) is None: drops["NO_TIME"] += 1
        elif now - ts > timedelta(days=max_age_days): drops["OLD_ITEM"] += 1
        else:
            ciks = matcher.find(r["title"].rsplit(" - ", 1)[0] if strip_publisher else r["title"]); drops["NO_COMPANY"] += 0 if ciks else 1
            out.extend((group, r["key"], cik, oc._iso(min(ts, now))) for cik in sorted(ciks))
    return out

def serenity_obs(path: Path, now: datetime, matcher: Matcher, cfg: dict[str, Any], drops: Counter[str]) -> list[tuple[str, str, int, str]] | None:
    import serenity_signals as ss
    if not path.is_file() or path.stat().st_size > cfg["serenity"]["max_bytes"]: return None
    posts, out = json.loads(path.read_text(encoding="utf-8")).get("posts", []), []
    for post in posts if isinstance(posts, list) else []:
        stamp = ss.parse_time(post.get("createdAtISO")) if isinstance(post, dict) else None
        if stamp is None or stamp > now or now - stamp > timedelta(days=cfg["window_days"]) or ss.source_kind(post) == "REPOST": continue
        out.extend((cfg["serenity"]["group"], _h12(ss.post_key(post)), cik, oc._iso(stamp)) for cik in sorted(matcher.find(str(post.get("text") or ""), names=False)))
    return out

def merge_heat(hdir: Path, today: date, window_days: int, new: list[tuple[str, str, int, str]]) -> dict[str, str]:
    hdir.mkdir(parents=True, exist_ok=True); first, held, mine = today - timedelta(days=window_days - 1), {}, {}
    for item in sorted(hdir.iterdir()):
        if not _DAY.fullmatch(item.name) or not item.is_file(): continue
        try:
            if date.fromisoformat(item.stem) < first: item.unlink(); continue
            items = json.loads(item.read_text(encoding="utf-8"))["items"]
        except (OSError, ValueError, KeyError): continue
        held.update(items)
        if item.stem == today.isoformat(): mine = dict(items)
    for g, i, c, ts in new:
        if (k := f"{g}|{i}|{c}") not in held: held[k] = mine[k] = ts
    oc.atomic_write_json(hdir / f"{today.isoformat()}.json", {"schema": SCHEMA, "day": today.isoformat(), "items": mine})
    return held

def heat_rows(items: dict[str, str], cap: int) -> tuple[list[dict[str, Any]], int]:
    by_cik: dict[int, dict[str, Any]] = {}
    for key, ts in items.items():
        g, _, c = key.split("|"); r = by_cik.setdefault(int(c), {"cik": int(c), "mentions": 0, "sources": set(), "first_seen": ts, "last_seen": ts})
        r["mentions"] += 1; r["sources"].add(g); r["first_seen"], r["last_seen"] = min(r["first_seen"], ts), max(r["last_seen"], ts)
    rows = [{**r, "eight_k": "sec_8k" in r["sources"], "sources": sorted(r["sources"]), "n_sources": len(r["sources"]), "gate_ok": ("sec_8k" in r["sources"]) or len(r["sources"]) >= 2} for r in by_cik.values()]
    rows.sort(key=lambda r: (not r["gate_ok"], -r["n_sources"], -r["mentions"], r["cik"]))
    return rows[:cap], max(0, len(rows) - cap)

def http_fetcher(hosts: frozenset[str], user_agent: str) -> Callable[[str], bytes]:
    raw_get = cp.make_https_getter(allowed_hosts=hosts, headers={"User-Agent": user_agent, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/plain;q=0.5"}, timeout=20.0, max_bytes=MAX_FEED_BYTES, allow_redirects=True, no_proxy=False, err="RADAR_URL_REFUSED", exc_cls=ValueError)
    def fetch(url: str) -> bytes:
        try: return raw_get(url)
        except ValueError as e: raise ValueError("RADAR_PAYLOAD_TOO_LARGE" if str(e) == "PAYLOAD_TOO_LARGE" else str(e)) from None
    return fetch

def sec_fetcher() -> Callable[[str], bytes]:
    plain = oc.sec_http_fetcher(); from sec_contact_headers import sec_identity_headers
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl): raise ValueError("SEC_REDIRECT_REFUSED")
    opener = urllib.request.build_opener(NoRedirect)
    def fetch(url: str) -> bytes:
        p = urllib.parse.urlparse(url)
        if p.scheme != "https" or p.hostname != "www.sec.gov" or p.port not in (None, 443) or p.username or p.password or p.fragment: raise ValueError("SEC_URL_REFUSED")
        if not p.query: return plain(url)
        if p.path != "/cgi-bin/browse-edgar" or urllib.parse.parse_qs(p.query).get("action") != ["getcurrent"]: raise ValueError("SEC_URL_REFUSED")
        with opener.open(urllib.request.Request(url, headers=sec_identity_headers()), timeout=30) as resp:
            return cp.read_bounded_stream(resp, MAX_FEED_BYTES, err="SEC_PAYLOAD_TOO_LARGE", exc_cls=ValueError)
    return fetch

def candidate_symbols(runtime: Path) -> list[str]:
    import active_pool
    return sorted({s for s in active_pool.symbols(Path(runtime)) if "." not in s})

def collect(root: Path, now: datetime, *, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, fetch: Callable[[str], bytes] | None = None, sec_fetch: Callable[[str], bytes] | None = None, max_rps: float = oc.DEFAULT_SEC_RPS, limit: int | None = None, tickers_file: Path | None = None, candidates: list[str] | None = None, config: dict[str, Any] | None = None) -> dict[str, Any]:
    runtime, cfg = Path(root).resolve(), config or load_config(Path(root).resolve())
    if not force and oc.load_fresh_cache(runtime, "news_radar", now, max_age_hours=cfg["refresh_hours"]) is not None: return {"collector": "news_radar", "status": "SKIPPED_FRESH"}
    base = oc._assert_inside(runtime, runtime / "data" / "cache" / "news_radar"); http_dir = base / "http"
    prev = oc.load_fresh_cache(runtime, "news_radar", now, ignore_age=True)
    breakers = dict((prev["payload"].get("breakers") or {}) if prev and isinstance(prev.get("payload"), dict) else {})
    started, drops, summary, obs, rate, sec = clock_fn(), Counter(), {}, [], oc.SecRateLimiter(max_rps=max_rps), sec_fetch
    cap = lambda n: n if limit is None else min(n, limit)
    out_of_time = lambda: (deadline is not None and clock_fn() >= deadline) or clock_fn() - started > cfg["max_seconds"]
    def sec_get(url: str) -> bytes:
        nonlocal sec; sec = sec or sec_fetcher(); rate.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=oc.SEC_LOCK_WAIT_SECONDS): return sec(url)
    web = fetch or http_fetcher(frozenset(urllib.parse.urlparse(u).hostname for f in cfg["rss"]["feeds"].values() for u in (f.get("urls") or [f.get("url", "")]) if u), cfg["user_agent"])
    last_at: dict[str, float] = {}
    def paced(url: str) -> bytes:
        h = urllib.parse.urlparse(url).hostname or ""
        if (w := cfg["rss"]["min_interval_seconds"] - (clock_fn() - last_at.get(h, -1e9))) > 0: sleep_fn(w)
        last_at[h] = clock_fn(); return web(url)

    def run_group(key: str, urls: list[tuple[str, float]], get: Callable[[str], bytes], parse: Callable[[str], list], bound: int) -> None:
        st = breakers.setdefault(key, {})
        if breaker_open(st, now): summary[key] = {"status": "BREAKER_OPEN", "until": st["open_until"]}; return
        s = summary[key] = {"status": "OK", "requests": 0, "cache": 0, "fail": 0, "ok": 0, "items": 0}; consec, err_name = 0, None
        for url, ttl in urls:
            if out_of_time(): s["reason"] = "DEADLINE"; break
            try:
                hit = cache_read(http_dir, url, ttl, now)
                if hit is not None and isinstance(hit.get("obs"), list): found, how = [tuple(o) for o in hit["obs"]], "cache"
                else:
                    if s["requests"] >= bound: raise _Bound()
                    s["requests"] += 1; found, how = parse(get(url).decode("utf-8", "replace")), "net"; cache_write(http_dir, url, now, {"obs": found})
            except _Bound: s["reason"] = "BOUND"; break
            except sec_lock.SecLockBusy: s["reason"], s["requests"] = "SEC_BUSY", s["requests"] - 1; break
            except Exception as err:
                s["fail"], consec, err_name = s["fail"] + 1, consec + 1, type(err).__name__
                if consec >= cfg["breaker"]["fail_threshold"]: s["reason"] = "RUN_FAIL_LIMIT"; break
                continue
            s["cache" if how == "cache" else "ok"] += 1; consec = 0; s["items"] += len(found); obs.extend(found)
        if s["ok"] + s["fail"]: breaker_record(st, s["ok"] > 0, now, cfg, err_name)
        s["status"] = "FAILED" if s["fail"] and not (s["ok"] or s["cache"]) else "PARTIAL" if s["fail"] else "OK"
        if err_name: s["error"] = err_name

    lines = Path(tickers_file) if tickers_file else oc.companyfacts_cache_dir(runtime) / "company_tickers_exchange.json"
    try:
        if not lines.is_file() or not 0 <= (now - datetime.fromtimestamp(lines.stat().st_mtime, timezone.utc)).total_seconds() < 24 * 3600:
            raw = sec_get(oc.SEC_TICKERS_EXCHANGE_URL); oc.parse_sec_universe(raw); oc.atomic_write_bytes(lines, raw)
    except Exception: pass
    try: matcher = Matcher(oc.parse_sec_universe(lines.read_bytes()), cfg) if lines.is_file() else None
    except (OSError, ValueError, KeyError): matcher = None
    sec_cfg, budget = cfg["sec"], cfg["sec"]["requests_per_run"]
    for key, feed in sec_cfg["feeds"].items():
        if not feed["enabled"]: summary[key] = {"status": "OFF", "reason": "DISABLED"}; continue
        urls = [(SEC_FEED_URL.format(type=urllib.parse.quote(t), start=i * sec_cfg["feed_count"], count=sec_cfg["feed_count"]), feed["ttl_hours"]) for t in feed["types"] for i in range(feed["pages"])]
        run_group(key, urls, sec_get, lambda b, k=key, f=feed: parse_sec_atom(b, k, f["roles"], now, drops), min(budget, cap(len(urls))))
        budget = max(0, budget - summary[key].get("requests", 0))
    robots, ua = {}, cfg["user_agent"]
    def robots_ok(url: str) -> bool:
        host = urllib.parse.urlparse(url).hostname or ""
        if host not in robots:
            def rget(u: str) -> bytes:
                try: return paced(u)
                except urllib.error.HTTPError as err:
                    if err.code in (401, 403): return b"User-agent: *\nDisallow: /\n"
                    if 400 <= err.code < 500: return b""
                    raise
            robots[host] = cached_robots(http_dir, f"https://{host}/robots.txt", cfg["rss"]["robots_ttl_hours"], now, rget)
        return robots_allows(robots[host], ua, url)
    symbols = candidates if candidates is not None else candidate_symbols(runtime)
    if matcher is not None: matcher.trusted = {c for c in map(matcher.cik_of, symbols) if c is not None}
    for key, feed in cfg["rss"]["feeds"].items():
        if not feed["enabled"]: summary[key] = {"status": "OFF", "reason": "DISABLED"}; continue
        if matcher is None: summary[key] = {"status": "OFF", "reason": "NO_TICKER_MAP"}; continue
        if breaker_open(breakers.get(key, {}), now): summary[key] = {"status": "BREAKER_OPEN", "until": breakers[key]["open_until"]}; continue
        if out_of_time(): summary[key] = {"status": "OFF", "reason": "DEADLINE"}; continue
        urls = ([(feed["url"].format(q=urllib.parse.quote_plus(q + " when:2d")), feed["ttl_hours"]) for q in feed["queries"].values()] + [(feed["url"].format(q=urllib.parse.quote_plus(f'"{s}" stock when:2d')), feed["candidate_ttl_hours"]) for s in symbols]) if feed["kind"] == "google_query" else ([(feed["url"].format(s=urllib.parse.quote(s)), feed["ttl_hours"]) for s in symbols] if feed["kind"] == "symbol" else [(u, feed["ttl_hours"]) for u in feed["urls"]])
        try: allowed = [(u, t) for u, t in urls if robots_ok(u)]
        except Exception as err: summary[key] = {"status": "OFF", "reason": "ROBOTS_UNREADABLE", "error": type(err).__name__}; continue
        if not allowed: summary[key] = {"status": "OFF", "reason": "ROBOTS_DISALLOWED"}; continue
        run_group(key, allowed, paced, lambda b, k=key, f=feed: headline_obs(b, f["group"], matcher, now, cfg["item_max_age_days"], drops, k == "google_news"), cap(feed["requests_per_run"]))
        if len(allowed) < len(urls): summary[key]["robots_disallowed"] = len(urls) - len(allowed)
    if cfg["serenity"]["enabled"] and matcher is not None:
        found = serenity_obs(runtime / cfg["serenity"]["archive"], now, matcher, cfg, drops); summary["serenity"] = {"status": "OFF", "reason": "ARCHIVE_ABSENT"} if found is None else {"status": "OK", "items": len(found)}; obs.extend(found or [])
    elif cfg["serenity"]["enabled"]: summary["serenity"] = {"status": "OFF", "reason": "NO_TICKER_MAP"}
    if matcher is not None: drops.update(matcher.drops)
    for old in (http_dir.glob("*.json") if http_dir.is_dir() else ()):
        if now.timestamp() - old.stat().st_mtime > 2 * 86400: old.unlink()
    rows, trunc = heat_rows(merge_heat(base / "heat", now.date(), cfg["window_days"], obs), cfg["heat_rows_max"])
    payload = {"schema": SCHEMA, "asof": oc._iso(now), "window_days": cfg["window_days"], "heat": rows, "heat_truncated": trunc, "sources": summary, "breakers": {k: v for k, v in breakers.items() if v}, "dropped_per_document": dict(sorted(drops.items()))}
    oc.write_stamped_cache(runtime, "news_radar", payload, now=now, max_age_hours=oc.COLLECTOR_SPECS["news_radar"]["max_age_hours"])
    live = [v for v in summary.values() if v["status"] in ("OK", "PARTIAL")]
    return {"collector": "news_radar", "status": "OK" if live else "DEGRADED", "heat_rows": len(rows), "gate_ok": sum(r["gate_ok"] for r in rows), "new_observations": len(obs), "requests": sum(v.get("requests", 0) for v in summary.values()), "sources": {k: v["status"] + (":" + v["reason"] if v.get("reason") else "") for k, v in summary.items()}, "dropped_per_document": dict(sorted(drops.items()))}

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the news radar once.")
    ap.add_argument("--runtime-root", type=Path, required=True); ap.add_argument("--limit", type=int, default=None); ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv); print(json.dumps(collect(args.runtime_root, oc._utc_now(), force=args.force, limit=args.limit), sort_keys=True, separators=(",", ":"))); return 0

if __name__ == "__main__": raise SystemExit(main())
