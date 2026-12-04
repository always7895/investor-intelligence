#!/usr/bin/env python3
"""v3.4.9: per-company deep-card block `dc` (T12) and Top20 row badges `bd`."""
from __future__ import annotations
import json, re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from core_primitives import parse_utc_iso

EVENTS_MAX_AGE, EVENTS_PER_NAME, RECORD_MAX_AGE_DAYS, HEAT_MAX_AGE = timedelta(days=7), 2, 4, timedelta(days=7)
_EDGAR = re.compile(r"^https://www\.sec\.gov/Archives/edgar/data/0*(\d{1,10})/(\d{18})/([A-Za-z0-9_.-]+)$")
OPTION_SHARD_KEYS = ("v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2")
SUFFIX_JURISDICTION = {"T": "JP", "KS": "KR", "KQ": "KR", "TW": "TW", "TWO": "TW", "ST": "SE", "PA": "EU", "DE": "DE", "TO": "CA", "L": "UK", "HK": "HK", "AS": "EU", "BR": "EU", "MI": "EU", "LS": "EU", "IR": "EU", "AX": "AU", "SW": "CH", "NS": "IN", "SI": "SG", "HE": "FI", "CO": "DK", "OL": "NO", "IC": "IS"}
NO_ROW_REASON = "本輪封存資料未收錄此股期權"
edgar_path = lambda url: f"{m[1]}/{m[2]}/{m[3]}" if isinstance(url, str) and (m := _EDGAR.match(url)) else None
_load = lambda path: json.loads(path.read_bytes().decode("utf-8"))

def layers(root: Path, now: datetime | None = None) -> dict[str, list[str]]:
    import active_pool; return {str(c["symbol"]).upper(): [str(lay["id"]), str(lay["name_zh"])[:24]] for lay in active_pool.layers_doc(root)["layers"] for c in lay["capturers"]}
def f13(root: Path, now: datetime, path: Path | None = None) -> dict[str, list[Any]]:
    import leopold_positions as lp; doc = _load(path or root / "data/cache/leopold_13f_t10_latest.json"); out: dict[str, list[Any]] = {}
    if doc.get("refresh_status") != "COMPLETE" or lp.stale_quarter(doc["filing"]["period"], now)["status"] == "STALE_QUARTER": return {}
    for row in [p["qoq"] for p in doc["positions"] if p.get("qoq")] + list(doc["exits"]):
        if row.get("ticker") and row.get("action"):
            try: out[str(row["ticker"]).upper()] = [doc["filing"]["period"], str(row["action"]), None if (pct := row.get("shares_change_pct")) is None else round(float(pct), 4), round(float(row["value_after_usd"] + row.get("call_after_usd", 0) if row["action"] != "EXIT" else row["value_before_usd"] + row.get("call_before_usd", 0)))]
            except (KeyError, TypeError, ValueError): continue
    return out
def events(root: Path, now: datetime, path: Path | None = None) -> dict[str, list[list[Any]]]:
    doc = _load(path or root / "data/cache/public_event_research_latest.json"); out: dict[str, list[list[Any]]] = {}
    if not timedelta(minutes=-5) <= now - parse_utc_iso(doc["retrieved_at"]) <= EVENTS_MAX_AGE: return {}
    for e in sorted(doc["events"], key=lambda x: str(x["published_on"]), reverse=True):
        rows = out.setdefault(str(e["symbol"]).upper(), [])
        if len(rows) < EVENTS_PER_NAME and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e["published_on"])): rows.append([e["published_on"], str(e["headline_zh"])[:40], edgar_path(e.get("source_url")), 1 if e.get("status") == "PRIMARY_REVIEWED" else 0])
    return out
def actions(root: Path, now: datetime) -> dict[str, list[Any]]:
    import corporate_actions as ca
    return {sym.upper(): [str(n["kind"]), str(n["status"]), n.get("expected_close") or n.get("distribution_date"), str((n.get("acquirer_symbol") or n.get("related_symbol")) if sym == n["target_symbol"] else n["target_symbol"]), edgar_path(n.get("source_url"))] for sym, n in ca.public_notes(ca.load_actions(root / "config/corporate-actions-v1.json", today=now.date()), asof=now.date()).items()}
def _cycle(row: Any) -> list[Any]:
    if not isinstance(row, dict) or "unavailable" in row: return ["no", str((row or {}).get("unavailable") or NO_ROW_REASON)[:40]]
    if (pick := next((x for x in row.get("suggestions") or [] if x.get("role") == "BALANCED"), None) or next(iter(row.get("suggestions") or []), None)) is None: return ["no", "本輪沒有符合條件的履約價"]
    num = lambda v, n: round(float(v), n) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    return ["ok", str(row["expiry"]), int(row["dte"]), num(pick.get("iv"), 4), num(pick.get("delta"), 3), pick.get("delta_basis")]
def rights_reason(root: Path, jurisdiction: str, sealed_reason: str | None) -> list[Any]:
    rows = [p for p in _load(root / "config/public-options-provider-candidates.json")["providers"] if jurisdiction in p["jurisdictions"]]
    pick = next((p for p in rows if p.get("runtime_enabled")), None) or next(iter(rows), None)
    return [jurisdiction, pick["id"] if pick else None, pick["rights_status"] if pick else "NO_PROVIDER", sealed_reason]
def _adr_cycles(root: Path, ticker: str, rows: dict[str, Any]) -> dict[str, Any] | None:
    try: adr = str(_load(root / "config/option-adr-map-v1.json")["listings"][ticker]["adr"]).upper()
    except (OSError, ValueError, KeyError, TypeError): return None
    cycles, out = (rows.get(adr) if isinstance(rows.get(adr), dict) else {}), {}
    for k, period in (("w", "weekly"), ("m", "monthly")):
        row = cycles.get(period); pick = next((x for x in (row or {}).get("suggestions") or [] if x.get("role") == "BALANCED"), None) if isinstance(row, dict) else None
        if pick and isinstance(pick.get("bid"), (int, float)) and pick["bid"] > 0 and isinstance(pick.get("oi"), (int, float)) and pick["oi"] >= 100: out[k] = _cycle(row)
    return {**out, "a": adr} if out else None

def options(root: Path, option_bodies: dict[str, str] | None, tickers: list[str], hv: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    import v358_u4; rows: dict[str, Any] = {}
    for key in OPTION_SHARD_KEYS:
        if isinstance(body := (option_bodies or {}).get(key), str) and body:
            for t, cycles in (json.loads(body).get("options") or {}).items(): rows.setdefault(str(t).upper(), cycles)
    out: dict[str, dict[str, Any]] = {}
    for t in (x.upper() for x in tickers):
        suffix, cycles, block = (t.rsplit(".", 1)[1] if "." in t else ""), (rows.get(t) if isinstance(rows.get(t), dict) else {}), (hv or {}).get(t)
        if suffix in SUFFIX_JURISDICTION:
            sealed = next((c["unavailable"] for c in cycles.values() if isinstance(c, dict) and "unavailable" in c), None)
            out[t] = {"r": rights_reason(root, SUFFIX_JURISDICTION[suffix], str(sealed)[:40] if sealed else None)}
            if hv is not None:
                got = _adr_cycles(root, t, rows) or {}
                out[t].update({k: v for k, v in (("w", got.get("w") or v358_u4.hv_cycle(block, v358_u4.WEEKLY_HORIZON)), ("m", got.get("m") or v358_u4.hv_cycle(block, v358_u4.MONTHLY_HORIZON)), ("a", got.get("a"))) if v})
        else:
            w, m = _cycle(cycles.get("weekly")), _cycle(cycles.get("monthly"))
            if hv is not None:
                if w[0] == "no": w = ["nm", *m[1:]] if m[0] == "ok" else v358_u4.hv_cycle(block, v358_u4.WEEKLY_HORIZON) or w
                if m[0] == "no": m = v358_u4.hv_cycle(block, v358_u4.MONTHLY_HORIZON) or m
            out[t] = {"w": w, "m": m, **({"v": hc} if hv is not None and w[0] == "nm" and (hc := v358_u4.hv_cycle(block, v358_u4.WEEKLY_HORIZON)) else {}),
                      **({"h": block["hv"]} if block and any(c[0] in ("ok", "nm") and c[3] is None for c in (w, m)) else {})}
    return out

def filing_records(root: Path, now: datetime) -> dict[str, dict[str, Any]]:
    import v345_collect as offslot
    records = (((offslot.load_fresh_cache(root, "sec_filings", now) or {}).get("payload")) or {}).get("records") or {}
    return {str(sym).upper(): r for sym, r in records.items() if isinstance(r, dict) and r.get("u") and 0 <= (now.date() - date.fromisoformat(r["u"])).days <= RECORD_MAX_AGE_DAYS}

def atm_reason(atm: dict[str, Any], market_cap: float | None) -> list[Any] | None:
    import serenity_data_t09a as t09a; p = atm.get("p")
    if not ((p and p[2]) or atm.get("q")): return None
    got = t09a.dilution_flags([{"atm": True, "capacity_usd": p[3] if p and p[2] else None}], market_cap, None)
    return [flag, got["atm_pct_of_market_cap"]] if (flag := next((f for f in got["flags"] if f.startswith("ATM")), None)) else None

_from_records = lambda key: (lambda root, now: {sym: r[key] for sym, r in filing_records(root, now).items() if r.get(key)})

def radar_heat(root: Path, now: datetime) -> dict[str, list[Any]]:
    import v345_collect as offslot
    if not (heat := (((offslot.load_fresh_cache(root, "news_radar", now) or {}).get("payload")) or {}).get("heat") or []): return {}
    sym_of: dict[int, str] = {}
    for e in offslot.parse_sec_universe((offslot.companyfacts_cache_dir(root) / "company_tickers.json").read_bytes()):
        if e.get("tickers"): sym_of.setdefault(int(e["cik"]), str(e["tickers"][0]).upper())
    out: dict[str, list[Any]] = {}
    for r in heat:
        try:
            sym, seen = sym_of.get(int(r.get("cik", -1))), str(r.get("last_seen") or "")[:10]
            if sym and r.get("gate_ok") is True and re.fullmatch(r"\d{4}-\d{2}-\d{2}", seen) and 0 <= (now.date() - date.fromisoformat(seen)).days <= HEAT_MAX_AGE.days:
                out[sym] = [seen, int(r["mentions"]), int(r["n_sources"]), 1 if r.get("eight_k") else 0]
        except (AttributeError, KeyError, TypeError, ValueError): continue
    return out

_filing_sources = lambda: [("ma", _from_records("ma")), ("atm", _from_records("atm")), ("on", _from_records("on")), ("k8", _from_records("k8")), ("hm", radar_heat)]
def deep_cards(root: Path, now: datetime, tickers: list[str], market_caps: dict[str, float] | None = None, option_bodies: dict[str, str] | None = None, hv: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    sources: list[tuple[str, Any]] = [("ly", layers), ("f13", f13), ("ev", events), ("ca", actions), *_filing_sources(), ("op", lambda r, n: options(r, option_bodies, tickers, hv) if option_bodies else {})]; parts: dict[str, dict[str, Any]] = {}
    for k, fn in sources:
        try: parts[k] = fn(root, now)
        except Exception: parts[k] = {}
    out: dict[str, dict[str, Any]] = {}
    for t in (x.upper() for x in tickers):
        if dc := {k: parts[k][t] for k, _ in sources if parts.get(k, {}).get(t)}:
            if dc.get("atm"):
                try:
                    if reason := atm_reason(dc["atm"], (market_caps or {}).get(t)): dc["atm"] = {**dc["atm"], "ab": reason}
                except Exception: pass
            out[t] = dc
    return out
def badges(dc: dict[str, Any] | None) -> list[str]:
    dc = dc or {}; atm = dc.get("atm") or {}
    return [c for c, on in (("13F", bool(dc.get("f13"))), ("ATM", bool((atm.get("p") or [0, 0, 0])[2] or atm.get("q"))), ("MA", bool(dc.get("ma") or dc.get("ca"))), ("ORD", bool(dc.get("on")))) if on]
