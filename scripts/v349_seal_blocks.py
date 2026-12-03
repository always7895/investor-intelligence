#!/usr/bin/env python3
"""v3.4.9: per-company deep-card block `dc` (T12) and the Top20 row badges `bd`, sealed inside the existing company / Top20 view-model blobs (no new blob).

Every field names its own source (a date and, for SEC documents, a path under https://www.sec.gov/Archives/edgar/data/); a source that is
missing or stale gives no key, never a guess. The v3.4.8 Worker ignores unknown keys (cloud/test/v349-payload-contract.test.ts proves it both
ways), and every function returns {} instead of raising: the SEC core seal never depends on this block.

dc keys: ly [layer id, name_zh] | f13 [period, action, shares change fraction | None, value USD] | ev [[date, headline, path|None, reviewed 0/1]] (max 2)
| ca [kind, status, expected close|None, counterpart, path|None] | ma [[form, filed, path]] | atm {sh, p, q, ab} | on [[filed, sentence, amount|None, customer|None, path]]
| k8 [[filed, 8-K item code of config/v352-8k-items-v1.json, path]] (v3.5.2, max 3) | hm [last seen day, mentions, source groups, 8-K 0/1] (v3.5.2: the news radar's gated heat, counts and dates only, never a headline).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

EVENTS_MAX_AGE = timedelta(days=7)
EVENTS_PER_NAME = 2
_EDGAR = re.compile(r"^https://www\.sec\.gov/Archives/edgar/data/0*(\d{1,10})/(\d{18})/([A-Za-z0-9_.-]+)$")


def edgar_path(url: Any) -> str | None:
    """'cik/accession18/document' of an EDGAR document URL, or None for anything else (the Worker rebuilds the https://www.sec.gov/Archives/edgar/data/ link)."""
    m = _EDGAR.match(url) if isinstance(url, str) else None
    return f"{m[1]}/{m[2]}/{m[3]}" if m else None


def _load(path: Path) -> Any:
    return json.loads(path.read_bytes().decode("utf-8"))


def layers(root: Path, now: datetime | None = None) -> dict[str, list[str]]:
    """{SYMBOL: [layer id, layer name_zh]} of the reviewed bottleneck layers."""
    import active_pool
    doc = active_pool.layers_doc(root)
    return {str(c["symbol"]).upper(): [str(lay["id"]), str(lay["name_zh"])[:24]] for lay in doc["layers"] for c in lay["capturers"]}


def f13(root: Path, now: datetime, path: Path | None = None) -> dict[str, list[Any]]:
    """{TICKER: [period, action, shares change fraction, long + call value USD]} from the complete, non-stale T10 13F cache (a lead, not a company fact)."""
    import leopold_positions as lp
    doc = _load(path or root / "data" / "cache" / "leopold_13f_t10_latest.json")
    if doc.get("refresh_status") != "COMPLETE" or lp.stale_quarter(doc["filing"]["period"], now)["status"] == "STALE_QUARTER":
        return {}
    out: dict[str, list[Any]] = {}
    for row in [p["qoq"] for p in doc["positions"] if p.get("qoq")] + list(doc["exits"]):
        if row.get("ticker") and row.get("action"):
            try:   # one malformed row loses only itself; a NEW position has no prior shares, so its change is None
                value = row["value_after_usd"] + row.get("call_after_usd", 0) if row["action"] != "EXIT" else row["value_before_usd"] + row.get("call_before_usd", 0)
                pct = row.get("shares_change_pct")
                out[str(row["ticker"]).upper()] = [doc["filing"]["period"], str(row["action"]), None if pct is None else round(float(pct), 4), round(float(value))]
            except (KeyError, TypeError, ValueError):
                continue
    return out


def events(root: Path, now: datetime, path: Path | None = None) -> dict[str, list[list[Any]]]:
    """{SYMBOL: [[published_on, headline_zh, edgar path | None, reviewed], ...]} newest first from the fresh public-event cache."""
    doc = _load(path or root / "data" / "cache" / "public_event_research_latest.json")
    stamp = datetime.strptime(doc["retrieved_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    if not timedelta(minutes=-5) <= now - stamp <= EVENTS_MAX_AGE:
        return {}
    out: dict[str, list[list[Any]]] = {}
    for e in sorted(doc["events"], key=lambda e: str(e["published_on"]), reverse=True):
        rows = out.setdefault(str(e["symbol"]).upper(), [])
        if len(rows) < EVENTS_PER_NAME and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e["published_on"])):
            rows.append([e["published_on"], str(e["headline_zh"])[:40], edgar_path(e.get("source_url")), 1 if e.get("status") == "PRIMARY_REVIEWED" else 0])
    return out


def actions(root: Path, now: datetime) -> dict[str, list[Any]]:
    """{SYMBOL: [kind, status, expected close | None, counterpart symbol, edgar path | None]} of the reviewed corporate-action registry (public_notes: both parties)."""
    import corporate_actions as ca
    notes = ca.public_notes(ca.load_actions(root / "config" / "corporate-actions-v1.json", today=now.date()), asof=now.date())
    out: dict[str, list[Any]] = {}
    for symbol, n in notes.items():
        peer = n.get("acquirer_symbol") or n.get("related_symbol")   # merger note, else distribution note
        other = peer if symbol == n["target_symbol"] else n["target_symbol"]
        out[symbol.upper()] = [str(n["kind"]), str(n["status"]), n.get("expected_close") or n.get("distribution_date"), str(other), edgar_path(n.get("source_url"))]
    return out


OPTION_SHARD_KEYS = ("v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2")
SUFFIX_JURISDICTION = {"T": "JP", "KS": "KR", "KQ": "KR", "TW": "TW", "TWO": "TW", "ST": "SE", "PA": "EU", "DE": "DE", "TO": "CA", "L": "UK", "HK": "HK", "AS": "EU", "BR": "EU", "MI": "EU"}
NO_ROW_REASON = "本輪封存資料未收錄此股期權"


def _cycle(row: Any) -> list[Any]:
    """['ok', expiry, dte, iv | None, delta | None, delta basis | None] of the BALANCED suggestion of one sealed cycle (else the first), or ['no', reason]."""
    if not isinstance(row, dict) or "unavailable" in row:
        return ["no", str((row or {}).get("unavailable") or NO_ROW_REASON)[:40]]
    pick = next((x for x in row.get("suggestions") or [] if x.get("role") == "BALANCED"), None) or next(iter(row.get("suggestions") or []), None)
    if pick is None:
        return ["no", "本輪沒有符合條件的履約價"]
    num = lambda v, n: round(float(v), n) if isinstance(v, (int, float)) and not isinstance(v, bool) else None   # noqa: E731
    return ["ok", str(row["expiry"]), int(row["dte"]), num(pick.get("iv"), 4), num(pick.get("delta"), 3), pick.get("delta_basis")]


def rights_reason(root: Path, jurisdiction: str, sealed_reason: str | None) -> list[Any]:
    """[jurisdiction, provider id | None, rights status, sealed read failure | None] from the options provider rights matrix: the enabled provider of the market,
    else the first listed one, else NO_PROVIDER. The service never crawls a provider whose status does not allow it."""
    doc = _load(root / "config" / "public-options-provider-candidates.json")
    rows = [p for p in doc["providers"] if jurisdiction in p["jurisdictions"]]
    pick = next((p for p in rows if p.get("runtime_enabled")), None) or next(iter(rows), None)
    return [jurisdiction, pick["id"] if pick else None, pick["rights_status"] if pick else "NO_PROVIDER", sealed_reason]


def _adr_cycles(root: Path, ticker: str, rows: dict[str, Any]) -> dict[str, Any] | None:
    """v3.5.8 U1: the sealed option cycles of a non-US name's US ADR (config/option-adr-map-v1.json), only when a BALANCED suggestion has a valid bid (> 0) and open interest >= 100; else None (the caller shows the HV30 range)."""
    try:
        adr = str(_load(root / "config" / "option-adr-map-v1.json")["listings"][ticker]["adr"]).upper()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    cycles = rows.get(adr) if isinstance(rows.get(adr), dict) else {}
    out: dict[str, Any] = {}
    for key, period in (("w", "weekly"), ("m", "monthly")):
        row = cycles.get(period)
        pick = next((x for x in (row or {}).get("suggestions") or [] if x.get("role") == "BALANCED"), None) if isinstance(row, dict) else None
        if pick and isinstance(pick.get("bid"), (int, float)) and pick["bid"] > 0 and isinstance(pick.get("oi"), (int, float)) and pick["oi"] >= 100:
            out[key] = _cycle(row)
    return {**out, "a": adr} if out else None


def options(root: Path, option_bodies: dict[str, str] | None, tickers: list[str], hv: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """{TICKER: {"w": cycle, "m": cycle}} for a US name (weekly and monthly, IV and delta with the existing model label, or the sealed reason it has none) and
    {"r": rights reason} for a non-US name (no crawler is added). Built from the option bodies the same seal already carries.
    v3.5.8 U1 (`hv` given, {ticker: v358_u4.hv_blocks row}): a weekly cycle with no quote shows the nearest monthly one ("nm", same fields as "ok"), else the HV30 7-day +-1 sigma range ("hv");
    a monthly cycle with no quote shows the HV30 30-day range. A non-US name keeps its rights reason and adds the sealed ADR cycles ("a" = the ADR, "ok" cycles) when the ADR chain passes
    (valid bid, open interest >= 100), else the HV30 ranges (any currency)."""
    import v358_u4
    rows: dict[str, Any] = {}
    for key in OPTION_SHARD_KEYS:
        body = (option_bodies or {}).get(key)
        if isinstance(body, str) and body:
            for t, cycles in (json.loads(body).get("options") or {}).items():
                rows.setdefault(str(t).upper(), cycles)
    out: dict[str, dict[str, Any]] = {}
    for t in (x.upper() for x in tickers):
        suffix = t.rsplit(".", 1)[1] if "." in t else ""
        cycles = rows.get(t) if isinstance(rows.get(t), dict) else {}
        block = (hv or {}).get(t)
        if suffix in SUFFIX_JURISDICTION:
            sealed = next((c["unavailable"] for c in cycles.values() if isinstance(c, dict) and "unavailable" in c), None)
            out[t] = {"r": rights_reason(root, SUFFIX_JURISDICTION[suffix], str(sealed)[:40] if sealed else None)}
            if hv is not None:
                got = _adr_cycles(root, t, rows) or {}
                w, m = got.get("w") or v358_u4.hv_cycle(block, v358_u4.WEEKLY_HORIZON), got.get("m") or v358_u4.hv_cycle(block, v358_u4.MONTHLY_HORIZON)
                out[t].update({k: v for k, v in (("w", w), ("m", m), ("a", got.get("a"))) if v})
        else:
            w, m = _cycle(cycles.get("weekly")), _cycle(cycles.get("monthly"))
            if hv is not None:
                if w[0] == "no":
                    w = ["nm", *m[1:]] if m[0] == "ok" else v358_u4.hv_cycle(block, v358_u4.WEEKLY_HORIZON) or w
                if m[0] == "no":
                    m = v358_u4.hv_cycle(block, v358_u4.MONTHLY_HORIZON) or m
            out[t] = {"w": w, "m": m}
            if hv is not None and w[0] == "nm" and (hc := v358_u4.hv_cycle(block, v358_u4.WEEKLY_HORIZON)):
                out[t]["v"] = hc   # the weekly slot shows the nearest monthly quote; the standalone option card still needs the 7-day HV30 range
            if block and any(c[0] in ("ok", "nm") and c[3] is None for c in (w, m)):
                out[t]["h"] = block["hv"]   # a cycle with no quoted IV (its Delta is the historical-volatility model): the card prints HV30 beside it
    return out


def deep_cards(root: Path, now: datetime, tickers: list[str], market_caps: dict[str, float] | None = None, option_bodies: dict[str, str] | None = None, hv: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """{TICKER: dc} for the given tickers; a source that cannot be read leaves its key out (named nowhere, claimed nowhere). Never raises.
    `market_caps` (sealed T05 quotes, USD) only sizes an ATM against the market cap; `option_bodies` (the sealed option shards) give the option summary `op`."""
    sources: list[tuple[str, Any]] = [("ly", layers), ("f13", f13), ("ev", events), ("ca", actions)]
    sources += _filing_sources()
    sources.append(("op", lambda r, n: options(r, option_bodies, tickers, hv) if option_bodies else {}))
    parts: dict[str, dict[str, Any]] = {}
    for key, fn in sources:
        try:
            parts[key] = fn(root, now)
        except Exception:
            parts[key] = {}
    out: dict[str, dict[str, Any]] = {}
    for t in tickers:
        t = t.upper()
        dc = {k: parts[k][t] for k, _ in sources if parts.get(k, {}).get(t)}
        if dc.get("atm"):
            try:
                reason = atm_reason(dc["atm"], (market_caps or {}).get(t))
            except Exception:
                reason = None
            if reason:
                dc["atm"] = {**dc["atm"], "ab": reason}
        if dc:
            out[t] = dc
    return out


RECORD_MAX_AGE_DAYS = 4   # a company record older than this is not sealed (the job refreshes daily; the cache itself may be up to 72 h old)


def filing_records(root: Path, now: datetime) -> dict[str, dict[str, Any]]:
    """{SYMBOL: record} of the fresh `sec_filings` job cache (merger forms, shelf and ATM, order announcements); {} without a fresh cache."""
    import v345_collect as offslot
    doc = offslot.load_fresh_cache(root, "sec_filings", now)
    records = ((doc or {}).get("payload") or {}).get("records") or {}
    return {str(sym).upper(): r for sym, r in records.items()
            if isinstance(r, dict) and r.get("u") and 0 <= (now.date() - date.fromisoformat(r["u"])).days <= RECORD_MAX_AGE_DAYS}


def atm_reason(atm: dict[str, Any], market_cap: float | None) -> list[Any] | None:
    """[flag, percent of market cap | None] when the name has an ATM (an ATM prospectus or a disclosed ATM sale): the thesis_phase entry-block reason.
    ATM_BLOCK (program >= 50 % of the market cap) and ATM_OVERHANG (>= 5 %) use the project thresholds; ATM_CAPACITY_UNKNOWN says the size or the market cap is missing
    (shown, never read as safe). No remaining-balance figure is computed."""
    import serenity_data_t09a as t09a
    p = atm.get("p")
    if not ((p and p[2]) or atm.get("q")):
        return None
    got = t09a.dilution_flags([{"atm": True, "capacity_usd": p[3] if p and p[2] else None}], market_cap, None)
    flag = next((f for f in got["flags"] if f.startswith("ATM")), None)
    return [flag, got["atm_pct_of_market_cap"]] if flag else None


def _from_records(key: str):
    return lambda root, now: {sym: r[key] for sym, r in filing_records(root, now).items() if r.get(key)}


HEAT_MAX_AGE = timedelta(days=7)


def radar_heat(root: Path, now: datetime) -> dict[str, list[Any]]:
    """{SYMBOL: [last seen day, mentions, source groups, 8-K 0/1]} of the fresh news_radar cache rows that pass the gate (>= 2 independent source groups or an 8-K).
    Counts and dates only: the radar never keeps a headline, and nothing but these four numbers is sealed. {} without a fresh cache."""
    import v345_collect as offslot
    doc = offslot.load_fresh_cache(root, "news_radar", now)
    heat = ((doc or {}).get("payload") or {}).get("heat") or []
    if not heat:
        return {}
    base = offslot.companyfacts_cache_dir(root)
    sym_of: dict[int, str] = {}
    for e in offslot.parse_sec_universe((base / "company_tickers.json").read_bytes()):
        if e.get("tickers"):
            sym_of.setdefault(int(e["cik"]), str(e["tickers"][0]).upper())
    out: dict[str, list[Any]] = {}
    for r in heat:
        try:   # one malformed row loses only itself
            sym = sym_of.get(int(r.get("cik", -1)))
            seen = str(r.get("last_seen") or "")[:10]
            if sym and r.get("gate_ok") is True and re.fullmatch(r"\d{4}-\d{2}-\d{2}", seen) and 0 <= (now.date() - date.fromisoformat(seen)).days <= HEAT_MAX_AGE.days:
                out[sym] = [seen, int(r["mentions"]), int(r["n_sources"]), 1 if r.get("eight_k") else 0]
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return out


def _filing_sources() -> list[tuple[str, Any]]:
    return [("ma", _from_records("ma")), ("atm", _from_records("atm")), ("on", _from_records("on")), ("k8", _from_records("k8")), ("hm", radar_heat)]


def badges(dc: dict[str, Any] | None) -> list[str]:
    """Top20 row markers of one dc, in a fixed order: 13F / ATM (an ATM prospectus or a disclosed ATM sale; a shelf alone is none) / MA (a merger filing or a
    registered deal) / ORD (order news). The marker only says that a sourced line exists on the company card."""
    dc = dc or {}
    atm = dc.get("atm") or {}
    flags = (("13F", bool(dc.get("f13"))), ("ATM", bool((atm.get("p") or [0, 0, 0])[2] or atm.get("q"))), ("MA", bool(dc.get("ma") or dc.get("ca"))), ("ORD", bool(dc.get("on"))))
    return [code for code, on in flags if on]
