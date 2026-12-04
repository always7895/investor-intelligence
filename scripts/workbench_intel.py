#!/usr/bin/env python3
"""v4.0 Owner Workbench intel: tiered free evidence collector, normalizer and anti-pump synthesizer (config/workbench-intel-sources-v1.json).

Tier 1 official (SEC, MOPS, EDINET / TDnet, DART, HKEXnews), Tier 2 issuer / counterparty (wires, IR RSS, customer filings, regulators), Tier 3 public
social / web (Reddit, Hacker News, Substack, Google News, Serenity archive). Every fetch passes an allowed-host check, robots.txt, per-host pacing and a
circuit breaker; no paid API, no login. A Tier-2/3 number fills a missing Tier-1 figure only as a wide-band, unconfirmed estimate backed by >= 2
independent source families, and no Tier-2/3 signal ever clears a Tier-1 veto (NEVER_OVERRIDE_TIER1_VETO).
"""
from __future__ import annotations

import json, re, sys, time
import xml.etree.ElementTree as ET, xml.parsers.expat as expat
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import quote, urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import core_primitives as cp  # noqa: E402

ROOT = SCRIPT_DIR.parent
CONFIG = ROOT / "config" / "workbench-intel-sources-v1.json"
TIERS = {"official": 1, "issuer_counterparty": 2, "public_social_web": 3}
NEVER_OVERRIDE_TIER1_VETO = True
_CASHTAG = re.compile(r"(?<![\w$])\$[A-Za-z][A-Za-z0-9.]{0,6}\b")
_PUMP = re.compile(r"to the moon|\U0001F680|\b\d{2,}x\b|short squeeze|guaranteed|can'?t lose|load up|easy money|not financial advice", re.I)
_DIR = re.compile(r"(?<![a-z])(rais(?:e|es|ed|ing)|increas(?:e|es|ed|ing)|grow(?:s|ing|th)?|grew|expand(?:s|ed|ing)?|beat(?:s|ing)?|accelerat(?:e|es|ed|ing)"
                  r"|doubl(?:e|es|ed|ing)|tripl(?:e|es|ed|ing)|record(?:s|ed)?|sold out|shortages?|cut(?:s|ting)?|lower(?:s|ed|ing)?|reduc(?:e|es|ed|ing|tion)"
                  r"|declin(?:e|es|ed|ing)|miss(?:es|ed|ing)?|delay(?:s|ed|ing)?|slow(?:s|ed|ing|down)?|cancel(?:s|led|ed|ling|ing)?)(?![a-z-])", re.I)   # whole words: no cutting-edge, mission, recording
_NEG = re.compile(r"cut|lower|reduc|declin|miss|delay|slow|cancel", re.I)
_MAG = re.compile(r"(-?\d+(?:\.\d+)?)\s*(%|percent|bps)|\$\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion|bn)?", re.I)
_WHEN = re.compile(r"(?<!\w)(?:Q[1-4]\s?(?:FY)?\s?'?\d{2,4}|[12]H\s?\d{2,4}|H[12]\s?\d{2,4}|FY\s?'?\d{2,4}|20[2-4]\d|next\s+(?:quarter|year|\d+\s+months)"
                   r"|this\s+(?:quarter|year)|within\s+\d+\s+(?:months|quarters|years))(?!\w)", re.I)


def load_sources(path: Path = CONFIG) -> dict[str, Any]:
    """The source policy; refused unless it says no paid API, cloud inference disabled and the Tier-1 veto firewall on."""
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    if cfg.get("paid_apis") is not False or cfg.get("cloud_inference") != "DISABLED" or cfg.get("never_override_tier1_veto") is not True:
        raise ValueError("WORKBENCH_INTEL_POLICY_INVALID")
    for sid, s in cfg["sources"].items():
        if s.get("tier") not in TIERS or s.get("paid") or not s.get("family"): raise ValueError(f"WORKBENCH_SOURCE_INVALID:{sid}")
    return cfg


def build_url(cfg: Mapping[str, Any], sid: str, **params: Any) -> str:
    """Template + URL-quoted params; a whole-URL template such as {ir_rss_url} keeps its :/?#&=+% and must itself pass the https check."""
    src = cfg["sources"][sid]; tpl = src["url"]; full = tpl.startswith("{")
    for v in params.values() if full else (): cp.check_https_url(str(v), err="WORKBENCH_URL_REFUSED")   # the raw URL, before any quoting
    url = tpl.format(**{k: quote(str(v), safe=":/?#&=+%" if full else "") for k, v in params.items()})
    if src.get("kind") != "local_archive": cp.check_https_url(url, err="WORKBENCH_URL_REFUSED")
    return url


def _https(url: Any) -> bool:
    try: cp.check_https_url(str(url or "")); return True
    except ValueError: return False


def robots_allows(body: str, user_agent: str, url: str) -> bool:
    import v352_news_radar as radar   # one robots.txt matcher for the whole repository
    return radar.robots_allows(body, user_agent, url)


class Collector:
    """Fetch gate around the caller's HTTPS getter get(url) -> bytes: allowed host, robots.txt (cached per host), per-host pacing, circuit breaker."""
    def __init__(self, cfg: Mapping[str, Any], get: Callable[[str], bytes], *, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.cfg, self.get, self.clock, self.sleep = cfg, get, clock, sleep
        self.pace: dict[str, cp.PaceLimiter] = {}; self.robots: dict[str, str] = {}; self.fails: Counter[str] = Counter(); self.open_until: dict[str, float] = {}; self.log: Counter[str] = Counter()

    def _robots_ok(self, host: str, url: str, pacer: cp.PaceLimiter) -> bool:
        if host not in self.robots:
            pacer.wait()
            try: self.robots[host] = self.get(f"https://{host}/robots.txt").decode("utf-8", "replace")
            except Exception as exc:   # 404 / 410: no robots.txt, crawling allowed (cached); 429 / 5xx / unreachable: refused now, asked again next time
                if getattr(exc, "code", None) not in (404, 410): return False
                self.robots[host] = ""
        return robots_allows(self.robots[host], self.cfg["user_agent"], url)

    def fetch(self, sid: str, url: str) -> tuple[str, bytes | None]:
        src, host = self.cfg["sources"][sid], (urlsplit(url).hostname or "").lower()
        if not src.get("enabled", True) or src.get("kind") == "local_archive": return "DISABLED", None
        hosts = list(src.get("hosts") or []) + ([host] if src.get("host_suffix") and host.endswith(src["host_suffix"]) else [])
        cp.check_https_url(url, allowed_hosts=hosts, err="WORKBENCH_HOST_REFUSED")
        if self.open_until.get(host, float("-inf")) > self.clock(): self.log["BREAKER_OPEN"] += 1; return "BREAKER_OPEN", None
        pacer = self.pace.setdefault(host, cp.PaceLimiter(min_interval=float(src.get("min_interval_s", self.cfg["min_interval_s"])), clock_fn=self.clock, sleep_fn=self.sleep))
        if not self._robots_ok(host, url, pacer): self.log["ROBOTS_DISALLOW"] += 1; return "ROBOTS_DISALLOW", None
        pacer.wait()
        try: body = self.get(url)
        except Exception as exc:
            self.fails[host] += 1
            if self.fails[host] >= self.cfg["breaker"]["fail_threshold"]: self.open_until[host] = self.clock() + float(self.cfg["breaker"]["cooldown_s"])
            return f"FAILED:{type(exc).__name__}", None
        self.fails[host] = 0
        return "OK", body


# ------------------------------------------------------------------------------------------------ normalizers
def _ts(val: Any) -> datetime | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool): return datetime.fromtimestamp(float(val), timezone.utc)
    return cp.parse_utc_flex(val)


def _refuse_dtd(*_args: Any, **_kwargs: Any) -> None:
    raise ValueError("FEED_DTD_REFUSED")


def parse_feed(text: str) -> list[dict[str, Any]]:
    """RSS item / Atom entry rows: title, text, url, ts, author (a DTD or entity declaration outside CDATA/comments/PIs is refused, in any letter case)."""
    stripped = re.sub(r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>", "", text, flags=re.S)
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", stripped, re.I): raise ValueError("FEED_DTD_REFUSED")
    p = expat.ParserCreate()
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = p.UnparsedEntityDeclHandler = p.ExternalEntityRefHandler = _refuse_dtd
    try: p.Parse(text, True)
    except expat.ExpatError as exc: raise ET.ParseError(str(exc)) from exc
    out = []
    for e in ET.fromstring(text).iter():
        if e.tag.rsplit("}", 1)[-1] not in ("item", "entry"): continue
        kids = {c.tag.rsplit("}", 1)[-1]: c for c in reversed(list(e))}
        txt = lambda *ns: next(((kids[n].text or "").strip() for n in ns if n in kids and (kids[n].text or "").strip()), "")   # noqa: E731
        a = kids.get("author")
        out.append({"title": txt("title"), "text": re.sub(r"<[^>]+>", " ", txt("description", "summary", "content", "encoded")),
                    "url": txt("link") or (kids["link"].get("href", "") if "link" in kids else ""), "ts": cp.parse_utc_flex(txt("pubDate", "updated", "published", "date")),
                    "author": txt("creator", "author") or (a.findtext("{*}name") if a is not None else None)})
    return out


def normalize(sid: str, raw: bytes | str, cfg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Uniform items {source_id, tier, family, title, text, url, ts, author} of one fetched Reddit / HN Algolia / RSS / Atom body."""
    src = cfg["sources"][sid]; kind, text = src["kind"], raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    if kind == "reddit_json":
        rows = [{"title": d.get("title") or "", "text": d.get("selftext") or "", "url": "https://www.reddit.com" + str(d.get("permalink") or ""),
                 "ts": _ts(d.get("created_utc")), "author": d.get("author")} for c in (json.loads(text).get("data") or {}).get("children") or [] if (d := c.get("data") or {}).get("permalink")]
    elif kind == "hn_algolia":
        rows = [{"title": h.get("title") or "", "text": h.get("story_text") or h.get("comment_text") or "", "ts": _ts(h.get("created_at")), "author": h.get("author"),
                 "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"} for h in json.loads(text).get("hits") or []]
    elif kind == "feed": rows = parse_feed(text)
    else: raise ValueError(f"WORKBENCH_KIND_NOT_NORMALIZED:{kind}")
    return [{"source_id": sid, "tier": TIERS[src["tier"]], "family": src["family"], **r} for r in rows if _https(r.get("url"))]   # a non-https link is dropped


# ------------------------------------------------------------------------------------------------ anti-pump synthesis
def _entity_rx(e: str) -> re.Pattern[str]:
    """A short all-caps ticker (<= 4 letters: NOW, ON, ALL, LOW) matches case-sensitively, or as a $cashtag in any case; longer names in any case."""
    q = re.escape(e)
    if len(e) <= 4 and e.isascii() and e.isalpha() and e.isupper(): return re.compile(rf"(?<!\w)(?i:\${q})(?!\w)|(?<![\w$]){q}(?!\w)")
    return re.compile(rf"(?<!\w){q}(?!\w)", re.I)


def extract_events(item: Mapping[str, Any], entities: Iterable[str]) -> list[dict[str, Any]]:
    """Structured events: a sentence naming an entity, with a direction, a magnitude and a timeframe, from an item with a source URL; anything less is no event."""
    out, ents = [], [(e, _entity_rx(e)) for e in entities]
    for s in re.split(r"(?<=[.!?。])\s+", f"{item.get('title', '')}. {item.get('text', '')}"):
        ent = next((e for e, rx in ents if rx.search(s)), None)
        d, m, w = _DIR.search(s), _MAG.search(s), _WHEN.search(s)
        if not (ent and d and m and w and item.get("url")): continue
        val = float((m[1] or m[3]).replace(",", "")) * {"million": 1e6, "billion": 1e9, "bn": 1e9}.get((m[4] or "").lower(), 1.0)
        unit = "USD" if m[3] else ("bps" if m[2].lower() == "bps" else "%")
        direction = -1 if (_NEG.match(d[1]) or val < 0) else 1
        out.append({"entity": ent, "direction": direction, "magnitude": abs(val), "unit": unit, "timeframe": w[0], "quote": s.strip()[:240],
                    "url": item["url"], "family": item["family"], "tier": item["tier"], "author": item.get("author"), "ts": cp.utc_iso(item["ts"]) if item.get("ts") else None})
    return out


def synthesize_intel(items: Iterable[Mapping[str, Any]], entities: Iterable[str], now: datetime, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Filters (stale or undated, cashtag flood, pump language, duplicate title, repeat author of one family), recency decay 7d / 30d / 90d, tier weights."""
    spam, drops, seen, per_author, kept, ents = cfg["spam"], Counter(), set(), Counter(), [], list(entities)
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    for it in sorted(items, key=lambda i: i.get("ts") or epoch, reverse=True):
        text, age = f"{it.get('title', '')} {it.get('text', '')}", (now - it["ts"]).days if it.get("ts") else None
        weight = next((float(w) for d, w in cfg["decay"] if age is not None and 0 <= age <= d), None)
        akey, tkey = (it["family"], str(it.get("author") or "").lower()), re.sub(r"\W+", "", str(it.get("title") or "").lower())[:80]
        if weight is None: drops["STALE_OR_UNDATED"] += 1
        elif it["tier"] == 3 and len(_CASHTAG.findall(text)) >= spam["max_cashtags"]: drops["CASHTAG_FLOOD"] += 1
        elif it["tier"] == 3 and _PUMP.search(text): drops["PUMP_LANGUAGE"] += 1
        elif tkey and tkey in seen: drops["DUPLICATE_TITLE"] += 1
        elif it["tier"] > 1 and akey[1] and per_author[akey] >= spam["max_per_author"]: drops["SINGLE_AUTHOR_REPEAT"] += 1
        elif not (evs := extract_events(it, ents)): drops["NO_STRUCTURED_EVENT"] += 1
        else:
            seen.add(tkey); per_author[akey] += 1
            kept += [{**e, "weight": round(weight * float(cfg["tier_weights"][str(e["tier"])]), 4)} for e in evs]
    return {"events": kept, "families": sorted({e["family"] for e in kept}), "dropped": dict(drops), "by_tier": {str(k): v for k, v in sorted(Counter(e["tier"] for e in kept).items())}}


def estimate_missing(metric: str, tier1_value: float | None, events: Iterable[Mapping[str, Any]], cfg: Mapping[str, Any], *, keyword: str | None = None,
                     entity: str | None = None, unit: str = "%") -> dict[str, Any]:
    """Tier-1 value when present. Else an estimate only from >= min_families independent families (one vote per family, median), with verbatim
    quotes, URLs, the families and a mandatory band of +-40 % to +-80 %; always confirmed=False. TIER2_ESTIMATE needs >= min_families Tier-2 families
    of its own (and ignores Tier-3 families), otherwise the estimate is TIER3_ESTIMATE. keyword is a literal (escaped); entity filters the events' entity. Else MISSING."""
    if tier1_value is not None: return {"metric": metric, "basis": "TIER1", "value": tier1_value, "confirmed": True}
    est, kw = cfg["estimate"], re.escape(keyword) if keyword else None
    cands = [e for e in events if e.get("tier") in (2, 3) and e.get("unit") == unit and (not kw or re.search(kw, e.get("quote", ""), re.I))
             and (not entity or str(e.get("entity") or "").lower() == entity.lower())]
    fams = sorted({e["family"] for e in cands})
    if len(fams) < int(est["min_families"]):
        return {"metric": metric, "basis": "MISSING", "value": None, "confirmed": False, "corroboration_families": fams, "reason": "FEWER_THAN_2_INDEPENDENT_FAMILIES"}
    t2_cands = [e for e in cands if e.get("tier") == 2]
    t2_fams = sorted({e["family"] for e in t2_cands})
    tier2 = len(t2_fams) >= int(est["min_families"])
    if tier2: cands, fams = t2_cands, t2_fams
    signed = lambda e: -abs(float(e["magnitude"])) if (int(e.get("direction", 1)) < 0 or float(e["magnitude"]) < 0) else abs(float(e["magnitude"]))   # noqa: E731
    value = median(median(signed(e) for e in cands if e["family"] == f) for f in fams)
    band = float(est["band_tier2_pct"]) if tier2 else max(float(est["band_min_pct"]), float(est["band_tier3_pct"]) - 10.0 * (len(fams) - 2))
    band = min(max(band, 40.0), 80.0)
    return {"metric": metric, "basis": "TIER2_ESTIMATE" if tier2 else "TIER3_ESTIMATE", "value": round(value, 4), "unit": unit, "band_pct": band,
            "low": round(value - abs(value) * band / 100, 4), "high": round(value + abs(value) * band / 100, 4), "confirmed": False, "corroboration_families": fams,
            "quotes": [{"quote": e["quote"], "url": e["url"], "family": e["family"], "tier": e["tier"]} for e in cands][:6]}


def final_gate(tier1_vetoes: Iterable[str], signals: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """A Tier-1 financial / solvency / dilution veto stands: Tier-2/3 signals add cautions but every attempt to clear a veto is counted and ignored."""
    vetoes, sig = sorted(set(tier1_vetoes or ())), list(signals)
    ignored = sum(1 for s in sig if s.get("clears_veto") and int(s.get("tier") or 3) != 1)
    cautions = sum(1 for s in sig if (s.get("direction") or 0) < 0 and int(s.get("tier") or 3) > 1)
    return {"vetoed": bool(vetoes), "vetoes": vetoes, "ignored_override_attempts": ignored, "cautions": cautions, "rule": "NEVER_OVERRIDE_TIER1_VETO"}


def collect(cfg: Mapping[str, Any], collector: Collector, plan: Iterable[tuple[str, Mapping[str, Any]]], entities: Iterable[str], now: datetime) -> dict[str, Any]:
    """Fetch every (source id, url params) of the plan through the gate, normalize and synthesize; per-url status is kept, a bad body loses only itself."""
    items, status, ents = [], {}, list(entities)
    for sid, params in plan:
        try: url = build_url(cfg, sid, **params)
        except (ValueError, KeyError) as exc: status[f"{sid}:{sorted(params.items())}"] = f"URL_REFUSED:{type(exc).__name__}"; continue
        st, body = collector.fetch(sid, url); status[url] = st
        if body is not None:
            try: items += normalize(sid, body, cfg)
            except (ValueError, SyntaxError, AttributeError, TypeError) as exc: status[url] = f"PARSE_FAILED:{type(exc).__name__}"
    return {**synthesize_intel(items, ents, now, cfg), "fetch_status": status}


def _cik(v: Any) -> int | None:
    try: return int(str(v).strip()) if str(v).strip().isdigit() else None
    except ValueError: return None


def workbench_payload(root: Path, as_of: Any, out_dir: Path | None = None) -> dict[str, Any]:
    """Read-only runtime intel: news_radar heat (keyed by CIK, mapped to symbols through active_pool, deep reports, sec_universe and sec_filings),
    the Serenity public archive and exchange public_events. Only rows first seen / published on or before as_of are kept; nothing is synthesized."""
    def rd(rel: str) -> dict[str, Any]:
        d = cp.safe_read_json(Path(root) / "data" / "cache" / rel, {}, encoding="utf-8-sig")
        return (d["payload"] if isinstance(d.get("payload"), dict) else d) if isinstance(d, dict) else {}
    day = as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of)
    nr, pool, deep, su, sf = (rd(r) for r in ("news_radar/latest.json", "active_pool.json", "company_deep_reports_latest.json", "sec_universe/latest.json", "sec_filings/latest.json"))
    tier3: list[dict[str, Any]] = []
    by_symbol: dict[str, dict[str, Any]] = {}
    if isinstance(nr.get("symbols"), Mapping):   # legacy per-symbol radar shape
        tier3 = [{"symbol": str(sym).upper(), "source_tier": "TIER3_NEWS_RADAR", "claim": f"mentions={r.get('mentions', 0)} groups={','.join(r.get('groups') or ())}",
                  "confidence": "LOW" if len(r.get("groups") or ()) < 2 else "MEDIUM"} for sym, r in sorted(nr["symbols"].items())[:30] if isinstance(r, Mapping)]
    cik2sym: dict[int, str] = {}
    for c, s in [*((m.get("cik"), m.get("symbol")) for k in ("members", "global_top20") for m in pool.get(k) or () if isinstance(m, Mapping)),
                 *((r.get("cik"), t) for t, r in (deep.get("reports") or {}).items() if isinstance(r, Mapping)),
                 *((r.get("cik"), t) for t, r in (sf.get("records") or {}).items() if isinstance(r, Mapping)),
                 *((r.get("c"), r.get("t")) for r in (su.get("records") or {}).values() if isinstance(r, Mapping))]:
        if (k := _cik(c)) is not None and s: cik2sym.setdefault(k, str(s).upper())
    heat = [r for r in nr.get("heat") or () if isinstance(r, Mapping) and str(r.get("first_seen") or "")[:10] <= day and _cik(r.get("cik")) in cik2sym]
    for r in sorted(heat, key=lambda r: (-int(r.get("mentions") or 0), _cik(r["cik"]))):
        sym, src = cik2sym[_cik(r["cik"])], sorted(str(x) for x in r.get("sources") or ())
        row = {"mentions": int(r.get("mentions") or 0), "n_sources": int(r.get("n_sources") or len(src)), "sources": src, "eight_k": bool(r.get("eight_k")),
               "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"), "gate_ok": r.get("gate_ok") is True}
        by_symbol.setdefault(sym, {})["news_radar"] = row
        if row["gate_ok"] and len(tier3) < 40:
            tier3.append({"symbol": sym, "source_tier": "TIER3_NEWS_RADAR", "claim": f"news_radar mentions={row['mentions']} sources={','.join(src)} 8-K={row['eight_k']} last_seen={str(row['last_seen'])[:10]}",
                          "confidence": "LOW" if row["n_sources"] < 2 else "MEDIUM" if row["n_sources"] < 4 else "HIGH"})
    for s in rd("serenity_signals_latest.json").get("signals") or ():
        if isinstance(s, Mapping) and s.get("symbol") and str(s.get("latest_at") or "")[:10] <= day:
            sym = str(s["symbol"]).upper()
            by_symbol.setdefault(sym, {})["serenity"] = {k: s.get(k) for k in ("mentions", "bullish", "bearish", "financing_concerns", "stance", "latest_at", "latest_url")}
            if len(tier3) < 60: tier3.append({"symbol": sym, "source_tier": "TIER3_SERENITY_ARCHIVE", "claim": f"serenity mentions={s.get('mentions')} bullish={s.get('bullish')} bearish={s.get('bearish')} stance={s.get('stance')} (lead only)",
                                              "confidence": "LOW"})
    for e in rd("public_events/latest.json").get("events") or ():
        if isinstance(e, Mapping) and e.get("symbol") and str(e.get("published_on") or "") <= day:
            ev = by_symbol.setdefault(str(e["symbol"]).upper(), {}).setdefault("events", [])
            if len(ev) < 5: ev.append({k: e.get(k) for k in ("published_on", "headline_zh", "status", "source_url", "market")})
    for row in by_symbol.values():
        row["families"] = sorted({*(row.get("news_radar") or {}).get("sources", ()), *(["serenity_archive"] if "serenity" in row else []), *(["exchange_notice"] if "events" in row else [])})
    return {"available": bool(tier3 or by_symbol), "tier3": tier3, "by_symbol": by_symbol, "as_of": day}
