#!/usr/bin/env python3
"""Global equity discovery and 100x Serenity evaluation across all supported non-US markets."""; from __future__ import annotations; import math, re, statistics, sys; from datetime import date, timedelta; from pathlib import Path; from typing import Any, Iterable, Sequence
import bottleneck_top20_v3 as top20
import core_primitives as cp

from typing import Callable
from collections import Counter
from typing import Mapping
from statistics import NormalDist
import bisect
import copy
from itertools import groupby
import hashlib
import itertools
import operator
import os
from urllib.parse import quote
import revenue_consensus_quarterly as sc
import sqlite3
import threading
import time
from datetime import timezone
import urllib.parse, urllib.request
# --- merged from global_pit_store.py
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REL, WAL_BATCH_SIZE, WAL_CHECKPOINT_BYTES = Path("data") / "cache" / "global_pit.sqlite", 5_000, 64 * 1024 * 1024
SCHEMA = "CREATE TABLE IF NOT EXISTS prices_daily(symbol TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, adj_close REAL, volume REAL, ccy TEXT, PRIMARY KEY(symbol, trade_date)) WITHOUT ROWID;CREATE INDEX IF NOT EXISTS ix_prices_day ON prices_daily(trade_date);CREATE TABLE IF NOT EXISTS fundamentals_pit(symbol TEXT NOT NULL, metric TEXT NOT NULL, period_end TEXT NOT NULL, filed_date TEXT NOT NULL, observed_at_utc TEXT NOT NULL DEFAULT '', value REAL NOT NULL, ccy TEXT, tier INTEGER, source_id TEXT NOT NULL, PRIMARY KEY(symbol, metric, period_end, filed_date, observed_at_utc, source_id)) WITHOUT ROWID;CREATE INDEX IF NOT EXISTS ix_fund_filed ON fundamentals_pit(filed_date);DROP INDEX IF EXISTS ix_fund_lookup;CREATE INDEX IF NOT EXISTS ix_fund_pit_scan ON fundamentals_pit(metric, filed_date, tier);CREATE TABLE IF NOT EXISTS filings_cursor(symbol TEXT NOT NULL, source_id TEXT NOT NULL, last_filed_date TEXT, last_checked_utc TEXT, etag TEXT, PRIMARY KEY(symbol, source_id)) WITHOUT ROWID;CREATE TABLE IF NOT EXISTS fx_daily(ccy TEXT NOT NULL, rate_date TEXT NOT NULL, usd_per_unit REAL NOT NULL, source_id TEXT NOT NULL, PRIMARY KEY(ccy, rate_date)) WITHOUT ROWID;CREATE TABLE IF NOT EXISTS symbol_terminal(symbol TEXT NOT NULL PRIMARY KEY, terminal_status TEXT NOT NULL, terminal_date TEXT NOT NULL, observed_at_utc TEXT NOT NULL, source_id TEXT NOT NULL) WITHOUT ROWID;CREATE TRIGGER IF NOT EXISTS tr_terminal_no_update BEFORE UPDATE ON symbol_terminal BEGIN SELECT RAISE(ABORT, 'TERMINAL_STATUS_IMMUTABLE'); END;CREATE TRIGGER IF NOT EXISTS tr_terminal_no_delete BEFORE DELETE ON symbol_terminal BEGIN SELECT RAISE(ABORT, 'TERMINAL_STATUS_IMMUTABLE'); END;"
JURISDICTIONS: dict[str, tuple[str, int]] = {"US": ("sec-edgar", 1), "TW": ("tw-mops", 30), "JP": ("jp-edinet", 1), "KR": ("kr-opendart", 1), "HK": ("hkex-news", 7), "OTHER": ("issuer-quarterly", 91)}
_SUFFIX_JUR, QUARTER_FILING_DUE_DAYS, NONSEC_LAG_DAYS, BENCHMARK_SYMBOLS = {".TW": "TW", ".TWO": "TW", ".T": "JP", ".KS": "KR", ".KQ": "KR", ".HK": "HK"}, 100, {"quarterly": 60, "annual": 90}, ("ACWI", "SPY", "QQQ", "SOXX")
jurisdiction_of = lambda symbol: "US" if "." not in (up := str(symbol or "").strip().upper()) else _SUFFIX_JUR.get("." + up.rsplit(".", 1)[1], "OTHER")
_norm_ccy = lambda raw: None if not (s := str(raw or "").strip()) else (("GBP", 0.01) if s in ("GBp", "GBX", "GBx") else (s.upper(), 1.0))
_term_dict = lambda r: {"symbol": r[0], "terminal_status": r[1], "terminal_date": r[2], "observed_at_utc": r[3], "source_id": r[4]}
_asof_cutoffs = lambda asof: (str(asof)[:10], str(asof) if "T" in str(asof) else f"{str(asof)[:10]}T23:59:59Z")
fx_usd = lambda raw_ccy, fx_rates: None if not (s := str(raw_ccy or "").strip()) else ((gbp * 0.01 if (gbp := cp.pos_float((fx_rates or {}).get("GBP"))) is not None else None) if s in ("GBp", "GBX", "GBx") else 1.0 if s.upper() == "USD" else cp.pos_float((fx_rates or {}).get(s.upper())))
def connect(path: Path | str = ":memory:", *, readonly: bool = False) -> sqlite3.Connection:
    if str(path) == ":memory:": conn = sqlite3.connect(":memory:")
    else: p = Path(path); [cp.assert_no_reparse(s, err="GLOBAL_PIT_UNSAFE_PATH") for s in (p, p.with_name(p.name + "-wal"), p.with_name(p.name + "-shm"))]; conn = sqlite3.connect("file://" + ("" if (posix := p.resolve().as_posix()).startswith("/") else "/") + quote(posix, safe="/:") + "?mode=ro", uri=True) if readonly else (p.parent.mkdir(parents=True, exist_ok=True), c := sqlite3.connect(str(p)), c.execute("PRAGMA journal_mode=WAL"), c.execute("PRAGMA synchronous=NORMAL"))[1]
    conn.execute("PRAGMA busy_timeout=5000")
    if not readonly:
        if (cols := {r[1] for r in conn.execute("PRAGMA table_info(fundamentals_pit)")}) and "observed_at_utc" not in cols:
            with conn: conn.execute("ALTER TABLE fundamentals_pit RENAME TO _fundamentals_pit_old"); conn.executescript(SCHEMA); conn.execute("INSERT INTO fundamentals_pit SELECT symbol, metric, period_end, filed_date, '', value, ccy, tier, source_id FROM _fundamentals_pit_old"); conn.execute("DROP TABLE _fundamentals_pit_old")
        else: conn.executescript(SCHEMA)
        pcols = {r[1] for r in conn.execute("PRAGMA table_info(prices_daily)")}; [conn.execute(f"ALTER TABLE prices_daily ADD COLUMN {col} REAL") for col in ("open", "high", "low") if col not in pcols]
    return conn
def _maybe_checkpoint(conn: sqlite3.Connection, max_wal_bytes: int = WAL_CHECKPOINT_BYTES) -> bool:
    try:
        db_file = next((r[2] for r in conn.execute("PRAGMA database_list").fetchall() if r[1] == "main" and r[2]), "")
        if db_file and (wal := Path(db_file + "-wal")).is_file() and wal.stat().st_size > max_wal_bytes and not conn.in_transaction: conn.execute("PRAGMA wal_checkpoint(TRUNCATE)"); return True
    except (sqlite3.Error, OSError): pass
    return False
def close_safely(conn: sqlite3.Connection | None) -> None:
    if conn is None: return
    try: (conn.execute("PRAGMA wal_checkpoint(PASSIVE)") if not conn.in_transaction else None)
    except sqlite3.Error: pass
    finally: conn.close()
def upsert_fx_daily(conn: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> int:
    keep = [(ccy, rd, val, str(r.get("source_id") or r.get("source") or "unknown")) for r in rows if (ccy := str(r.get("ccy") or r.get("currency") or "").strip().upper()) and cp.canonical_day(rd := r.get("rate_date") or r.get("date") or r.get("as_of")) and (val := cp.pos_float(r.get("usd_per_unit") if "usd_per_unit" in r else r.get("rate"))) is not None]
    with conn: conn.executemany("INSERT OR REPLACE INTO fx_daily VALUES (?,?,?,?)", keep)
    return len(keep)
def spot_fx_usd(conn: sqlite3.Connection | None, ccy: Any, asof_iso: str, fallback: Mapping[str, Any] | None = None) -> tuple[float | None, str]:
    if (norm := _norm_ccy(ccy)) is None: return None, "NO_FX_RATE"
    if (code := norm[0]) == "USD": return 1.0, "FX_SPOT_USD"
    if conn is not None and cp.canonical_day(day := str(asof_iso or "")[:10]) and (row := conn.execute("SELECT usd_per_unit FROM fx_daily WHERE ccy=? AND rate_date<=? ORDER BY rate_date DESC LIMIT 1", (code, day)).fetchone()) and (val := cp.pos_float(row[0])) is not None: return val * norm[1], "FX_SPOT_DAILY"
    return (fb, "FX_SPOT_FALLBACK") if (fb := fx_usd(ccy, fallback)) is not None else (None, "NO_FX_RATE")
def flow_avg_fx_usd(conn: sqlite3.Connection | None, ccy: Any, start_iso: str, end_iso: str, asof_iso: str, fallback: Mapping[str, Any] | None = None) -> tuple[float | None, str]:
    if (norm := _norm_ccy(ccy)) is None: return None, "NO_FX_RATE"
    (code, scale), lo, hi = norm, str(start_iso or "")[:10], min(str(end_iso or "")[:10], str(asof_iso or "")[:10])
    if code == "USD": return 1.0, "FX_PERIOD_AVERAGE"
    if conn is not None and cp.canonical_day(lo) and cp.canonical_day(hi) and lo <= hi and (row := conn.execute("SELECT AVG(usd_per_unit), COUNT(*) FROM fx_daily WHERE ccy=? AND rate_date>=? AND rate_date<=?", (code, lo, hi)).fetchone()) and row[1] and (val := cp.pos_float(row[0])) is not None: return val * scale, "FX_PERIOD_AVERAGE"
    spot, _ = spot_fx_usd(conn, ccy, asof_iso, fallback); return (spot, "FX_SPOT_FALLBACK") if spot is not None else (None, "NO_FX_RATE")
def record_terminal(conn: sqlite3.Connection, symbol: str, terminal_status: str, terminal_date: str, *, observed_at_utc: str | None = None, source_id: str = "unknown") -> bool:
    sym, st = str(symbol or "").strip().upper(), str(terminal_status or "").strip().upper(); cp.req(sym and st and cp.canonical_day(terminal_date), "TERMINAL_RECORD_INVALID")
    with conn: cur = conn.execute("INSERT OR IGNORE INTO symbol_terminal VALUES (?,?,?,?,?)", (sym, st, terminal_date, str(observed_at_utc or cp.utc_iso()), str(source_id or "unknown")))
    return cur.rowcount > 0
terminal_asof, terminals_asof = (lambda conn, symbol, asof: _term_dict(row) if (row := conn.execute("SELECT symbol, terminal_status, terminal_date, observed_at_utc, source_id FROM symbol_terminal WHERE symbol=? AND terminal_date<=?", (str(symbol or "").upper(), str(asof)[:10])).fetchone()) else None), (lambda conn, asof, symbols=None: (lambda keep: {r[0]: _term_dict(r) for r in conn.execute("SELECT symbol, terminal_status, terminal_date, observed_at_utc, source_id FROM symbol_terminal WHERE terminal_date<=? ORDER BY symbol", (str(asof)[:10],)).fetchall() if keep is None or r[0] in keep})(None if symbols is None else {str(s).upper() for s in symbols}))
def upsert_prices(conn: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> int:
    keep = [(str(r["symbol"]).upper(), r["trade_date"], o, h, lo, c, adj, vol, r.get("ccy")) for r in rows if cp.canonical_day(r.get("trade_date")) and (c := cp.pos_float(r.get("close"))) is not None and ((o := cp.finite_float(r.get("open"))) is None or o > 0) and ((h := cp.finite_float(r.get("high"))) is None or h > 0) and ((lo := cp.finite_float(r.get("low"))) is None or lo > 0) and ((adj := cp.finite_float(r.get("adj_close"))) is None or adj > 0) and ((vol := cp.finite_float(r.get("volume"))) is None or vol >= 0) and (lo is None or h is None or lo <= h)]
    for i in range(0, len(keep), WAL_BATCH_SIZE):  # one commit per WAL batch, as before
        with conn: conn.executemany("INSERT OR REPLACE INTO prices_daily VALUES (?,?,?,?,?,?,?,?,?)", keep[i:i + WAL_BATCH_SIZE])
    _maybe_checkpoint(conn); return len(keep)
def _tier(t: Any) -> int | None: cp.req(t is None or (isinstance(t, int) and not isinstance(t, bool) and t in (1, 2, 3)), f"INVALID_TIER:{t!r}"); return t
def upsert_fundamentals(conn: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> int:
    obs_rows, legacy_rows = [], []
    for r in rows:
        tier, metric, obs = _tier(r.get("tier")), str(r.get("metric") or r.get("concept") or "").strip(), str(r.get("observed_at_utc") or "").strip(); filed = r.get("filed_date") or (obs[:10] if cp.canonical_day(obs[:10]) else None)
        if metric and cp.canonical_day(r.get("period_end")) and cp.canonical_day(filed) and filed >= r["period_end"] and cp.finite_float(r.get("value")) is not None: (obs_rows if obs else legacy_rows).append((str(r["symbol"]).upper(), metric, r["period_end"], filed, obs, float(r["value"]), r.get("ccy"), tier, str(r.get("source_id") or "unknown")))
    for sql, batch in (("INSERT OR IGNORE INTO fundamentals_pit VALUES (?,?,?,?,?,?,?,?,?)", obs_rows), ("INSERT OR REPLACE INTO fundamentals_pit VALUES (?,?,?,?,?,?,?,?,?)", legacy_rows)):
        for i in range(0, len(batch), WAL_BATCH_SIZE):
            with conn: conn.executemany(sql, batch[i:i + WAL_BATCH_SIZE])
    _maybe_checkpoint(conn); return len(obs_rows) + len(legacy_rows)
def upsert_cursor(conn: sqlite3.Connection, symbol: str, source_id: str, last_filed_date: str | None, last_checked_utc: str | None, etag: str | None = None) -> None:
    with conn: conn.execute("INSERT OR REPLACE INTO filings_cursor VALUES (?,?,?,?,?)", (str(symbol).upper(), source_id, last_filed_date, last_checked_utc, etag))
prices_asof = lambda conn, symbol, asof, limit=60: conn.execute("SELECT trade_date, close, adj_close, volume, ccy FROM prices_daily WHERE symbol=? AND trade_date<=? ORDER BY trade_date DESC LIMIT ?", (str(symbol).upper(), asof, int(limit))).fetchall()[::-1]
def _temp_symbols(conn: sqlite3.Connection, symbols: Iterable[str] | None) -> str:
    if symbols is None: return ""
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS _gp_syms(symbol TEXT PRIMARY KEY)"); conn.execute("DELETE FROM _gp_syms"); conn.executemany("INSERT OR IGNORE INTO _gp_syms VALUES (?)", ((str(s).upper(),) for s in symbols)); return " AND f.symbol IN (SELECT symbol FROM _gp_syms)"
pit_rows = lambda conn, asof, symbols=None: (lambda where, cut: conn.execute(f"SELECT symbol, metric, period_end, value, ccy, tier FROM (SELECT f.*, ROW_NUMBER() OVER (PARTITION BY f.symbol, f.metric, f.period_end ORDER BY COALESCE(f.tier, 99) ASC, f.filed_date DESC, f.observed_at_utc DESC, f.source_id) AS rn FROM fundamentals_pit f WHERE f.filed_date <= ? AND f.period_end <= ? AND f.observed_at_utc <= ?{where}) WHERE rn = 1 ORDER BY symbol, metric, period_end", (cut[0], cut[0], cut[1])).fetchall())(_temp_symbols(conn, symbols), _asof_cutoffs(asof))
def pit_series(conn: sqlite3.Connection, asof: str, symbols: Iterable[str] | None = None) -> dict[str, dict[str, list[dict[str, Any]]]]: out: dict[str, dict[str, list[dict[str, Any]]]] = {}; [out.setdefault(sym, {}).setdefault(metric, []).append({"asOfDate": end, "currencyCode": ccy, "reportedValue": {"raw": float(val)}}) for sym, metric, end, val, ccy, _ in pit_rows(conn, asof, symbols)]; return out
def liquidity_screen(conn: sqlite3.Connection, asof: str, cfg: Mapping[str, Any], fx_rates: Mapping[str, Any] | None) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    gate = cfg.get("gates") or {}; window, min_px, min_dv, asof_d = int(gate.get("liquidity_window", 20)), float(gate.get("min_price_usd", 1.0)), float(gate.get("min_median_dollar_volume_usd", 5e6)), date.fromisoformat(asof); floor, min_last, by_sym = (asof_d - timedelta(days=window * 3 + 10)).isoformat(), (asof_d - timedelta(days=10)).isoformat(), {}
    for row in conn.execute("SELECT symbol, trade_date, close, adj_close, volume, ccy FROM (SELECT p.*, ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn FROM prices_daily p WHERE trade_date <= ? AND trade_date >= ?) WHERE rn <= ? ORDER BY symbol, trade_date", (asof, floor, window)): by_sym.setdefault(row[0], []).append(row)
    delisted, passed, rejected, fx_memo = set(terminals_asof(conn, asof)), {}, {"NO_PRICE_DATA": 0, "NO_FX_RATE": 0, "STALE_PRICE": 0, "PRICE_BELOW_MIN": 0, "ILLIQUID": 0}, {}
    for sym in sorted(by_sym):
        if sym in delisted: rejected["DELISTED"] = rejected.get("DELISTED", 0) + 1; continue
        if len(rows := by_sym[sym]) < window: rejected["NO_PRICE_DATA"] += 1; continue
        if (fx := fx_memo[ccy] if (ccy := rows[-1][5]) in fx_memo else fx_memo.setdefault(ccy, spot_fx_usd(conn, ccy, asof, fallback=fx_rates)[0])) is None: rejected["NO_FX_RATE"] += 1; continue
        if (last := rows[-1][1]) < min_last: rejected["STALE_PRICE"] += 1; continue
        px_usd, dv_usd = float(rows[-1][2]) * fx, statistics.median(float(r[3] if r[3] is not None else r[2]) * float(r[4] or 0.0) for r in rows) * fx
        if reason := ("PRICE_BELOW_MIN" if px_usd < min_px else "ILLIQUID" if dv_usd < min_dv else None): rejected[reason] += 1; continue
        passed[sym] = {"px_usd": round(px_usd, 4), "dv_usd": round(dv_usd, 2), "last": last, "ccy": rows[-1][5]}
    return passed, rejected
_tw_monthly_due = lambda asof, checked: checked is None or checked < (asof.replace(day=10) if asof.day >= 10 else (asof.replace(day=1) - timedelta(days=1)).replace(day=10))
def build_refresh_queue(conn: sqlite3.Connection, asof: str, symbols: Iterable[str] = (), *, limit: int | None = None) -> list[dict[str, Any]]:
    day, delisted = date.fromisoformat(asof), set(terminals_asof(conn, asof)); cursors = {(r[0], r[1]): r for r in conn.execute("SELECT symbol, source_id, last_filed_date, last_checked_utc FROM filings_cursor ORDER BY symbol, source_id")}; out: list[dict[str, Any]] = []
    for sym in sorted({str(s).upper() for s in symbols} | {k[0] for k in cursors}):
        if sym in delisted: continue
        jur = jurisdiction_of(sym); source, cadence = JURISDICTIONS[jur]; cur = cursors.get((sym, source)); checked = (dt.date() if (dt := cp.parse_utc_iso(cur[3])) else None) if cur else None; filed = cp.parse_iso_day(cur[2]) if cur else None; checked, filed = (None if checked is not None and checked > day else checked), (None if filed is not None and filed > day else filed)
        if checked is None: prio, reason = 100.0 + 1.0 / cadence, "NEVER_CHECKED"
        else:
            prio, reason = (day - checked).days / cadence, "STALE_CADENCE"
            if jur == "TW" and _tw_monthly_due(day, checked): prio, reason = max(prio, 1.0) + 0.5, "TW_MONTHLY_DUE"
            if filed is None or (day - filed).days > QUARTER_FILING_DUE_DAYS: prio, reason = prio + 2.0, "QUARTERLY_FILING_DUE"
            if prio < 1.0: continue
        out.append({"symbol": sym, "source_id": source, "jurisdiction": jur, "reason": reason, "priority": round(prio, 4)})
    out.sort(key=lambda r: (-r["priority"], r["symbol"])); return out[:limit] if limit else out
def _feature(series: Mapping[str, list[dict[str, Any]]]) -> dict[str, Any]:
    valid = [r for r in series.get("quarterlyTotalRevenue", []) if r["reportedValue"]["raw"] > 0]; ccy = valid[-1].get("currencyCode") if valid else None; rev = [(r["asOfDate"], r["reportedValue"]["raw"]) for r in valid if r.get("currencyCode") == ccy]
    if len(rev) < 5: return {"revenue_yoy": None, "currency": ccy, "reason": "INSUFFICIENT_QUARTER_HISTORY"}
    ago = lambda i: hits[-1] if (hits := [v for d, v in rev[:i] if 330 <= (cp._day_ord(rev[i][0]) - cp._day_ord(d)) <= 400]) else None; yoy, prev = cp.yoy_ratio(rev[-1][1], ago(len(rev) - 1)), cp.yoy_ratio(rev[-2][1], ago(len(rev) - 2)); gp = {r["asOfDate"]: r["reportedValue"]["raw"] for r in series.get("quarterlyGrossProfit", []) if r.get("currencyCode") == ccy}; return {"quarter_end": rev[-1][0], "revenue_yoy": yoy, "revenue_yoy_prev": prev, "revenue_ttm": sum(v for _, v in rev[-4:]), "gross_margin": cp.gross_margin_from(rev[-1][1], gp.get(rev[-1][0])), "currency": ccy or None, "reason": None if yoy is not None else "NO_YEAR_AGO_QUARTER"}
run_global_funnel = lambda conn, asof, cfg, fx_rates=None, *, queue_limit=None: (lambda passed, rejected: (lambda queue, series: (lambda features: {"asof": asof, "stage0": {"scanned": len(passed) + sum(rejected.values()), "passed": len(passed), "rejected": rejected}, "refresh_queue": queue, "features": features, "ranked": sorted(features, key=lambda s: (features[s]["revenue_yoy"] is None, -(features[s]["revenue_yoy"] or 0.0), -features[s]["dv_usd"], s)), "series": series, "terminals": terminals_asof(conn, asof)})({s: {**_feature(series.get(s, {})), **passed[s]} for s in passed}))(build_refresh_queue(conn, asof, passed, limit=queue_limit), pit_series(conn, asof, passed)))(*liquidity_screen(conn, asof, cfg, fx_rates))
def open_runtime_store(root: Path) -> sqlite3.Connection | None:
    if not (path := Path(root) / DEFAULT_REL).is_file(): return None
    try: return connect(path, readonly=True)
    except (sqlite3.Error, ValueError, OSError): return None
def pit_revenue_signals(conn: sqlite3.Connection, asof: str, *, max_tier: int = 1) -> list[dict[str, Any]]:
    asof_day, obs_cut = _asof_cutoffs(asof); rows = conn.execute("SELECT symbol, period_end, filed_date, value, ccy FROM fundamentals_pit WHERE metric = 'quarterlyTotalRevenue' AND tier <= ? AND filed_date <= ? AND period_end <= ? AND observed_at_utc <= ? ORDER BY symbol, filed_date, period_end, observed_at_utc, source_id", (int(max_tier), asof_day, asof_day, obs_cut)).fetchall(); out: list[dict[str, Any]] = []
    for sym, grp in groupby(rows, key=lambda r: r[0]):
        known: dict[str, tuple[float, Any]] = {}
        for fd, batch in groupby(grp, key=lambda r: r[2]): [known.__setitem__(end, (float(val), ccy)) for _, end, _, val, ccy in batch]; feat = _feature({"quarterlyTotalRevenue": [{"asOfDate": e, "currencyCode": c, "reportedValue": {"raw": v}} for e, (v, c) in sorted(known.items())]}); out.append({"symbol": sym, "filed_date": fd, "score": round(yoy, 6) if (yoy := feat["revenue_yoy"]) is not None else 0.0, "basis": "PIT_REVENUE_YOY" if yoy is not None else feat["reason"]})
    return out
pit_yoy_signals = lambda conn, asof: (lambda d, c: [{"symbol": s, "filed_date": fd, "score": round(float(v), 6), "basis": "PIT_REPORTED_YOY"} for s, fd, v in conn.execute("SELECT symbol, filed_date, value FROM fundamentals_pit WHERE metric = 'revenueYoY' AND filed_date <= ? AND period_end <= ? AND observed_at_utc <= ? ORDER BY symbol, filed_date, observed_at_utc, source_id", (d, d, c))])(*_asof_cutoffs(asof))
def sync_runtime_caches(root: Path, db_path: Path, as_of: date, *, symbols: Iterable[str] | None = None) -> dict[str, int]:
    db, rt, repo = Path(os.path.abspath(db_path)), Path(os.path.abspath(root)).resolve(), Path(__file__).resolve().parents[1]; [cp.assert_no_reparse(s, err="GLOBAL_PIT_UNSAFE_PATH") for s in (db, db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm"))]; cp.req(not any(base == db.resolve() or base in db.resolve().parents for base in (rt, repo)), "GLOBAL_PIT_DB_INSIDE_RUNTIME_OR_REPO"); asof, rd = as_of.isoformat(), lambda rel: cache_doc(rt, rel); pool, px = rd("cache/active_pool.json"), rd("cache/prices/latest.json"); deep, nsf, su = ((rd(f"cache/{r}").get(k) or {}) for r, k in (("company_deep_reports_latest.json", "reports"), ("nonsec_fundamentals/latest.json", "symbols"), ("sec_universe/latest.json", "records"))); quotes = px.get("symbols") if isinstance(px.get("symbols"), dict) else {}
    if symbols is None: symbols = [*(m.get("symbol") for k in ("members", "global_top20") for m in pool.get(k) or () if isinstance(m, dict)), *(pool.get("waiting_global") or ()), *deep, *nsf]
    universe, ok, f_rows, p_rows, cut = sorted({str(s).upper() for s in symbols if s}), (lambda end, filed: bool(cp.canonical_day(end) and cp.canonical_day(filed) and end <= filed <= asof)), [], [], int(as_of.strftime("%Y%m%d"))
    for sym, rep in deep.items():
        m, filed = ((rep.get("metrics") or {}) if isinstance(rep, dict) else {}), (((rep.get("orders") or {}).get("filed") or (rep.get("metrics") or {}).get("filed") or rep.get("filed")) if isinstance(rep, dict) else None)
        if str(sym).upper() in universe and ok(end := m.get("quarter_end"), filed): [f_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "value": v * scale, "ccy": None if scale != 1.0 else "USD", "tier": 1, "source_id": "sec-deep-report"}) for metric, key, scale in (("quarterlyTotalRevenue", "revenue", 1.0), ("quarterlyGrossProfit", "gross_profit", 1.0), ("quarterlyOperatingIncome", "operating_income", 1.0), ("quarterlyNetIncome", "net_income", 1.0), ("revenueYoY", "revenue_yoy_pct", 0.01)) if (v := cp.finite_float(m.get(key))) is not None]
    [f_rows.append({"symbol": rec["t"], "metric": "revenueYoY", "period_end": rec["q"], "filed_date": rec["u"], "value": float(rec["y"]), "tier": 1, "source_id": "sec-universe-observed"}) for rec in (su.values() if isinstance(su, dict) else ()) if isinstance(rec, dict) and str(rec.get("t") or "").upper() in universe and cp.finite_float(rec.get("y")) is not None and ok(rec.get("q"), rec.get("u"))]
    for sym, ser in nsf.items():
        if str(sym).upper() in universe and isinstance(ser, dict): ccy = currency(ser); [f_rows.append({"symbol": sym, "metric": key, "period_end": end, "filed_date": filed, "value": v, "ccy": ccy, "tier": 2, "source_id": "nonsec-timeseries-lag"}) for key in ser for end, v in _rows(ser, key) if ok(end, filed := (date.fromisoformat(end) + timedelta(days=NONSEC_LAG_DAYS["quarterly" if key.startswith("quarterly") else "annual"])).isoformat())]
    for sym in (*universe, *BENCHMARK_SYMBOLS): q, mkt = quotes.get(sym) if isinstance(quotes.get(sym), dict) else {}, market_code_of(sym); ccy = q.get("currency") or ("GBX" if mkt == "UK" else MARKET_TO_CCY.get(mkt, "USD")); raw = cp.safe_read_json(rt / "data/cache/universe_prices/bars" / cp.bar_cache_name(sym), []) if _SYM_OK.fullmatch(sym) else []; [p_rows.append({"symbol": sym, "trade_date": f"{(d := str(b[0]))[:4]}-{d[4:6]}-{d[6:8]}", "close": b[1], "adj_close": b[2], "volume": b[3] if len(b) > 3 else None, **({"open": b[4], "high": b[5], "low": b[6]} if len(b) >= 7 else {}), "ccy": ccy}) for b in (raw if isinstance(raw, list) else ()) if isinstance(b, list) and len(b) >= 3 and isinstance(b[0], int) and b[0] <= cut]
    [p_rows.append({"symbol": b, "trade_date": row[0], "close": row[1], "ccy": info.get("currency") or "USD"}) for b, info in (px.get("benchmarks") or {}).items() if isinstance(info, dict) for row in (info.get("closes_w") or ()) if isinstance(row, list) and len(row) >= 2 and cp.canonical_day(row[0]) and row[0] <= asof]; conn = connect(db)
    try:
        import build_price_shards as t05
        if isinstance(px, Mapping) and px.get("fx"):
            try: t05.sync_fx_to_pit_store(px, pit_conn=conn)
            except (OSError, ValueError, sqlite3.Error): pass
        return {"symbols": len(universe), "fundamentals": upsert_fundamentals(conn, f_rows), "prices": upsert_prices(conn, p_rows)}
    finally: close_safely(conn)
def _fx_series(conn: sqlite3.Connection, ccy_by_sym: Mapping[str, Any], asof: str) -> dict[str, list[list[Any]]]:
    """symbol -> daily USD-per-unit path from fx_daily for every non-USD quote currency that has one."""; out, memo = {}, {}
    for s, raw in ccy_by_sym.items():
        if (norm := _norm_ccy(raw)) is not None and norm[0] != "USD" and (rows := memo[norm] if norm in memo else memo.setdefault(norm, [[d, float(v) * norm[1]] for d, v in conn.execute("SELECT rate_date, usd_per_unit FROM fx_daily WHERE ccy=? AND rate_date<=? ORDER BY rate_date", (norm[0], asof))])): out[s] = rows
    return out
def _run_bt(conn: sqlite3.Connection, asof: str, signals: list[dict[str, Any]], syms: Iterable[str], limit: int, as_of: date, bench: tuple[str, ...] | None = None, *, full: bool = False) -> tuple[dict[str, Any], dict[str, Any] | None]:
    rows = {s: r for s in dict.fromkeys(syms) if (r := prices_asof(conn, s, asof, limit=limit))}; prices = {s: [[d, adj if adj and adj > 0 else c] for d, c, adj, _, _ in r] for s, r in rows.items()}
    if not (prices and signals and (bench is None or bench)): return prices, None
    kw = {"strict_next_day": True, "default_delist_return": -0.35, "daily_mtm_mdd": True, "fx_series": _fx_series(conn, {s: r[-1][4] for s, r in rows.items()}, asof)} if full else {}
    return prices, run_pit_backtest(signals, prices, [(as_of - timedelta(days=30 * k)).isoformat() for k in range(12, 0, -1)], as_of=as_of, **({"benchmarks": bench} if bench is not None else {}), **kw)
def _synced_payload(root: Path, as_of: date, out_dir: Path) -> dict[str, Any]:
    out = Path(os.path.abspath(out_dir)); safe_db = out / "global_pit.sqlite"; cp.assert_no_reparse(safe_db, err="GLOBAL_PIT_UNSAFE_PATH"); cp.assert_inside(out, safe_db, err="GLOBAL_PIT_UNSAFE_PATH"); counts, asof = sync_runtime_caches(root, safe_db, as_of), as_of.isoformat(); conn = connect(safe_db, readonly=True)
    try: signals = [s for s in pit_revenue_signals(conn, asof, max_tier=2) if s["basis"] == "PIT_REVENUE_YOY"] + pit_yoy_signals(conn, asof); bench = tuple(b for b in BENCHMARK_SYMBOLS if prices_asof(conn, b, asof, 1)); _, backtest = _run_bt(conn, asof, signals, (*(r["symbol"] for r in signals), *bench), 800, as_of, bench, full=True); base = {"available": True, "sync": counts, "db": safe_db.name, "signals": len(signals), "benchmarks": list(bench)}; return {**base, "backtest": backtest} if backtest is not None else base
    finally: conn.close()
def GPS_workbench_payload(root: Path, as_of: date, out_dir: Path | None = None) -> dict[str, Any]:
    if (conn := open_runtime_store(root)) is None: return {"available": False} if out_dir is None else _synced_payload(root, as_of, out_dir)
    try: asof = as_of.isoformat(); signals = pit_score_v5_signals(conn, asof); prices, backtest = _run_bt(conn, asof, signals, (*(r["symbol"] for r in signals), "ACWI", "SPY", "QQQ"), 420, as_of, full=True); return {"available": True, "backtest": backtest} if backtest is not None else {"available": True, "signals": len(signals), "prices": len(prices)}
    finally: conn.close()
OPENDART_URL, EDINET_DOCS_URL, EDINET_DOC_FORMS, _Q_END = "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json", "https://api.edinet-fsa.go.jp/api/v2/documents.json", frozenset(("120", "140", "160")), {"11013": "03-31", "11012": "06-30", "11014": "09-30", "11011": "12-31"}
_ACCT = {"매출액": "Revenue", "수익(매출액)": "Revenue", "영업수익": "Revenue", "매출총이익": "GrossProfit", "영업이익": "OperatingIncome", "당기순이익": "NetIncome", "영업활동현금흐름": "OperatingCashFlow", "유형자산의 취득": "CapitalExpenditure", "자본총계": "StockholdersEquity", "자산총계": "TotalAssets"}
_KR_IS = frozenset(("Revenue", "GrossProfit", "OperatingIncome", "NetIncome")); _KR_FLOW, _KR_RC = _KR_IS | {"OperatingCashFlow", "CapitalExpenditure"}, ("11013", "11012", "11014", "11011")
def _http_bytes(url: str, headers: dict[str, str] | None = None) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "InvestorIntelligence/5.2", **(headers or {})}), timeout=30) as resp: return resp.read(8 * 1024 * 1024)
def _num(val: Any) -> float | None:
    try: v = float(str(val or "").replace(",", "").strip()); return v if abs(v) < 1e18 else None
    except ValueError: return None
def _emit_pit(by_sym: dict, pit_rows: list, sym: str, metric: str, end: str, filed: str, val: float, ccy: str, obs_utc: str, source_id: str) -> None: by_sym.setdefault(sym, {}).setdefault(metric, []).append({"asOfDate": end, "currencyCode": ccy, "reportedValue": {"raw": val}}); pit_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "observed_at_utc": obs_utc, "value": val, "ccy": ccy, "tier": 1, "source_id": source_id})
def collect_kr_opendart(targets: Iterable[Mapping[str, Any]] | Mapping[str, str], *, fetch_fn: Callable[[str], bytes] | None = None, today: date | None = None, max_rps: float = 1.5, sleep_fn: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Collect KR OpenDART CFS>OFS statutory statements when OPENDART_API_KEY is set; else SKIPPED_UNCONFIGURED."""
    if not (key := os.environ.get("OPENDART_API_KEY", "").strip()): return {"provider": "fss_dart", "status": "SKIPPED_UNCONFIGURED", "failed": 0, "symbols": {}, "pit_rows": []}
    rows_in = [{"symbol": k, "corp_code": v} for k, v in targets.items()] if isinstance(targets, Mapping) else [dict(r) for r in targets]; asof, get, obs_utc, wait, by_sym, pit_rows, failed = (today or datetime.now(timezone.utc).date()), fetch_fn or _http_bytes, cp.utc_iso(), 1.0 / max(max_rps, 0.1), {}, [], 0
    for item in rows_in:
        sym, corp, yr = str(item.get("symbol") or "").upper(), str(item.get("corp_code") or "").strip(), int(item.get("bsns_year") or asof.year)
        if not (sym and corp): continue
        rep: dict[str, dict[str, tuple[float, str]]] = {}  # reprt_code -> account -> (YTD value for flows / instant value, filed)
        for rc in _KR_RC:
            if (end := f"{yr:04d}-{_Q_END[rc]}") > asof.isoformat(): continue
            qstr = urllib.parse.urlencode({"crtfc_key": key, "corp_code": corp, "bsns_year": str(yr), "reprt_code": rc, "fs_div": "CFS"})
            try:
                sleep_fn(wait); doc = json.loads(get(f"{OPENDART_URL}?{qstr}").decode("utf-8"))
                if doc.get("status") == "013": sleep_fn(wait); doc = json.loads(get(f"{OPENDART_URL}?{qstr[:-3]}OFS").decode("utf-8"))
                if doc.get("status") != "000" or not isinstance(lst := doc.get("list"), list): continue
                for r in ([x for x in lst if x.get("fs_div") == "CFS"] or [x for x in lst if x.get("fs_div") == "OFS"] or lst):
                    fd = str(r.get("rcept_dt") or r.get("rcept_no") or "").strip()[:8]; filed = f"{fd[:4]}-{fd[4:6]}-{fd[6:8]}" if len(fd) == 8 and fd.isdigit() else (date.fromisoformat(end) + timedelta(days=90 if rc == "11011" else 45)).isoformat()  # no receipt date: the statutory deadline, never the period end (lookahead)
                    if str(r.get("currency") or "KRW").upper() == "KRW" and (acct := _ACCT.get(str(r.get("account_nm") or "").strip())) and filed >= end and (val := add if (add := _num(r.get("thstrm_add_amount")) if acct in _KR_FLOW else None) is not None else _num(r.get("thstrm_amount"))) is not None: rep.setdefault(rc, {}).setdefault(acct, (val, filed, add is None and acct in _KR_IS and rc in ("11012", "11014")))  # Q2/Q3 IS thstrm_amount is the standalone quarter; thstrm_add_amount and CF thstrm_amount are YTD
            except Exception: failed += 1
        for i, rc in enumerate(_KR_RC):  # flows de-cumulate YTD: Q1, H1 - Q1, 9M - H1, FY - 9M (Q4); a standalone Q2/Q3 IS quarter emits as-is and rolls into YTD; a missing earlier report leaves that quarter out
            for acct, (val, filed, solo) in list((rep.get(rc) or {}).items()):
                name, end, prev = "TotalRevenue" if acct == "Revenue" else acct, f"{yr:04d}-{_Q_END[rc]}", (rep.get(_KR_RC[i - 1]) or {}).get(acct) if i else (0.0, filed, False)
                if acct not in _KR_FLOW or rc == "11011": _emit_pit(by_sym, pit_rows, sym, f"{'annual' if rc == '11011' else 'quarterly'}{name}", end, filed, val, "KRW", obs_utc, "kr-opendart")
                if acct in _KR_FLOW and (solo or prev is not None): _emit_pit(by_sym, pit_rows, sym, f"quarterly{name}", end, filed if solo else max(filed, prev[1]), val if solo else val - prev[0], "KRW", obs_utc, "kr-opendart")
                if solo and prev is not None: rep[rc][acct] = (prev[0] + val, max(filed, prev[1]), False)
                elif solo: del rep[rc][acct]
    return {"provider": "fss_dart", "status": "OK" if failed == 0 else "PARTIAL", "failed": failed, "symbols": by_sym, "pit_rows": pit_rows}
def collect_jp_edinet(targets: Iterable[str] | None = None, *, fetch_fn: Callable[[str, dict[str, str]], bytes] | None = None, today: date | None = None, max_rps: float = 1.5, sleep_fn: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Collect JP EDINET v2 filings (Subscription-Key header only, exclude withdrawn) when EDINET_API_KEY is set."""
    if not (key := os.environ.get("EDINET_API_KEY", "").strip()): return {"provider": "fsa_edinet", "status": "SKIPPED_UNCONFIGURED", "failed": 0, "symbols": {}, "pit_rows": []}
    asof, want, hdrs, get, by_sym, pit_rows, failed, obs_utc, meta_only = (today or datetime.now(timezone.utc).date()), ({str(s).upper() for s in targets} if targets else set()), {"Subscription-Key": key}, fetch_fn or _http_bytes, {}, [], 0, cp.utc_iso(), []
    try:
        sleep_fn(1.0 / max(max_rps, 0.1)); meta = json.loads(get(f"{EDINET_DOCS_URL}?date={asof.isoformat()}&type=2", hdrs).decode("utf-8"))
        for row in meta.get("results") or ():
            if not isinstance(row, dict) or str(row.get("withdrawalStatus") or "0") != "0" or str(row.get("docTypeCode") or "") not in EDINET_DOC_FORMS or not re.fullmatch(r"\d{4,5}", sec_code := str(row.get("secCode") or "").strip()): continue
            sym, filed, end = f"{sec_code[:4]}.T", str(row.get("submitDateTime") or "")[:10], str(row.get("periodEnd") or "").strip()
            if (want and sym not in want) or not (cp.canonical_day(filed) and cp.canonical_day(end) and filed >= end) or str(row.get("currency") or "JPY").upper() != "JPY": continue
            vals = [(acct, val) for skey, acct in (("revenue", "TotalRevenue"), ("gross_profit", "GrossProfit"), ("operating_income", "OperatingIncome"), ("net_income", "NetIncome")) if (val := _num(row.get(skey))) is not None]  # real /documents.json rows are filing metadata only; numbers come from parsed XBRL (type=5) or fixtures, never inferred
            [_emit_pit(by_sym, pit_rows, sym, f"{'annual' if row.get('docTypeCode') == '120' else 'quarterly'}{acct}", end, filed, val, "JPY", obs_utc, "jp-edinet") for acct, val in vals] if vals else meta_only.append({"symbol": sym, "doc_id": str(row.get("docID") or ""), "doc_type": str(row.get("docTypeCode")), "filed": filed, "period_end": end, "basis": "EDINET_METADATA_ONLY_XBRL_PENDING"})
    except Exception: failed += 1
    return {"provider": "fsa_edinet", "status": "OK" if failed == 0 else "PARTIAL", "failed": failed, "symbols": by_sym, "pit_rows": pit_rows, "metadata_only": meta_only}
def collect_asia_filings(root: Path, now: datetime, *, kr_targets: Iterable[Mapping[str, Any]] | Mapping[str, str] = (), jp_targets: Iterable[str] | None = None, kr_fetch: Any = None, jp_fetch: Any = None) -> dict[str, Any]:
    """Run optional KR OpenDART and JP EDINET v2 collectors; return aggregated status and PIT rows."""; day = now.date(); kr, jp = collect_kr_opendart(kr_targets, fetch_fn=kr_fetch, today=day), collect_jp_edinet(jp_targets, fetch_fn=jp_fetch, today=day); merged = {**kr["symbols"]}
    for sym, ser in jp["symbols"].items(): merged[sym] = {**merged.get(sym, {}), **ser}
    return {"collector": "asia_filings", "status": "OK" if kr["failed"] + jp["failed"] == 0 else "PARTIAL", "kr": kr["status"], "jp": jp["status"], "symbols": merged, "pit_rows": [*kr["pit_rows"], *jp["pit_rows"]], "failed": kr["failed"] + jp["failed"]}
CONFIG = ROOT / "config" / "serenity-rules-r4-v1.json"
RPO_MAX_STALE_DAYS, OPS = 200, {">=": operator.ge, "<=": operator.le, ">": operator.gt}
FACT_TAXONOMIES = {*cp.REVENUE_TAGS, ("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit"), ("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"), ("ifrs-full", "CostOfSales"), ("us-gaap", "RevenueRemainingPerformanceObligation"), ("dei", "EntityCommonStockSharesOutstanding"), ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding")}
load_config, config_sha256 = (lambda path=CONFIG: json.loads(path.read_text(encoding="utf-8"))), (lambda path=CONFIG: hashlib.sha256(path.read_bytes()).hexdigest())
ANNUAL_QUARTERLY, FPI_FORMS = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "20-F", "40-F")), frozenset(("20-F", "40-F"))
US_EXCHANGES, SPAC_SIC, FUND_SIC, TRUST_SIC = frozenset(("nasdaq", "nyse", "nyse american", "nyse arca", "cboe", "bats")), frozenset(("6770",)), frozenset(("6722", "6726", "6221")), frozenset(("6792",))
def pit_score_v5_signals(conn: sqlite3.Connection, asof: str, *, max_tier: int = 2) -> list[dict[str, Any]]:
    """score_v5 on the revenue / gross-profit facts known at each filing, dated usable_day(filed) so a rebalance never trades on a same-day filing."""; d, c = _asof_cutoffs(asof); out: list[dict[str, Any]] = []
    rows = conn.execute("SELECT symbol, filed_date, metric, period_end, value, ccy FROM fundamentals_pit WHERE metric IN ('quarterlyTotalRevenue', 'quarterlyGrossProfit') AND tier <= ? AND filed_date <= ? AND period_end <= ? AND observed_at_utc <= ? ORDER BY symbol, filed_date, observed_at_utc, source_id", (int(max_tier), d, d, c)).fetchall()
    for sym, grp in groupby(rows, key=operator.itemgetter(0)):
        known: dict[str, dict[str, dict[str, Any]]] = {}
        for fd, batch in groupby(grp, key=operator.itemgetter(1)):
            [known.setdefault(metric, {}).__setitem__(end, {"asOfDate": end, "currencyCode": ccy, "reportedValue": {"raw": float(val)}}) for _, _, metric, end, val, ccy in batch]; feat = _feature({k: [v[e] for e in sorted(v)] for k, v in known.items()})
            if feat["revenue_yoy"] is not None and (fdd := cp.parse_iso_day(fd)): out.append({"symbol": sym, "filed_date": usable_day(fdd).isoformat(), "score": round(score_v5({k: feat[k] for k in ("quarter_end", "revenue_yoy", "revenue_yoy_prev", "revenue_ttm", "gross_margin")}, symbol=sym)[0], 6), "basis": "PIT_SCORE_V5"})
    return out
SPAC_NAME, FUND_NAME, TRUST_NAME, DERIVATIVE_SUFFIX = re.compile(r"\b(acquisition|merger)\s+(corp(oration)?|co|company|ltd|limited|inc|holdings|partners|[ivx]{1,4}|\d)\b|\bcapital\s+acquisition\b|\bspac\b|\bblank[ \-]check\b", re.I), re.compile(r"\b(etf|etn|fund)\b", re.I), re.compile(r"\b(royalty|grantor|liquidating|bitcoin|ether(eum)?|gold|silver)\s+trust\b", re.I), re.compile(r"[-.](P[A-Z]?|WS[A-Z]?|W[A-Z]?|U|R|RT)$")
WINDOW_DAYS, _DAY, CIK_FILE = 1096, re.compile(r"\d{4}-\d{2}-\d{2}"), re.compile(r"CIK\d{10}\.json")
LEGACY_BUCKETS = ("SPAC_SHELL", "FUND", "TRUST", "NO_LISTING_IN_WINDOW", "OUTSIDE_WINDOW")
BUCKETS = ("NOT_US_LISTED", "OTC_EXCLUDED", "NO_COMMON_LINE", "SPAC_SHELL", "FUND", "TRUST", "NO_COMPANYFACTS", "NOT_YET_FILED_AT_ASOF")
base_form = lambda form: form[:-2] if form.endswith("/A") else form
def usable_day(filed: date) -> date:
    day = filed + timedelta(days=1)
    while day.weekday() >= 5: day += timedelta(days=1)
    return day
def parse_exchange_lines(raw: bytes) -> list[dict[str, Any]]:
    doc = json.loads(raw.decode("utf-8")); fields, data = doc.get("fields"), doc.get("data"); cp.req(isinstance(fields, list) and isinstance(data, list) and {"cik", "ticker", "name", "exchange"} <= set(fields), "SEC_EXCHANGE_LIST_SCHEMA_INVALID"); ci, ti, ni, ei = (fields.index(k) for k in ("cik", "ticker", "name", "exchange")); lines: dict[tuple[int, str], dict[str, Any]] = {}
    for row in data:
        try: cik, ticker = int(row[ci]), str(row[ti] or "").strip().upper()
        except (TypeError, ValueError, IndexError): continue
        if cik > 0 and ticker: lines[(cik, ticker)] = {"cik": cik, "ticker": ticker, "name": str(row[ni] or "").strip(), "exchange": str(row[ei] or "").strip()}
    return [lines[k] for k in sorted(lines)]
filing_index = lambda facts: sorted({(filed, form) for tags in ((facts or {}).get("facts") or {}).values() for tag in tags.values() for rows in (tag.get("units") or {}).values() for r in rows if (form := base_form(str(r.get("form") or ""))) in ANNUAL_QUARTERLY and isinstance(filed := r.get("filed"), str) and _DAY.fullmatch(filed)})
is_derivative, structural_bucket, _filer = (lambda ticker, siblings: bool(DERIVATIVE_SUFFIX.search(ticker)) or (len(ticker) == 5 and ticker[-1] in "WUR" and ticker[:-1] in set(siblings))), (lambda name, sic: "SPAC_SHELL" if sic in SPAC_SIC or (not sic and SPAC_NAME.search(name)) else ("FUND" if sic in FUND_SIC or FUND_NAME.search(name) else ("TRUST" if sic in TRUST_SIC or TRUST_NAME.search(name) else None))), (lambda usable: (last := max(f for f, _ in usable)) and ("FPI" if {form for f, form in usable if f == last} <= FPI_FORMS else "DOMESTIC"))
def legacy_members(asof: date, legacy: Iterable[dict[str, Any]], current_tickers: set[str], filings: dict[int, list[tuple[str, str]] | None], sic: dict[int, str | None], listing: dict[int, str | None] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    out, buckets, reused, name_only = [], Counter(), 0, 0; rows, floor, listing = sorted(legacy, key=lambda x: x["cik"]), (asof - timedelta(days=WINDOW_DAYS)).isoformat(), listing or {}
    for row in rows:
        cik, ticker = row["cik"], (row.get("ticker") or "").upper(); b = structural_bucket(row.get("name") or "", sic.get(cik))
        if b is None and cik in listing and (listing[cik] is None or listing[cik] < floor): b = "NO_LISTING_IN_WINDOW"
        usable = [(f, form) for f, form in filings.get(cik) or [] if f >= floor and usable_day(date.fromisoformat(f)) <= asof]
        if b is None and not usable: b = "OUTSIDE_WINDOW"
        if b: buckets[b] += 1; name_only += b == "SPAC_SHELL" and sic.get(cik) not in SPAC_SIC; continue
        own = bool(row.get("own")); reused += ticker in current_tickers and not own; out.append({"cik": cik, "name": row.get("name") or "", "filer": _filer(usable), "lines": [ticker] if ticker and (own or ticker not in current_tickers) else [], "bt": True, **({"own": True} if own else {}), **({"xd": listing[cik]} if listing.get(cik) else {})})
    counts = {"n_total": len(rows), "n_members": len(out), "buckets": {b: buckets[b] for b in LEGACY_BUCKETS}, "no_ticker": sum(not m["lines"] for m in out), "ticker_reused": reused, "own_ticker_unlisted": sum(bool(m.get("own")) for m in out), "spac_name_only": name_only}; assert counts["n_total"] == counts["n_members"] + sum(counts["buckets"].values()); return out, counts
def build(asof: date, lines: list[dict[str, Any]], filings: dict[int, list[tuple[str, str]] | None], sic: dict[int, str | None], legacy: Iterable[dict[str, Any]] = (), listing: dict[int, str | None] | None = None) -> dict[str, Any]:
    by_cik: dict[int, list[dict[str, Any]]] = {}; [by_cik.setdefault(line["cik"], []).append(line) for line in lines]; members, buckets, deriv_drop, spac_name_only, unlisted = [], Counter(), 0, 0, []
    for cik in sorted(by_cik):
        group = sorted(by_cik[cik], key=lambda x: x["ticker"]); name = group[0]["name"]
        if not (listed := [x for x in group if x["exchange"].lower() in US_EXCHANGES]): buckets["OTC_EXCLUDED" if any(x["exchange"].lower().startswith("otc") for x in group) else "NOT_US_LISTED"] += 1; every = [x["ticker"] for x in group]; unlisted.append({"cik": cik, "ticker": ([t for t in every if not is_derivative(t, every)] or every)[0], "name": name, "own": True}); continue
        tickers = [x["ticker"] for x in listed]; common = [t for t in tickers if not is_derivative(t, tickers)]; deriv_drop += len(tickers) - len(common)
        if not common: buckets["NO_COMMON_LINE"] += 1; continue
        if b := structural_bucket(name, sic.get(cik)): buckets[b] += 1; spac_name_only += b == "SPAC_SHELL" and sic.get(cik) not in SPAC_SIC; continue
        if (idx := filings.get(cik)) is None: buckets["NO_COMPANYFACTS"] += 1; continue
        if not (usable := [(f, form) for f, form in idx if usable_day(date.fromisoformat(f)) <= asof]): buckets["NOT_YET_FILED_AT_ASOF" if idx else "NO_COMPANYFACTS"] += 1; continue
        members.append({"cik": cik, "name": name, "filer": _filer(usable), "lines": common})
    receipt = {"asof": asof.isoformat(), "n_total": len(by_cik), "n_eligible": len(members), "buckets": {b: buckets[b] for b in BUCKETS}, "lines_eligible": sum(len(m["lines"]) for m in members), "multi_line_ciks": sum(len(m["lines"]) > 1 for m in members), "derivative_lines_dropped": deriv_drop, "spac_name_only": spac_name_only, "survivorship": "CURRENT_LIST_PLUS_FULL_INDEX_PLUS_UNLISTED_AS_BACKTEST_ONLY", "sic_basis": "CURRENT_SUBMISSIONS"}; assert receipt["n_total"] == receipt["n_eligible"] + sum(receipt["buckets"].values()); bt, receipt["legacy"] = legacy_members(asof, [x for x in legacy if x["cik"] not in by_cik] + unlisted, {x["ticker"] for x in lines}, filings, sic, listing); return {"asof": asof.isoformat(), "members": members + bt, "receipt": receipt}
def pit_facts(facts: dict[str, Any], asof: str) -> dict[str, Any]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for taxonomy, tag in FACT_TAXONOMIES:
        if (node := facts.get("facts", {}).get(taxonomy, {}).get(tag)) and (units := {u: rows for u, raw in node.get("units", {}).items() if (rows := [r for r in raw if str(r.get("filed", "9999")) <= asof])}): out.setdefault(taxonomy, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}
def features(facts: dict[str, Any], cik: int, asof: str, *, offerings_12m: int | None = None, late_notices_12m: int | None = None) -> dict[str, Any] | None:
    import bottleneck_top20_v3 as top20
    if (fund := top20.sec_fundamentals("", cik, pit_facts(facts, asof))) is None: return None
    prev, rpo = fund.get("revenue_yoy_prev"), fund["rpo_yoy"] if fund.get("rpo_end") and (date.fromisoformat(fund["quarter_end"]) - date.fromisoformat(fund["rpo_end"])).days <= RPO_MAX_STALE_DAYS else None; return {"asof": asof, "quarter_end": fund["quarter_end"], "filed": fund["filed"], "revenue_yoy": fund["revenue_yoy"], "revenue_yoy_prev": prev, "revenue_acceleration": None if prev is None else fund["revenue_yoy"] - prev, "gross_margin_change": fund["gross_margin_change"], "rpo_yoy": rpo, "shares_yoy": fund["shares_yoy"], "offerings_12m": offerings_12m, "late_notices_12m": late_notices_12m, "capture_score": round(top20.capture_score({**fund, "rpo_yoy": rpo})[0], 4)}
evaluate, run, output_sha256 = (lambda feats, cfg=None: (lambda c: {"rules": {r["id"]: "UNKNOWN" if (v := None if feats is None else feats.get(r["input"])) is None else ("PASS" if OPS[r["op"]](v, r["threshold"]) else "FAIL") for r in c["rules"] if r["status"] == "COMPUTABLE_SEC"}, "capture_score": None if feats is None else feats["capture_score"], "killers": [] if feats is None or not feats.get("late_notices_12m") else ["LATE_FILING_NOTICE"]})(cfg or load_config())), (lambda sec_inputs, cfg=None: (lambda c: [{"cik": row["cik"], "asof": row["asof"], **evaluate(row["features"], c)} for row in sec_inputs])(cfg or load_config())), (lambda result: hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest())
VERSION, WINDOW_YEARS, REFRESH_DAYS = 2, 6, 7
SCAN_RULES, RECORD_FILE, CONCEPTS = ("R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R04_RPO_GROWTH_20"), re.compile(r"CIK(\d{10})\.json\.gz"), cp.PIT_CONCEPTS
def compact_facts(facts: dict[str, Any], today: date) -> dict[str, Any]:
    floor, out = (today - timedelta(days=int(365.25 * WINDOW_YEARS))).isoformat(), {}
    for tax, tag in sorted(CONCEPTS):
        if not (node := ((facts.get("facts") or {}).get(tax) or {}).get(tag)): continue
        units = {}
        for unit, rows in (node.get("units") or {}).items():
            first: dict[tuple[str, str], dict[str, Any]] = {}
            for r in rows:
                end, filed = r.get("end"), r.get("filed")
                if not (isinstance(end, str) and isinstance(filed, str) and filed >= end >= floor and cp.finite_float(r.get("val")) is not None): continue
                key = (r.get("start") or "", end)
                if key not in first or (filed, str(r.get("val"))) < (first[key]["filed"], str(first[key]["val"])): first[key] = {**({"start": r["start"]} if r.get("start") else {}), "end": end, "val": r["val"], "filed": filed, "form": r.get("form") or ""}
            if first: units[unit] = [first[k] for k in sorted(first)]
        if units: out.setdefault(tax, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}
def record(facts: dict[str, Any], cik: int, today: date, src_mtime_ns: int | None = None) -> dict[str, Any]:
    compact, floor = compact_facts(facts, today), (today - timedelta(days=int(365.25 * WINDOW_YEARS))).isoformat(); index, rules, capture = [list(x) for i, x in enumerate(filing_index(facts)) if i == 0 or x[0] >= floor], {}, None
    if index:
        try: verdict = evaluate(features(compact, cik, today.isoformat())); rules, capture = {k: v for k, v in verdict["rules"].items() if k in SCAN_RULES}, verdict["capture_score"]
        except (KeyError, TypeError, ValueError, ArithmeticError): pass
    return {"v": VERSION, "cik": cik, "at": today.isoformat(), "m": src_mtime_ns, "i": index, "r": rules, "c": capture, "facts": compact["facts"]}
path = lambda store_dir, cik: store_dir / f"CIK{cik:010d}.json.gz"
write, read = (lambda store_dir, rec: (t := path(store_dir, rec["cik"]), cp.atomic_write_gzip_json(t, rec), t.stat().st_size)[2]), (lambda store_dir, cik, *, min_version=1: rec if isinstance(rec := cp.safe_read_gzip_json(path(store_dir, cik)), dict) and isinstance(v := rec.get("v"), int) and not isinstance(v, bool) and min_version <= v <= VERSION else None)
def listing(store_dir: Path) -> dict[int, float]:
    try: return {int(m.group(1)): e.stat().st_mtime for e in os.scandir(store_dir) if e.is_file() and (m := RECORD_FILE.fullmatch(e.name))}
    except OSError: return {}
scan_all = lambda store_dir: {f"{cik:010d}": {"v": rec["v"], "i": rec["i"], "r": rec["r"], "c": rec["c"], "at": rec["at"]} for cik in listing(store_dir) if (rec := read(store_dir, cik))}
HORIZONS, BENCHMARKS, PRIMARY, SLIPPAGE_BPS, PRICE_SLACK_DAYS, GPS_TRACK, SEVERE_LOSS = (30, 90, 180, 365), ("ACWI", "SPY", "QQQ"), "ACWI", {"US": 20.0, "NONUS": 40.0}, 7, {"track": "WORKBENCH_LOCAL_ONLY", "public_kv": False}, -0.25
settle_option, append_v4_ledger, load_v4_ledger, score_v4_ledger = sc.v4_option_pnl, sc.append_v4_ledger, sc.load_v4_ledger, sc.score_v4_ledger
_d = lambda v: v if isinstance(v, date) else cp.parse_iso_day(v)
slippage_bps = lambda symbol, market=None: SLIPPAGE_BPS["US" if (market or ("US" if "." not in str(symbol) else "NONUS")) == "US" else "NONUS"]
class _PTDict(dict): pass
_score, _canon, _tupled = (lambda s: cp.finite_float(s.get("score"))), (lambda s: json.dumps(s, sort_keys=True, ensure_ascii=True, default=str)), (lambda prices: prices if isinstance(prices, _PTDict) else _PTDict({k: tuple(tuple(r) if type(r) is list else r for r in v) if type(v) is list else v for k, v in prices.items()}))
_IDX: dict[int, tuple[Any, list[date], list[float]]] = {}
_IDX_ROWS, _MAX_IDX_ROWS, _IDX_LOCK = [0], 5_000_000, threading.Lock()
def _index(series: Any) -> tuple[list[date], list[float]]:
    # C-speed == against the snapshot sees appends, row/cell edits and reorders, so a mutated or recycled-id series is re-indexed, never served stale.
    view = (*series, *series.values()) if isinstance(series, dict) else series if type(series) in (list, tuple) else None
    if view is not None and (hit := _IDX.get(id(series))) and hit[0] == view: return hit[1], hit[2]
    rows = series.items() if isinstance(series, dict) else series or ()
    try: ok = view is not None and set(map(len, rows)) == {2} and all(ds := list(map(cp._DAY_CACHE.get, map(operator.itemgetter(0), rows)))) and set(map(type, cs := list(map(operator.itemgetter(1), rows)))) == {float} and min(cs) > 0.0 and math.isfinite(sum(cs))
    except Exception: ok = False  # C-speed build only for pair rows of memoized ISO days and finite positive floats
    if ok and ds[0] > ds[-1]: ds.reverse(); cs.reverse()  # newest-first feeds index without a sort
    if not (ok and all(map(operator.lt, ds, ds[1:]))):
        first: dict[date, float] = {}
        for d, c in rows:
            if (dd := _d(d)) and (cc := cp.pos_float(c)) and dd not in first: first[dd] = cc  # first valid row wins a duplicate day
        ds = sorted(first); cs = [first[d] for d in ds]
    if view is not None and len(ds) <= _MAX_IDX_ROWS:  # an oversized series is indexed on the fly and never cached
        with _IDX_LOCK:  # writers only; the dict.get hit check above is atomic
            _IDX_ROWS[0] = (_IDX_ROWS[0] - len((_IDX.pop(id(series), None) or (0, ()))[1])) if _IDX else 0; _IDX[id(series)] = (view if isinstance(series, dict) else type(series)([r[:] if type(r) is list else r if type(r) is tuple else copy.copy(r) for r in series]), ds, cs); _IDX_ROWS[0] += len(ds)  # this series' stale entry leaves before eviction, so re-indexing never evicts a neighbor
            while _IDX and (len(_IDX) > 16384 or _IDX_ROWS[0] > _MAX_IDX_ROWS): _IDX_ROWS[0] -= len(_IDX.pop(next(iter(_IDX)))[1])  # evict oldest only; the fresh entry is newest and fits alone
    return ds, cs
_latest_close = lambda series, hi, lo=None: (lambda ds, cs: (lambda i: (ds[i], cs[i]) if i >= 0 and (lo is None or ds[i] > lo) else None)(bisect.bisect_right(ds, hi) - 1))(*_index(series))
price_at = lambda series, day, slack=PRICE_SLACK_DAYS: b[1] if (b := _latest_close(series, day)) and (day - b[0]).days <= slack else None
def _vis_step(best: dict[str, list[Any]], k: str, f: date, sc: float, s: dict[str, Any]) -> None:
    if (cur := best.get(k)) is None or f > cur[0] or (f == cur[0] and sc > cur[1]): best[k] = [f, sc, None, s]
    elif f == cur[0] and sc == cur[1]:
        if cur[2] is None: cur[2] = _canon(cur[3])
        if (nc := _canon(s)) > cur[2]: best[k] = [f, sc, nc, s]
def pit_visible(signals: Iterable[dict[str, Any]], rebalance: date) -> tuple[dict[str, dict[str, Any]], int]:
    best: dict[str, list[Any]] = {}; future = 0
    for s in signals:
        if (sc := _score(s)) is None: continue
        if (f := _d(s.get("filed_date"))) is None or f > rebalance: future += 1
        else: _vis_step(best, str(s["symbol"]).upper(), f, sc, s)
    return {k: v[3] for k, v in best.items()}, future
def _sweep_visible(signals: Iterable[dict[str, Any]], rbs: Sequence[date]) -> dict[date, tuple[dict[str, dict[str, Any]], int]]:
    """Compute exact PIT-visible snapshot per sorted rebalance via single O(N log N) sweep."""; valid, bad_f = [], 0
    for s in signals:
        if (sc := _score(s)) is None: continue
        if (f := _d(s.get("filed_date"))) is None: bad_f += 1
        else: valid.append((f, sc, s))
    valid.sort(key=operator.itemgetter(0)); best: dict[str, list[Any]] = {}; ptr, n, out = 0, len(valid), {}
    for rb in sorted(rbs):
        if rb in out: continue
        while ptr < n and valid[ptr][0] <= rb: f, sc, s = valid[ptr]; ptr += 1; _vis_step(best, str(s["symbol"]).upper(), f, sc, s)
        out[rb] = ({k: v[3] for k, v in best.items()}, bad_f + (n - ptr))
    return out
def _px_lookup(prices: dict[str, Any], px_idx: dict[str, tuple[list[date], list[float]]] | None = None): """Memoize sorted date/close indices once per symbol within a single immutable backtest run."""; idx = {} if px_idx is None else px_idx; get = lambda sym: idx[sym] if sym in idx else idx.setdefault(sym, _index(prices.get(sym) or ())); return idx, (lambda sym, hi, slack=PRICE_SLACK_DAYS: p[1][i] if (i := bisect.bisect_right((p := get(sym))[0], hi) - 1) >= 0 and (hi - p[0][i]).days <= slack else None), (lambda sym, lo, hi: p[1][i] if (i := bisect.bisect_right((p := get(sym))[0], hi) - 1) >= 0 and p[0][i] > lo else None)
_dl_row = lambda v: (_d(v.get("date")), cp.finite_float(v.get("return"))) if isinstance(v, Mapping) else None
_act_rows = lambda rows: [(ad, cp.pos_float(a.get("split_factor", 1.0)) or 1.0, cp.finite_float(a.get("cash", 0.0)) or 0.0) for a in sorted(rows, key=lambda x: (_d(x.get("date")) or date.min, _canon(x))) if (ad := _d(a.get("date")))]
_prep_meta = lambda delistings, actions: ({k: r for k, v in (delistings or {}).items() if (r := _dl_row(v)) is not None}, {k: _act_rows(v) for k, v in (actions or {}).items()})
def _pos_ret(sym: str, entry_day: date, exit_day: date, market: str | None, p_at: Any, p_in: Any, dl_row: tuple[date | None, float | None] | None, act_rows: Sequence[tuple[date, float, float]], dflt: float | None = None, last_day: date | None = None) -> float | None:
    if (entry := p_at(sym, entry_day)) is None: return None
    dd, dlr = dl_row if dl_row else (None, None); end, dlr = exit_day, dflt if dlr is None else dlr
    if dd and dd <= entry_day: return None
    if dd and dd <= exit_day: last, end = p_at(sym, dd, 30) or p_in(sym, entry_day, dd), dd; stock_gross = (last / entry) * (1 + (dlr if dlr is not None else 0.0)) if last else 1 + (dlr if dlr is not None else -1.0)
    elif (ex := p_at(sym, exit_day)) is None:
        if dflt is None or last_day is None or exit_day > last_day or p_in(sym, exit_day, last_day) is not None or (last := p_in(sym, entry_day, exit_day)) is None: return None
        stock_gross = last / entry * (1 + dflt)  # the name stopped trading mid-window while the market kept pricing: default delisting return, never silently dropped (survivorship)
    else: stock_gross = ex / entry
    sf_prod, cash_sum = 1.0, 0.0
    for ad, sf, csh in act_rows:
        if entry_day < ad <= end: sf_prod *= sf; cash_sum += csh
    s = slippage_bps(sym, market) / 1e4; return max(stock_gross * sf_prod + cash_sum / entry, 0.0) * (1 - s) / (1 + s) - 1
def position_return(symbol: str, entry_day: date, exit_day: date, prices: dict[str, Any], *, market: str | None = None, delistings: dict[str, Any] | None = None, actions: dict[str, list[dict[str, Any]]] | None = None) -> float | None: _, p_at, p_in = _px_lookup(prices); return _pos_ret(symbol, entry_day, exit_day, market, p_at, p_in, _dl_row((delistings or {}).get(symbol)), _act_rows((actions or {}).get(symbol, ())))
_sd = lambda xs, *, zero_mean=False: None if len(xs) < 2 else (lambda m: math.sqrt(v) if (v := sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) > 0 else None)(0.0 if zero_mean else sum(xs) / len(xs))
def _metrics(ws: list[dict[str, Any]], h: int, benchmarks: tuple[str, ...] = BENCHMARKS, *, rf_h: float = 0.0) -> dict[str, Any]:
    if not ws: return {"n": 0}
    primary, r, ann = (PRIMARY if PRIMARY in benchmarks else (benchmarks[0] if benchmarks else None)), [w["port"] for w in ws], math.sqrt(365 / h); m, sd, down, eq, peak, mdd = sum(r) / len(r), _sd(r), _sd([min(x - rf_h, 0.0) for x in r], zero_mean=True), 1.0, 1.0, 0.0
    for x in r: eq *= 1 + x; peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
    alpha, wins = {b: round(sum(a) / len(a), 6) for b in benchmarks if (a := [w["alpha"][b] for w in ws if b in w["alpha"]])}, [int(w["alpha"].get(primary, w["port"]) > 0) for w in ws]; return {"n": len(r), "mean_return": round(m, 6), "alpha_vs": alpha, "win_rate": round(sum(wins) / len(wins), 4), "sharpe": round((m - rf_h) / sd * ann, 4) if sd else None, "sortino": round((m - rf_h) / down * ann, 4) if down else None, "max_drawdown": round(mdd, 6)}
_turnover = lambda books: round(sum(steps) / len(steps), 4) if (steps := [len(set(b) - set(a)) / len(b) for (_, a), (_, b) in zip(books, books[1:]) if b]) else None
def _avg_ranks(vals: Sequence[float]) -> list[float]:
    ranks, i = [0.0] * len(vals), 0
    for _, grp in itertools.groupby(sorted(range(len(vals)), key=vals.__getitem__), key=vals.__getitem__): g = list(grp); [ranks.__setitem__(k, i + (len(g) + 1) / 2.0) for k in g]; i += len(g)
    return ranks
_spearman_ic = lambda xs, ys: None if len(xs) < 2 or len(xs) != len(ys) else (lambda rx, ry: (lambda mx, my: (lambda dx, dy: sum(a * b for a, b in zip(dx, dy)) / den if (den := math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))) > 0 else None)([a - mx for a in rx], [b - my for b in ry]))(sum(rx) / len(rx), sum(ry) / len(ry)))(_avg_ranks(xs), _avg_ranks(ys))
def staggered_max_drawdown(windows: Sequence[Mapping[str, Any]], horizon_days: int, rebalance_step_days: int = 30, *, as_of: date | None = None) -> float | None:
    h, step = max(1, int(horizon_days)), max(1, int(rebalance_step_days)); sleeves = [(rb, ex, ret) for idx, w in enumerate(windows) if (ret := cp.finite_float(w.get("port"))) is not None and (rb := _d(w.get("rebalance")) or (date(2000, 1, 1) + timedelta(days=idx * step))) and (ex := _d(w.get("exit_day")) or (rb + timedelta(days=h))) and (as_of is None or ex <= as_of) and ex > rb]
    if not sleeves: return None
    sleeves.sort(key=lambda t: (t[0], t[1])); pts, eq, peak, mdd = sorted({d for rb, ex, _ in sleeves for d in (rb, ex)}), 1.0, 1.0, 0.0
    for d0, d1 in zip(pts, pts[1:]):
        if (dt := (d1 - d0).days) > 0 and (act := [(max(1.0 + r, 0.0) ** (dt / dur) - 1.0) if 1.0 + r > 0 else (-dt / dur) for rb, ex, r in sleeves if rb <= d0 and d1 <= ex for dur in ((ex - rb).days,)]): eq = max(0.0, eq * (1.0 + sum(act) / len(act))); peak = max(peak, eq); mdd = min(mdd, eq / peak - 1.0) if peak > 0 else mdd
    return round(max(-1.0, min(0.0, mdd)), 6)
def newey_west_sharpe(returns: Sequence[float], lag: int, ann_factor: float) -> dict[str, float | None]:
    xs = [float(x) for x in returns if cp.finite_float(x) is not None]; n = len(xs)
    if n < 2 or cp.pos_float(ann_factor) is None: return {"sharpe_hac": None, "se_hac": None, "se_iid": None, "n_eff": float(n)}
    L, mean = min(max(0, int(lag)), n - 1), sum(xs) / n; devs = [x - mean for x in xs]; gamma = [sum(devs[t] * devs[t - l] for t in range(l, n)) / n for l in range(L + 1)]; g0 = gamma[0]; se_iid = math.sqrt((sum(d * d for d in devs) / (n - 1)) / n); se_hac = max(se_iid, math.sqrt(max(g0 + 2.0 * sum((1.0 - l / (L + 1.0)) * gamma[l] for l in range(1, L + 1)), 1e-12) / n))
    if g0 <= 0: return {"sharpe_hac": None, "se_hac": round(se_hac, 6), "se_iid": round(se_iid, 6), "n_eff": float(n)}
    n_eff = min(float(n), n / (1.0 + 2.0 * sum((1.0 - l / (L + 1.0)) * max(0.0, gamma[l] / g0) for l in range(1, L + 1)))); return {"sharpe_hac": round((mean / (se_hac * math.sqrt(n))) * float(ann_factor), 4), "se_hac": round(se_hac, 6), "se_iid": round(se_iid, 6), "n_eff": round(n_eff, 4)}
def deflated_sharpe_ratio(sharpe_hat: float, n_eff: float, skew: float, kurt: float, n_trials: int = 6) -> float:
    if any(cp.finite_float(v) is None for v in (sharpe_hat, n_eff, skew, kurt)) or n_eff < 2.0 or n_trials < 1: return 0.0
    sr, emc, nd = float(sharpe_hat), 0.5772156649015329, NormalDist(); sr0 = 0.0 if n_trials <= 1 else ((1.0 - emc) * nd.inv_cdf(1.0 - 1.0 / n_trials) + emc * nd.inv_cdf(1.0 - 1.0 / (n_trials * math.e))) / math.sqrt(max(float(n_eff) - 1.0, 1.0)); z = (sr - sr0) * math.sqrt(float(n_eff) - 1.0) / math.sqrt(max(1e-12, 1.0 - float(skew) * sr + ((float(kurt) - 1.0) / 4.0) * (sr * sr))); return round(max(0.0, min(1.0, 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))))), 6)
def top_bottom_decile_spread(signals: Iterable[dict[str, Any]], prices: dict[str, Any], rebalances: Iterable[Any], horizon_days: int, as_of: date | None = None, *, delistings: dict[str, Any] | None = None, actions: dict[str, list[dict[str, Any]]] | None = None, _vis: dict[date, tuple[dict[str, dict[str, Any]], int]] | None = None, _px: dict[str, tuple[list[date], list[float]]] | None = None, _dl: dict[str, tuple[date | None, float | None]] | None = None, _act: dict[str, list[tuple[date, float, float]]] | None = None) -> dict[str, float | int | None]:
    h_days, rbs = int(horizon_days), [rb for rb in sorted(d for d in map(_d, rebalances) if d and (as_of is None or d <= as_of)) if as_of is None or rb + timedelta(days=int(horizon_days)) <= as_of]; vis_map = _vis if _vis is not None else _sweep_visible(signals, rbs); _, p_at, p_in = _px_lookup(prices, _px); dl_idx, act_idx = (_dl, _act) if _dl is not None and _act is not None else _prep_meta(delistings, actions); spreads, ics = [], []
    for rb in rbs:
        exit_day = rb + timedelta(days=h_days); items = [(sc_v, sym, ret) for sym, row in vis_map[rb][0].items() if (ret := _pos_ret(sym, rb, exit_day, row.get("market"), p_at, p_in, dl_idx.get(sym), act_idx.get(sym, ()))) is not None and (sc_v := _score(row)) is not None]
        if len(items) < 2: continue
        items.sort(key=lambda t: (-t[0], t[1])); k = max(1, len(items) // 10); spreads.append(sum(r for _, _, r in items[:k]) / k - sum(r for _, _, r in items[-k:]) / k)
        if (ic := _spearman_ic([t[0] for t in items], [t[2] for t in items])) is not None: ics.append(ic)
    return {"spread_1_10": round(sum(spreads) / len(spreads), 6) if spreads else None, "rank_ic": round(sum(ics) / len(ics), 4) if ics else None, "n_rebalances": len(spreads)}
def calibrate_kelly_v5(raw_kelly: float, oos_stats: Mapping[str, Any] | None, regime: str = "POSITIVE_CASHFLOW", vetoes: Sequence[str] = ()) -> float: rk = cp.finite_float(raw_kelly); stats = oos_stats or {}; n_eff, dsr = cp.finite_float(stats.get("n_eff")) or 0.0, cp.finite_float(stats.get("dsr")) or 0.0; return 0.0 if regime not in ("POSITIVE_CASHFLOW", "IMPLIED_EXPECTATION_ONLY") or any(True for _ in (vetoes or ())) or rk is None or rk <= 0 else (min(0.02, round(0.25 * rk * (0.15 if n_eff < 12 else 0.20 + 0.10 * max(0.0, dsr)), 4)) if n_eff < 12 or dsr <= 0.50 else min(0.05 if regime == "IMPLIED_EXPECTATION_ONLY" else 0.15, round(0.25 * rk * min(1.0, dsr), 4)))
_moments = lambda xs: (0.0, 3.0) if (n := len(xs)) < 4 else (lambda m: (lambda m2: (sum((x - m) ** 3 for x in xs) / n / (m2 ** 1.5), sum((x - m) ** 4 for x in xs) / n / (m2 ** 2)) if m2 > 0 else (0.0, 3.0))(sum((x - m) ** 2 for x in xs) / n))(sum(xs) / n)
def _hac_calibration_for(h: int, ws: list[dict[str, Any]], signals: list[dict[str, Any]], prices: dict[str, Any], rbs_used: list[date], pending: int, as_of: date | None, delistings: dict[str, Any] | None, actions: dict[str, list[dict[str, Any]]] | None, n_trials: int = 6, *, _vis=None, _px=None, _dl=None, _act=None, rf_h: float = 0.0, mdd_override: float | None = None) -> dict[str, Any]:
    if not ws: return {"n": 0, "n_eff": 0.0, "sharpe_hac": None, "se_hac": None, "se_iid": None, "dsr": 0.0, "staggered_max_drawdown": None, "spread_1_10": None, "rank_ic": None, "calibration_status": "INSUFFICIENT_OOS_HISTORY", "pending_windows_withheld": pending}
    rb_days = sorted({_d(w["rebalance"]) for w in ws if _d(w.get("rebalance"))}); gaps = [(b - a).days for a, b in zip(rb_days, rb_days[1:]) if (b - a).days > 0]; step = sorted(gaps)[len(gaps) // 2] if gaps else 30; rets = [w["port"] - rf_h for w in ws]; lag = max(0, math.ceil(h / max(1, step)) - 1); nw = newey_west_sharpe(rets, lag=lag, ann_factor=math.sqrt(365.0 / max(1, step))); skew, kurt = _moments(rets); n_eff, sd_iid = nw["n_eff"] or 0.0, _sd(rets); dsr = round(deflated_sharpe_ratio((sum(rets) / len(rets)) / sd_iid, n_eff, skew, kurt, n_trials=n_trials), 4) if nw["sharpe_hac"] is not None and sd_iid and n_eff >= 2 else 0.0; dec = top_bottom_decile_spread(signals, prices, rbs_used, h, as_of=as_of, delistings=delistings, actions=actions, _vis=_vis, _px=_px, _dl=_dl, _act=_act); return {"n": len(ws), "lag": lag, "step_days": step, **nw, "dsr": dsr, "staggered_max_drawdown": mdd_override if mdd_override is not None else staggered_max_drawdown(ws, h, step, as_of=as_of), "spread_1_10": dec["spread_1_10"], "rank_ic": dec["rank_ic"], "calibration_status": "INSUFFICIENT_OOS_HISTORY" if n_eff < 12 else ("DSR_UNCONFIRMED" if dsr <= 0.50 else "CALIBRATED"), "pending_windows_withheld": pending}
def run_pit_backtest(signals: list[dict[str, Any]], prices: dict[str, Any], rebalances: Iterable[Any], *, as_of: date | None = None, top_n: int = 20, horizons: tuple[int, ...] = HORIZONS, benchmarks: tuple[str, ...] = BENCHMARKS, delistings: dict[str, Any] | None = None, actions: dict[str, list[dict[str, Any]]] | None = None, n_trials: int = 6, strict_next_day: bool = False, fx_series: Mapping[str, Any] | None = None, default_delist_return: float | None = None, risk_free_annual: float = 0.0, daily_mtm_mdd: bool = False) -> dict[str, Any]:
    """strict_next_day enters on each name's first trading day after the rebalance; fx_series (symbol -> [[day, usd_per_unit]]) turns local returns into USD; default_delist_return prices a name that stops trading mid-window; daily_mtm_mdd swaps the staggered MDD for a daily mark-to-market NAV path."""
    rbs = sorted(d for d in map(_d, rebalances) if d and (as_of is None or d <= as_of)); vis_map, (px_idx, p_at, p_in), (dl_idx, act_idx) = _sweep_visible(signals, rbs), _px_lookup(prices), _prep_meta(delistings, actions); windows, books, pending_by_h, rbs_by_h, win_by_h, withheld = [], [], {h: 0 for h in horizons}, {h: [] for h in horizons}, {h: [] for h in horizons}, 0
    fx_at, paths_by_h, rf_of = _px_lookup(fx_series or {})[1], {h: [] for h in horizons}, (lambda h: (1.0 + float(risk_free_annual)) ** (h / 365.0) - 1.0); last_day = max((ds[-1] for v in prices.values() if (ds := _index(v)[0])), default=None) if default_delist_return is not None else None
    nxt = lambda sym, d: ds[i] if (i := bisect.bisect_right(ds := _index(prices.get(sym) or ())[0], d)) < len(ds) else None  # noqa: E731
    for rb in rbs:
        vis, fut = vis_map[rb]; withheld += fut; picks = sorted(vis.values(), key=lambda s: (-(_score(s) or 0.0), str(s["symbol"]).upper()))[:top_n]; rb_iso = rb.isoformat()
        if any(_d(p["filed_date"]) > rb for p in picks): raise ValueError("PIT_VIOLATION")
        books.append((rb, [str(p["symbol"]).upper() for p in picks]))
        for h in horizons:
            exit_day = rb + timedelta(days=h)
            if as_of and exit_day > as_of: pending_by_h[h] += 1; continue
            rbs_by_h[h].append(rb); legs = [(sym, ent, (1.0 + x) * ((f1 / f0) if fx_series and (f0 := fx_at(sym, ent, 10)) and (f1 := fx_at(sym, exit_day, 10)) else 1.0) - 1.0) for p in picks for sym in (str(p["symbol"]).upper(),) if (ent := nxt(sym, rb) if strict_next_day else rb) is not None and ent < exit_day and (x := _pos_ret(sym, ent, exit_day, p.get("market"), p_at, p_in, dl_idx.get(sym), act_idx.get(sym, ()), default_delist_return, last_day)) is not None]
            if not (rets := [x for _, _, x in legs]): continue
            (paths_by_h[h].append(_mtm_path(legs, rb, exit_day, p_at, prices)) if daily_mtm_mdd else None); port, bench = sum(rets) / len(rets), {b: (s1 / s0 - 1 if (s0 := p_at(b, e if strict_next_day and (e := nxt(b, rb)) is not None and e < exit_day else rb)) and (s1 := p_at(b, exit_day)) else None) for b in benchmarks}; w = {"rebalance": rb_iso, "horizon": h, "n": len(rets), "n_severe": sum(x < SEVERE_LOSS for x in rets), "port": round(port, 6), "bench": bench, "alpha": {b: round(port - v, 6) for b, v in bench.items() if v is not None}}; windows.append(w); win_by_h[h].append(w)
    return {**GPS_TRACK, "schema": "workbench-pit-backtest-v1", "pit_rule": "filed_date <= rebalance_date", "future_signals_withheld": withheld, "slippage_bps": dict(SLIPPAGE_BPS), "benchmarks": list(benchmarks), "turnover": _turnover(books), "horizons": {str(h): _metrics(win_by_h[h], h, tuple(benchmarks), rf_h=rf_of(h)) for h in horizons}, "hac_calibration": {str(h): _hac_calibration_for(h, win_by_h[h], signals, prices, rbs_by_h[h], pending_by_h[h], as_of, delistings, actions, n_trials, _vis=vis_map, _px=px_idx, _dl=dl_idx, _act=act_idx, rf_h=rf_of(h), mdd_override=_mtm_mdd(paths_by_h[h]) if daily_mtm_mdd else None) for h in horizons}, "windows": windows, **({"entry_rule": "NEXT_TRADING_DAY" if strict_next_day else "REBALANCE_DAY", "fx": "USD_HISTORICAL" if fx_series else "LOCAL", "default_delist_return": default_delist_return, "risk_free_annual": risk_free_annual, "mdd_basis": "DAILY_MTM" if daily_mtm_mdd else "STAGGERED"} if strict_next_day or fx_series or default_delist_return is not None or risk_free_annual or daily_mtm_mdd else {})}
def _mtm_path(legs: list[tuple[str, date, float]], start: date, exit_day: date, p_at: Any, prices: dict[str, Any]) -> list[tuple[date, float]]:
    """One sleeve's equal-weight daily NAV; interior marks are local close / entry close, the exit mark is the realized (USD, slippage, delisting) return."""  # shortcut: interior marks skip FX and corporate actions, upgrade if intra-window MDD must be USD-exact
    base = {sym: p_at(sym, ent) for sym, ent, _ in legs}; days = sorted({d for sym, ent, _ in legs for d in _index(prices.get(sym) or ())[0] if ent < d < exit_day})
    return [(start, 1.0), *((d, sum(((p_at(sym, d, 10 ** 5) if d >= ent else None) or base[sym]) / base[sym] for sym, ent, _ in legs) / len(legs)) for d in days), (exit_day, sum(1.0 + x for _, _, x in legs) / len(legs))]
def _mtm_mdd(paths: list[list[tuple[date, float]]]) -> float | None:
    """Staggered NAV from overlapping sleeves' daily marks: each day the active sleeves' mean return compounds the book."""
    if not paths: return None
    idx, eq, peak, mdd = [([d for d, _ in p], [g for _, g in p]) for p in paths], 1.0, 1.0, 0.0; g_at = lambda ds, gs, d: gs[bisect.bisect_right(ds, d) - 1]  # noqa: E731
    for d0, d1 in zip(pts := sorted({d for ds, _ in idx for d in ds}), pts[1:]):
        if act := [g_at(ds, gs, d1) / g0 - 1.0 for ds, gs in idx if ds[0] <= d0 and d1 <= ds[-1] and (g0 := g_at(ds, gs, d0)) > 0]: eq = max(0.0, eq * (1.0 + sum(act) / len(act))); peak = max(peak, eq); mdd = min(mdd, eq / peak - 1.0)
    return round(max(-1.0, min(0.0, mdd)), 6)
def run_ablation_study(variants: Mapping[str, Iterable[dict[str, Any]]], prices: dict[str, Any], *, rebalance_dates: Iterable[Any] | None = None, as_of: date | None = None, benchmarks: tuple[str, ...] = BENCHMARKS, actions: dict[str, list[dict[str, Any]]] | None = None, delistings: dict[str, Any] | None = None, top_n: int = 20, horizon: int = 90, n_trials: int | None = None) -> dict[str, Any]:
    """PIT factor/rule ablation: baseline ("baseline" key, else the first) vs every variant via run_pit_backtest on one shared schedule with identical benchmarks, slippage, delistings and actions; DSR deflates by n_trials >= len(variants)."""; sigs, h, prices = {str(k): list(v) for k, v in variants.items()}, int(horizon), _tupled(prices)
    if not sigs: raise ValueError("ABLATION_NO_VARIANTS")
    base, trials = ("baseline" if "baseline" in sigs else next(iter(sigs))), max(int(n_trials or 6), len(sigs))
    if rebalance_dates is None and (fd := [f for s in sigs.values() for x in s if (f := _d(x.get("filed_date")))]) and (ld := [ds[-1] for s in prices.values() if (ds := _index(s)[0])]): rebalance_dates = [min(fd) + timedelta(days=30 * k) for k in range(max(0, (max(ld) - min(fd)).days) // 30 + 1)]
    run = lambda rbs: {k: run_pit_backtest(s, prices, rbs, as_of=as_of, top_n=top_n, horizons=(h,), benchmarks=tuple(benchmarks), delistings=delistings, actions=actions, n_trials=trials) for k, s in sigs.items()}  # noqa: E731
    runs = run(sorted({d for d in map(_d, rebalance_dates or ()) if d})); common = sorted(set.intersection(*({w["rebalance"] for w in r["windows"]} for r in runs.values())))
    if any(len(r["windows"]) != len(common) for r in runs.values()): runs = run(common)  # strict alignment: score only rebalances every variant could price
    rows = {k: {"n": (m := r["horizons"][str(h)])["n"], "mean_return": m.get("mean_return"), "alpha_vs": m.get("alpha_vs", {}), **{f: r["hac_calibration"][str(h)].get(f) for f in ("rank_ic", "sharpe_hac", "dsr", "staggered_max_drawdown")}, "turnover": r["turnover"], "severe_loss_rate": round(sum(w["n_severe"] for w in r["windows"]) / sum(w["n"] for w in r["windows"]), 4) if r["windows"] else None, "future_signals_withheld": r["future_signals_withheld"]} for k, r in runs.items()}
    for v in rows.values(): v["delta_vs_baseline"] = {f: round(v[f] - rows[base][f], 6) if v[f] is not None and rows[base][f] is not None else None for f in ("rank_ic", "sharpe_hac", "staggered_max_drawdown", "severe_loss_rate")}
    return {**GPS_TRACK, "schema": "workbench-pit-ablation-v1", "pit_rule": "filed_date <= rebalance_date", "baseline": base, "horizon": h, "top_n": top_n, "n_trials": trials, "rebalances": common, "variants": rows}
def option_ledger_rows(rec: dict[str, Any], window: str) -> list[dict[str, Any]]: subject = (rec.get("source") or {}).get("underlying") or rec.get("symbol"); return [{"kind": "opt", "id": f"{subject}|{rule}|{cyc.get('expiry')}|{leg['strike']}", "state": "OPEN", "rule": rule, "side": rule.split("_")[0], "type": "C" if rule.endswith("CALL") else "P", "strike": leg["strike"], "bid": leg["bid"], "ask": leg["ask"], "expiry": cyc.get("expiry"), "cycle": label, "window": window, "contracts": leg.get("contracts", 1), "subject": subject, "listing": rec.get("symbol")} for label, cyc in (rec.get("cycles") or {}).items() for rule in ("SELL_CALL", "SELL_PUT", "BUY_CALL", "BUY_PUT") if (leg := cyc.get(rule) or {}).get("status") == "CANDIDATE"]
settle_rows = lambda rows, closes: [{**r, "state": "SETTLED", "settle_close": closes[f"{r['subject']}|{r['expiry']}"]} for r in rows if r.get("kind") == "opt" and r.get("state") == "OPEN" and f"{r['subject']}|{r['expiry']}" in closes]

import serenity_archetypes as sa
import build_price_shards as yts
SUFFIX_TO_MARKET = {"": "US", ".TW": "TW", ".TWO": "TW", ".T": "JP", ".KS": "KR", ".KQ": "KR", ".ST": "SE", ".DE": "DE", ".PA": "EU", ".AS": "EU", ".BR": "EU", ".MI": "EU", ".TO": "CA", ".V": "CA", ".L": "UK", ".HK": "HK", ".LS": "EU", ".IR": "EU", ".AX": "AU", ".SW": "CH", ".NS": "IN", ".SI": "SG", ".HE": "FI", ".CO": "DK", ".OL": "NO", ".IC": "IS"}
MARKET_ZH = {"US": "美國", "TW": "台灣", "JP": "日本", "KR": "韓國", "SE": "瑞典", "DE": "德國", "EU": "歐洲", "CA": "加拿大", "UK": "英國", "HK": "香港", "AU": "澳洲", "CH": "瑞士", "IN": "印度", "SG": "新加坡", "FI": "芬蘭", "DK": "丹麥", "NO": "挪威", "IS": "冰島"}
VENUE_TO_SUFFIX = {"TWSE": ".TW", "TPEX": ".TWO", "TSE": ".T", "KRX": ".KS", "KOSPI": ".KS", "KOSDAQ": ".KQ", "EURONEXT PARIS": ".PA", "EURONEXT AMSTERDAM": ".AS", "EURONEXT BRUSSELS": ".BR", "BORSA ITALIANA": ".MI", "NASDAQ STOCKHOLM": ".ST", "FIRST NORTH": ".ST", "FIRST NORTH SWEDEN": ".ST", "LSE": ".L", "MAINMARKET": ".L", "AIM": ".L", "XETRA": ".DE", "TSX": ".TO", "TSXV": ".V", "TSX-V": ".V", "TSX VENTURE": ".V", "HKEX": ".HK", "JPX": ".T", "EURONEXT LISBON": ".LS", "EURONEXT DUBLIN": ".IR", "ASX": ".AX", "SIX": ".SW", "NSE": ".NS", "SGX": ".SI", "SINGAPORE EXCHANGE": ".SI", "NASDAQ HELSINKI": ".HE", "NASDAQ COPENHAGEN": ".CO", "OSLO BORS": ".OL", "EURONEXT OSLO": ".OL", "NASDAQ ICELAND": ".IC"}
SEMI_ANNUAL_MARKETS = frozenset({"UK", "AU", "CH", "EU", "DE", "FI", "DK", "NO", "IS", "SG", "HK"})
MARKET_TO_CCY = {"US": "USD", "TW": "TWD", "JP": "JPY", "KR": "KRW", "SE": "SEK", "DE": "EUR", "EU": "EUR", "CA": "CAD", "UK": "GBP", "HK": "HKD", "AU": "AUD", "CH": "CHF", "IN": "INR", "SG": "SGD", "FI": "EUR", "DK": "DKK", "NO": "NOK", "IS": "ISK"}
GLOBAL_SUFFIXES = tuple(dict.fromkeys((*yts.NON_SEC_SUFFIXES, ".LS", ".IR", ".AX", ".SW", ".NS", ".SI", ".HE", ".CO", ".OL", ".IC")))
ADVERSARIAL_RISK_FLAGS = frozenset(("GROSS_MARGIN_CONTRACTING", "INVENTORY_OUTPACING_REVENUE", "RECEIVABLES_OUTPACING_REVENUE", "CASH_CONVERSION_WEAK", "EQUITY_CAPTURE_OVERHANG", "ATM_CAPACITY_UNKNOWN", "ATM_SALES_OVERHANG", "AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206"))
POSITIVE_SIGNAL_FLAGS = frozenset(("OPERATING_LEVERAGE_CONFIRMED", "FCF_POSITIVE_CONFIRMED", "PREPAYMENT_RPO_CONFIRMED"))
_AUDIT_FALSIFIERS = (({"INVENTORY_OUTPACING_REVENUE"}, "庫存增速持續超前營收增速（瓶頸緩解或通路堆積）"), ({"RECEIVABLES_OUTPACING_REVENUE"}, "應收帳款增速持續大幅超前營收"), ({"CASH_CONVERSION_WEAK"}, "營業利益為正但營業現金流持續為負"), ({"EQUITY_CAPTURE_OVERHANG", "ATM_SALES_OVERHANG"}, "股權稀釋或 ATM 銷售比例擴大壓抑每股獲利"), ({"AUDITOR_CHANGE_8K_401"}, "更換簽證會計師後續申報異常"))
_WHY_FLAGS = (("OPERATING_LEVERAGE_CONFIRMED", "營業槓桿擴張"), ("FCF_POSITIVE_CONFIRMED", "自由現金流為正"), ("EQUITY_CAPTURE_OVERHANG", "稀釋潛在壓抑"), ("GROSS_MARGIN_CONTRACTING", "毛利率收斂須觀察"), ("INVENTORY_OUTPACING_REVENUE", "庫存增速高於營收須觀察"), ("CASH_CONVERSION_WEAK", "現金轉換待驗證"))
MAX_ANNUAL_PROXY_AGE_DAYS, MAX_ANNUAL_TO_QUARTER_LAG_DAYS, _JSON_MTIME_CACHE, _ROSTER_FILE_CACHE = 550, 460, {}, {}
_SYM_OK, _FACTS_MEMO, _Q_END_SUFFIX = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,19}"), {}, {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}
RUNTIME_FILES = ("cache/active_pool.json", "cache/company_deep_reports_latest.json", "cache/nonsec_fundamentals/latest.json", "cache/prices/latest.json", "cache/sec_filings/latest.json", "v342-options/market_quotes_options.json", "cache/market_quotes_options.json", "v342-options/options_carry_forward.json", "cache/options_carry_forward.json", "cache/tw_monthly_feeds/twse.json", "cache/tw_monthly_feeds/tpex.json")
_pos_finite, _read_json, _fx_for_ccy, _stat_memo = (lambda v: cp.pos_float(v) is not None), (lambda path, encoding="utf-8": cp.safe_read_json(path, encoding=encoding)), (lambda raw_ccy, fx_rates: fx_usd(raw_ccy, fx_rates)), cp.stat_memo
_pct, _div, _dattr = (lambda v: None if (x := cp.finite_float(v)) is None else x / 100.0), (lambda a, b: a / b if a is not None and b else None), (lambda o, a, d=None: v if isinstance(v := getattr(o, a, None), dict) else ({} if d is None else d))
market_code_of = lambda symbol: SUFFIX_TO_MARKET.get("." + up.rsplit(".", 1)[1], "GLOBAL") if "." in (up := str(symbol).strip().upper()) else "US"  # noqa: E731
def identity_to_yahoo_symbol(raw_symbol: str, venue: str, market: str) -> str | None: sym, mkt, ven = str(raw_symbol or "").strip().upper(), str(market or "").strip().upper(), str(venue or "").strip().upper(); return None if not sym else (sym if "." not in sym and " " not in sym else None) if mkt == "US" else (sym if sym.endswith(GLOBAL_SUFFIXES) else None) if "." in sym else (f"{sym.replace(' ', '-')}{suffix}" if (suffix := VENUE_TO_SUFFIX.get(ven)) else None)
def load_global_identity_roster(identity_doc: Any) -> tuple[dict[str, dict[str, Any]], dict[str, int]]: roster: dict[str, dict[str, Any]] = {}; counts: dict[str, int] = {}; secs = sd if isinstance(identity_doc, dict) and isinstance(sd := identity_doc.get("sectors"), dict) else {}; [(mkt := market_code_of(ys), zh := row[9][0] if len(row) > 9 and isinstance(row[9], list) and row[9] and isinstance(row[9][0], str) else None, (counts.__setitem__(mkt, counts.get(mkt, 0) + 1) if ys not in roster else None), roster.__setitem__(ys, {"symbol": ys, "name": (zh or str(row[4] or row[5] or ys).strip())[:40], "market": mkt, "venue": str(row[1]), "currency": str(row[7] or MARKET_TO_CCY.get(mkt, "USD")).upper(), **({"sector": sec[:80]} if isinstance(sec := secs.get(ys), str) and sec.strip() else {})})) for shard in (identity_doc["symbol_shards"].values() if isinstance(identity_doc, dict) and isinstance(identity_doc.get("symbol_shards"), dict) else ()) for row in ((shard.get("rows") if isinstance(shard, dict) else None) or ()) if isinstance(row, list) and len(row) >= 8 and (str(row[6] or "").upper() == "COMMON_STOCK" or (str(row[6] or "").upper() == "REVIEW_REQUIRED" and str(row[1] or "").upper() in ("HKEX", "TSX", "TSXV", "SGX"))) and (ys := identity_to_yahoo_symbol(str(row[0]), str(row[1]), str(row[2])))]; return roster, counts
load_global_identity_roster_file = lambda path: _stat_memo(path, _ROSTER_FILE_CACHE, 8, lambda p: load_global_identity_roster(raw.get("payload", raw) if isinstance(raw := cp.safe_read_json(p), dict) else {}), ({}, {})); cache_doc = lambda root, rel: _stat_memo(Path(root) / "data" / rel, _JSON_MTIME_CACHE, 24, lambda p: (doc["payload"] if isinstance(doc.get("payload"), dict) else doc) if isinstance(doc := cp.safe_read_json(p, {}, encoding="utf-8-sig"), dict) else {}, {})
def _stage0_tier(runtime: Path, sym: str, meta: dict[str, Any], fx: dict[str, float], min_dv_hi: float, max_halt: int) -> tuple[int, str] | None:
    if not isinstance(raw := (_read_json(bp) if (bp := runtime / "data" / "cache" / "universe_prices" / "bars" / cp.bar_cache_name(sym)).is_file() else None), list) or not raw: return (2, sym)
    if is_halted_5d(raw, max_bad_days=max_halt): return None
    valid = [b for b in raw if isinstance(b, list) and len(b) >= 4 and _pos_finite(b[1]) and cp.finite_float(b[3]) is not None]
    if len(valid) < 20 or (rate := _fx_for_ccy(meta.get("currency") or ("GBX" if meta["market"] == "UK" else MARKET_TO_CCY.get(meta["market"], "USD")), fx)) is None: return (2, sym)
    dv_usd = statistics.median((cp.pos_float(b[2]) or float(b[1])) * float(b[3]) for b in valid[-20:]) * rate; return (0, sym) if dv_usd >= min_dv_hi else ((1, sym) if dv_usd >= 500_000.0 else None)
def nonsec_needs_repair(series: Any, fetched_at_ts: str | None = None, now: datetime | None = None) -> bool:
    """True when cached Yahoo series shows padTimeSeries truncation (<5Q or >400d gap in latest annual pair), unless backed off for 72h."""
    if not isinstance(series, dict): return True
    if fetched_at_ts and now is not None and (dt := cp.parse_utc_iso(str(fetched_at_ts))) is not None and 0 <= (now - dt).total_seconds() < 72 * 3600: return False
    rq = [r for r in (series.get("quarterlyTotalRevenue") or ()) if isinstance(r, dict) and cp.pos_float((r.get("reportedValue") or {}).get("raw")) and cp.parse_iso_day(str(r.get("asOfDate") or ""))]
    if len(rq) < 5: return True
    ra = sorted({str(r["asOfDate"]) for r in (series.get("annualTotalRevenue") or ()) if isinstance(r, dict) and cp.pos_float((r.get("reportedValue") or {}).get("raw")) and cp.parse_iso_day(str(r.get("asOfDate") or ""))})
    return len(ra) >= 2 and cp._day_ord(ra[-1]) - cp._day_ord(ra[-2]) > 400
def interleave_nonsec_markets(symbols: Iterable[str]) -> list[str]:
    buckets: dict[str, list[str]] = {}; seen: set[str] = set()
    for raw in symbols:
        up = str(raw or "").strip().upper()
        if up and up.endswith(yts.NON_SEC_SUFFIXES) and up not in seen: seen.add(up); buckets.setdefault(market_code_of(up), []).append(up)
    return [b[i] for i in range(max((len(v) for v in buckets.values()), default=0)) for b in buckets.values() if i < len(b)]
def nonsec_priority_anchors(runtime: Path, roster: Mapping[str, Any] | None = None) -> list[str]:
    import core_primitives as active_pool; raw: list[str] = list(active_pool.global_symbols(runtime)); rmap = roster or {}
    if isinstance(gfs := _read_json(runtime / "config" / "global-free-sources-v1.json"), dict): raw.extend(str(s) for s in (gfs.get("global_anchor_symbols") or ()))
    if isinstance(doc := _read_json(runtime / "config" / "industry-rotation-v1.json"), dict):
        for ind in doc.get("industries") or ():
            if not isinstance(ind, dict): continue
            raw.extend(str(x or "").strip().upper() for x in (ind.get("global_peers") or ()) if str(x or "").strip())
            for c in ind.get("tw_tickers") or ():
                u = str(c or "").strip().upper()
                if not u: continue
                tw, two = (u, u) if "." in u else (f"{u}.TW", f"{u}.TWO")
                raw.append(tw if tw in rmap and not tw.endswith(".TWO") else (two if two in rmap else tw))
    if isinstance(stm := _read_json(runtime / "config" / "serenity-ticker-map-v1.json"), dict): raw.extend(str(v.get("symbol") or "") for sec in ("cashtags", "names") for v in (stm.get(sec).values() if isinstance(stm.get(sec), dict) else ()) if isinstance(v, dict))
    if isinstance(adr := _read_json(runtime / "config" / "option-adr-map-v1.json"), dict): raw.extend(str(k) for sec in ("listings", "workbench_liquid_adrs") if isinstance(tbl := adr.get(sec), dict) for k in tbl)
    if isinstance(tfx := _read_json(runtime / "config" / "taifex-stock-option-underlyings-v1.json"), dict) and isinstance(sso := tfx.get("single_stock_options"), dict): raw.extend((two if two in rmap and tw not in rmap else tw) for code in sso for tw, two in ((f"{str(code).strip().upper()}.TW", f"{str(code).strip().upper()}.TWO"),))
    return interleave_nonsec_markets(raw)
def select_nonsec_batch(root: Path, *, cursor: int = 0, batch_size: int = 40, cfg: dict[str, Any] | None = None) -> tuple[list[str], int, int]:
    import core_primitives as active_pool; runtime, cand_cfg, gates, priority, seen = Path(root), (cfg or {}).get("candidates") or {}, (cfg or {}).get("gates") or {}, [], set(); add = lambda sym: (seen.add(up), priority.append(up)) if (up := str(sym or "").strip().upper()) and up.endswith(yts.NON_SEC_SUFFIXES) and up not in seen else None; [add(sym) for sym in active_pool.global_symbols(runtime)]
    roster, _ = load_global_identity_roster(_read_json(runtime / "data" / "cache" / "identity_shards_latest.json")); [add(sym) for sym in nonsec_priority_anchors(runtime, roster)]; ns_raw = _read_json(runtime / "data" / "cache" / "nonsec_fundamentals" / "latest.json"); cached_syms = ((ns_raw.get("payload") if isinstance(ns_raw, dict) and isinstance(ns_raw.get("payload"), dict) else ns_raw) or {}).get("symbols") if isinstance(ns_raw, dict) else None
    if isinstance(cached_syms, dict): [add(sym) for sym in interleave_nonsec_markets(s for s, ser in sorted(cached_syms.items()) if nonsec_needs_repair(ser))[: max(batch_size, 40)]]
    if (tw_dir := runtime / "data" / "cache" / "tw_monthly_feeds").is_dir():
        min_ytd, min_yoy, tw_top, tw_hits = float(cand_cfg.get("tw_min_ytd_revenue_twd", 6e9)), float(cand_cfg.get("tw_min_yoy_pct", 20.0)), int(cand_cfg.get("tw_top", 25)), []
        for fname, suffix in (("twse.json", ".TW"), ("tpex.json", ".TWO")):
            for r in rows if isinstance(rows := _read_json(tw_dir / fname, encoding="utf-8-sig"), list) else ():
                try:
                    yoy, ytd_yoy, ytd_k = (float(str(r[k]).replace(",", "")) for k in ("營業收入-去年同月增減(%)", "累計營業收入-前期比較增減(%)", "累計營業收入-當月累計營收"))
                    if all(math.isfinite(x) for x in (yoy, ytd_yoy, ytd_k)) and ytd_k * 1000.0 >= min_ytd and yoy >= min_yoy and ytd_yoy >= min_yoy: tw_hits.append((yoy, str(r["公司代號"]).strip() + suffix))
                except (KeyError, TypeError, ValueError): pass
        [add(sym) for _, sym in sorted(tw_hits, key=lambda item: (-item[0], item[1]))[:tw_top or None]]  # 0 = every qualifying name
    pdoc = _read_json(runtime / "data" / "cache" / "prices" / "latest.json"); fx = {"USD": 1.0} | ({str(c).upper(): float(v["usd_per_unit"]) for c, v in ((pdoc.get("fx") or {}).get("rates") or {}).items() if isinstance(v, dict) and _pos_finite(v.get("usd_per_unit"))} if isinstance(pdoc, dict) else {}); min_dv_hi, max_halt, by_mkt = float(gates.get("min_median_dollar_volume_usd", 5e6)), int(gates.get("halt_max_days_5d", (cfg or {}).get("halt_max_days_5d", 2))), {}; [by_mkt.setdefault(meta["market"], []).append(tier) for sym, meta in roster.items() if meta["market"] != "US" and sym.endswith(yts.NON_SEC_SUFFIXES) and (tier := _stage0_tier(runtime, sym, meta, fx, min_dv_hi, max_halt)) is not None]; queues = {m: [s for _, s in sorted(ts)] for m, ts in sorted(by_mkt.items())}; max_w = max((math.sqrt(len(qs)) + 2.0 for qs in queues.values()), default=1.0); steps, deficits, schedule = {m: (math.sqrt(len(qs)) + 2.0) / max_w for m, qs in queues.items()}, {m: 0.5 for m in queues}, []
    while queues: [((deficits.__setitem__(m, deficits[m] + steps[m]), ((schedule.append(queues[m].pop(0)), deficits.__setitem__(m, deficits[m] - 1.0)) if deficits[m] >= 1.0 and queues[m] else None), (queues.pop(m, None) if not queues[m] else None))) for m in list(queues)]
    if (total := len(schedule)) > 0 and batch_size > 0:
        idx, taken, steps_n = cursor % total, 0, 0
        while taken < batch_size and steps_n < total: sym = schedule[idx]; idx = (idx + 1) % total; steps_n += 1; ((add(sym), taken := taken + 1) if sym not in seen else None)
        return priority, idx, total
    return priority, 0, total
archetype_of = lambda symbol, industry="", metrics=None, sic=None: sa.classify_archetype(symbol, sic, str(industry or ""), metrics)["archetype"]  # noqa: E731
class _PitView:
    def __init__(self, inp: Any, conn: Any, asof: str, ccys: dict[str, str]): self._inp, self._conn, self._asof, self._bars, self.fx_memo, self.price_currencies = inp, conn, asof, {}, {}, {**ccys, **_dattr(inp, "price_currencies")}
    def __getattr__(self, key: str) -> Any: return getattr(self._inp, key)
    def bars(self, sym: str) -> list[list[Any]]:
        if own := (self._inp.bars(sym) if hasattr(self._inp, "bars") else []): return own
        return self._bars[sym] if sym in self._bars else self._bars.setdefault(sym, [[int(d.replace("-", "")), c, a if a is not None else c, v or 0.0] for d, c, a, v, _ in prices_asof(self._conn, sym, self._asof, 400)])
def _norm_ym(ym: Any) -> str | None:
    if not (s := str(ym or "").strip()): return None
    if "-" in s and (p := s.split("-", 1)) and p[0].isdigit() and p[1].isdigit(): yr, mo = (int(p[0]) + 1911 if len(p[0]) <= 3 else int(p[0])), int(p[1])
    elif len(s) == 6 and s.isdigit(): yr, mo = int(s[:4]), int(s[4:6])
    elif len(s) in (4, 5) and s.isdigit(): yr, mo = int(s[:-2]) + 1911, int(s[-2:])
    else: return None
    return f"{yr:04d}-{mo:02d}" if 1 <= mo <= 12 else None
_tw_ym_pit_ok = lambda ym, day: True if (norm := _norm_ym(ym)) is None else (int(norm[:4]), int(norm[5:7])) < (day.year, day.month)  # noqa: E731
def statutory_freshness(period_ends: Sequence[str], market: str, asof: date, *, basis: str | None = None) -> tuple[float, str, int]:
    """(f_fresh, cadence_kind, overdue_days) under statutory SEC / non-SEC / semi-annual / TW reporting windows."""; asof_d, ords = (cp.parse_iso_day(asof) if isinstance(asof, str) else asof), sorted({cp._day_ord(str(s)) for s in period_ends if cp.parse_iso_day(str(s)) is not None}); mkt, deltas = str(market or "").strip().upper(), [b - a for a, b in zip(ords, ords[1:])]; is_semi = (basis == "SEMI_ANNUAL_2H_BASIS") or (mkt in SEMI_ANNUAL_MARKETS and bool(deltas) and 165 <= statistics.median(deltas) <= 200); cadence, win = ("SEMI_ANNUAL", 272) if is_semi else ("QUARTERLY_SEC", 136) if mkt == "US" else ("TW_MONTHLY_HYBRID" if (mkt == "TW" or basis == "TW_MONTHLY_HYBRID") else "QUARTERLY_NON_SEC", 151)
    if not ords or asof_d is None: return 0.0, cadence, 999
    overdue = max(0, (asof_d.toordinal() - ords[-1]) - win); return math.exp(-0.015 * overdue), cadence, overdue
_bar_day_int = lambda val: None if val is None or isinstance(val, bool) else (val if 19000101 <= val <= 99991231 else None) if type(val) is int else (val.year * 10000 + val.month * 100 + val.day) if hasattr(val, "year") else (d.year * 10000 + d.month * 100 + d.day) if (d := cp.parse_iso_day(s := str(val).strip())) is not None else (int(s) if len(s) == 8 and s.isdigit() else None)
def _fast_bisect_bars(bars: Sequence[Any], cut: int) -> int:
    lo, hi = 0, len(bars)
    while lo < hi: mid = (lo + hi) >> 1; lo, hi = (mid + 1, hi) if bars[mid][0] <= cut else (lo, mid)
    return lo
_bad_tail = lambda tail, max_bad_days: False if not tail else (lambda vols20: (lambda med: sum(1 for h, lo, v in tail[:5] if (v is not None and v <= 0) or (h is not None and lo is not None and h == lo and v is not None and med > 0 and v < 0.1 * med)) >= max_bad_days)((lambda n: (vols20[n >> 1] if n & 1 else 0.5 * (vols20[(n >> 1) - 1] + vols20[n >> 1])) if n else 0.0)(len(vols20))))(sorted(v for _, _, v in tail if v is not None and v >= 0))
def _is_halted_5d_generic(bars: Sequence[Any], asof_int: int | None, max_bad_days: int) -> bool:
    parsed = []
    for b in bars or ():
        if isinstance(b, dict): d, h, lo, c, v = _bar_day_int(b.get("date") or b.get("trade_date")), cp.finite_float(b.get("high")), cp.finite_float(b.get("low")), cp.pos_float(b.get("close")) or cp.pos_float(b.get("adj_close")), cp.finite_float(b.get("volume"))
        elif isinstance(b, (list, tuple)) and len(b) >= 2: d = _bar_day_int(b[0]); h, lo, c, v = (cp.finite_float(b[2]), cp.finite_float(b[3]), cp.pos_float(b[4]) or cp.pos_float(b[1]), cp.finite_float(b[5])) if len(b) >= 6 else (None, None, cp.pos_float(b[1]) or (cp.pos_float(b[2]) if len(b) > 2 else None), cp.finite_float(b[3]) if len(b) > 3 else None)
        else: continue
        if c is not None and (d is None or asof_int is None or d <= asof_int): parsed.append((d, h, lo, c, v))
    if not parsed: return False
    if all(x[0] is not None for x in parsed): parsed.sort(key=lambda x: x[0])
    return _bad_tail([(h, lo, v) for _, h, lo, _, v in reversed(parsed[-20:])], max_bad_days)
def is_halted_5d(bars: Sequence[Any], asof: Any = None, *, max_bad_days: int = 2) -> bool:
    if not bars: return False
    asof_int = _bar_day_int(asof)
    if getattr(bars, "_sorted_ok", False):
        if (hi := _fast_bisect_bars(bars, asof_int) if asof_int is not None else len(bars)) == 0: return False
        tail: list[tuple[Any, Any, float | None]] = []
        for i in range(hi - 1, -1, -1):
            b, lb = bars[i], len(bars[i])
            if lb >= 6: c, h, lo, v = (b[4] if type(b[4]) in (int, float) and b[4] > 0 and math.isfinite(b[4]) else b[1]), b[2], b[3], b[5]
            elif lb >= 2: c, h, lo, v = (b[1] if type(b[1]) in (int, float) and b[1] > 0 and math.isfinite(b[1]) else (b[2] if lb > 2 else None)), None, None, (b[3] if lb > 3 else None)
            else: continue
            if type(c) not in (int, float) or c <= 0 or not math.isfinite(c): continue
            v, h, lo = (cp.finite_float(v) if v is not None and (type(v) not in (int, float) or not math.isfinite(v)) else v), (cp.finite_float(h) if h is not None and type(h) not in (int, float) else h), (cp.finite_float(lo) if lo is not None and type(lo) not in (int, float) else lo); tail.append((h, lo, v))
            if len(tail) == 20: break
        return _bad_tail(tail, max_bad_days)
    return _is_halted_5d_generic(bars, asof_int, max_bad_days)
_pit_rows = lambda series, key, asof: [(d, v) for d, v in nsf._rows(series, key) if d <= asof]; _quarter_gap_ok = lambda ends: False if len(ends) < 2 else all(75 <= cp._day_ord(b) - cp._day_ord(a) <= 115 for a, b in zip(ends, ends[1:])); _semi_gap_ok, _year_ago_val, _ttm_at, _series_yoy = (lambda ends: False if len(ends) < 4 else (lambda ds: all(165 <= b - a <= 200 for a, b in zip(ds, ds[1:])) and 330 <= (ds[-1] - ds[-3]) <= 400 and 330 <= (ds[-2] - ds[-4]) <= 400)([cp._day_ord(e) for e in ends])), (lambda rows, end: hits[-1] if (hits := [v for d, v in rows if v > 0 and 330 <= cp._day_ord(end) - cp._day_ord(d) <= 400]) else None), (lambda rows, ends: (lambda by_day: sum(by_day[e] for e in ends) if ends and all(e in by_day for e in ends) else None)(dict(rows))), (lambda series, q_key, asof, *, a_key=None, min_q=1: None if not series else (lambda rows: (rows[-1][1] / ago - 1.0) if rows and (ago := _year_ago_val(rows, rows[-1][0])) and ago > 0 and rows[-1][1] > 0 else None)(r0 if len(r0 := _pit_rows(series, q_key, asof)) >= min_q or not a_key else _pit_rows(series, a_key, asof)))
def build_serenity_audit(cand: dict[str, Any], metrics: dict[str, Any] | None, flags: list[str], cfg: dict[str, Any]) -> dict[str, Any]: flag_set, gm_chg, gm = set(flags), (metrics or {}).get("gross_margin_change"), (metrics or {}).get("gross_margin"); op_signals = [f for f in flags if f in POSITIVE_SIGNAL_FLAGS] + (["GROSS_MARGIN_EXPANDING"] if gm_chg is not None and gm_chg >= 0.02 else []); b_sigs = set(op_signals) & {"GROSS_MARGIN_EXPANDING", "OPERATING_LEVERAGE_CONFIRMED", "PREPAYMENT_RPO_CONFIRMED"}; thesis = "BOTTLENECK_THESIS" if len(b_sigs) >= 2 or (b_sigs and gm is not None and gm >= 0.40) else ("HYBRID" if b_sigs or ("FCF_POSITIVE_CONFIRMED" in op_signals and gm is not None and gm >= 0.35 and (gm_chg or 0.0) >= 0) else "EXPANSION_THESIS"); return {"standard": "serenity-100x-v1", "thesis_type": thesis, "phase": cand.get("phase"), "equity_capture": cand.get("equity_capture", "NONE"), "rules_basis": cand.get("basis", "PARTIAL"), "gates_passed": bool(cand.get("eligible")), "operating_signals": op_signals, "risk_flags": [f for f in flags if f in ADVERSARIAL_RISK_FLAGS or f in ("REVENUE_STEP_CHANGE", "ACQUISITION_UNQUANTIFIED")], "falsifiers": ["連續兩季營收年增低於 20%", "毛利率年減達 10 個百分點以上或毛利轉負", "股數年增達 20% 以上、ATM 達市值 50% 或出現有毒融資條款", *(msg for keys, msg in _AUDIT_FALSIFIERS if keys & flag_set)]}
_global_why_zh, _cision_yoy = (lambda market, currency, m, score, flags: "；".join([f"{MARKET_ZH.get(market, market)}（{currency}）", *(f"{lbl} {f'{{:+.{dec}f}}'.format(m[k] * mul)}{'%' if dec == 0 and k == 'revenue_yoy' else ' 個百分點'}" for k, lbl, mul, dec in (("revenue_yoy", "營收年增", 100, 0), ("revenue_acceleration", "增速較前期", 100, 0), ("gross_margin_change", "毛利率變動", 100, 1)) if m.get(k) is not None), *(msg for flag, msg in _WHY_FLAGS if flag in set(flags))]) + f"（全球 Serenity v5 指標值 {score:.2f}）"), (lambda inp, sym, asof: cp.finite_float(chk.get("revenue_yoy")) if isinstance(rec := _dattr(inp, "cision_revenue").get(sym), dict) and isinstance(chk := rec.get("check"), dict) and cp.parse_iso_day(stamp := str(rec.get("first_seen_at") or rec.get("rss_read_at") or "")[:10]) is not None and stamp <= asof and (pm := re.match(r"^(\d{4})-Q([1-4])$", str(chk.get("period") or "").strip())) and f"{pm.group(1)}-{_Q_END_SUFFIX[pm.group(2)]}" <= asof else None)
def _tw_3m_bridge(sym: str, day: date, latest_end: str, rev_q: list[tuple[str, float]], tw_row: dict[str, Any] | None, inp: Any) -> float | None:
    months: dict[str, dict[str, Any]] = {}; _ingest = lambda m_ym, rec: months.__setitem__(k, {**months.get(k, {}), **{fk: fv for fk, fv in rec.items() if fv is not None}}) if (k := _norm_ym(m_ym)) and _tw_ym_pit_ok(k, day) else None; [_ingest(r["ym"], r) for r in [*(getattr(inp, "tw_rows", None) or ()), *([tw_row] if isinstance(tw_row, dict) else ())] if isinstance(r, dict) and str(r.get("symbol") or sym).upper() == sym and r.get("ym")]; [_ingest(k, v if isinstance(v, dict) else {"yoy": v}) for src in (tw_row.get("months") if isinstance(tw_row, dict) else None, _dattr(inp, "tw_months").get(sym)) if isinstance(src, dict) for k, v in src.items()]; q_ends, asof, rev_of = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}, day.isoformat(), (lambda m: cp.pos_float(m.get("revenue_twd") or m.get("monthly_revenue_twd") or m.get("revenue") or m.get("val")))
    for yr in sorted({int(k[:4]) for k in months}, reverse=True):
        for qn in (4, 3, 2, 1):
            qe, ks = f"{yr:04d}-{q_ends[qn]}", [f"{yr:04d}-{3 * (qn - 1) + m:02d}" for m in (1, 2, 3)]
            if qe <= latest_end or qe > asof or not all(k in months for k in ks): continue
            revs = [rev_of(months[k]) for k in ks]
            if all(r is not None for r in revs):
                agos = [rev_of(months[k]) if k in months else None for k in [f"{yr - 1:04d}-{3 * (qn - 1) + m:02d}" for m in (1, 2, 3)]]
                if all(a is not None for a in agos): return sum(revs) / sum(agos) - 1.0  # type: ignore[arg-type]
                if q_ago := _year_ago_val(rev_q, qe): return sum(revs) / q_ago - 1.0  # type: ignore[arg-type]
            yoys = [cp.finite_float(months[k].get("monthly_yoy")) if months[k].get("monthly_yoy") is not None else (None if (v := cp.finite_float(months[k].get("yoy"))) is None else v / 100.0) for k in ks]
            if all(y is not None for y in yoys): return statistics.fmean(yoys)  # type: ignore[arg-type]
    return None
def _lse_scale_check(market: str, raw_q_ccy: str, quote_fx: float | None, bars: Sequence[Any], cut: int, end: str, rev_ttm: float, rev_ttm_usd: float, gp_ttm: float | None, ann_rev: list[tuple[str, float]], shares_latest: float | None, series: dict[str, Any] | None) -> tuple[float | None, str, bool]:
    if market != "UK": return quote_fx, str(raw_q_ccy), False
    closes = [c for b in bars if ((d := _bar_day_int(b[0] if isinstance(b, (list, tuple)) and b else (b.get("date") or b.get("trade_date") if isinstance(b, dict) else None))) is None or d <= cut) and (c := cp.pos_float(b[4] if len(b) >= 6 else b[1]) if isinstance(b, (list, tuple)) and len(b) >= 2 else (cp.pos_float(b.get("close")) if isinstance(b, dict) else None)) is not None]
    if any(b / a >= 50.0 or b / a <= 0.02 for a, b in zip(closes, closes[1:])): return quote_fx, str(raw_q_ccy), True
    ccys = {str(r.get("currencyCode") or "").strip() for rows in (series or {}).values() for r in (rows or ()) if isinstance(r, dict) and r.get("currencyCode")}
    if ("GBP" in ccys and bool(ccys & {"GBp", "GBX", "GBx"})) or (gp_ttm is not None and rev_ttm > 0 and abs(gp_ttm) / rev_ttm >= 50.0) or (ann_rev and rev_ttm > 0 and abs(cp._day_ord(end) - cp._day_ord(ann_rev[-1][0])) <= 400 and (ann_rev[-1][1] / rev_ttm >= 50.0 or rev_ttm / ann_rev[-1][1] >= 50.0)): return quote_fx, str(raw_q_ccy), True
    q_ccy, q_fx = str(raw_q_ccy), quote_fx
    if closes and shares_latest and q_fx and rev_ttm_usd > 0:
        ps = (closes[-1] * shares_latest * q_fx) / rev_ttm_usd
        if q_ccy.upper() == "GBP" and ps >= 50.0 and 0.05 <= ps * 0.01 <= 50.0: q_fx, q_ccy, ps = q_fx * 0.01, "GBX", ps * 0.01
        if ps >= 200.0 or ps <= 0.02: return q_fx, q_ccy, True
    return q_fx, q_ccy, False
_flow_fx = lambda pit_conn, report_ccy, end_ord, day, asof, report_fx, fx_rates: (report_fx, ("FX_PERIOD_AVERAGE" if str(report_ccy).upper() == "USD" else "FX_SPOT_FALLBACK")) if pit_conn is None or str(report_ccy).upper() == "USD" else (lambda p_end: (fx_v if fx_v is not None else report_fx, basis) if (pair := flow_avg_fx_usd(pit_conn, report_ccy, date.fromordinal(p_end.toordinal() - 364).isoformat(), p_end.isoformat(), asof, fallback=fx_rates)) and ((fx_v := pair[0]), (basis := pair[1])) else (report_fx, "FX_SPOT_FALLBACK"))(date.fromordinal(min(end_ord, day.toordinal())))
def _nonsec_ttm_pack(series: dict[str, Any] | None, asof: str, ttm_ends: list[str], prev_ends: Sequence[str] = (), rev_q: Sequence[tuple[str, float]] = ()) -> tuple[Any, ...]:
    gp_q, oi_q, ni_q, cfo_q, fcf_q, cap_q, ie_q, sbc_q = ([_pit_rows(series, k, asof) if series else [] for k in ("quarterlyGrossProfit", "quarterlyOperatingIncome", "quarterlyNetIncome", "quarterlyOperatingCashFlow", "quarterlyFreeCashFlow", "quarterlyCapitalExpenditure", "quarterlyInterestExpense", "quarterlyStockBasedCompensation")]); gp_ttm, oi_ttm, ni_ttm, cfo_ttm, fcf_ttm, cap_ttm, ie_ttm, sbc_ttm = (_ttm_at(q, ttm_ends) if ttm_ends else None for q in (gp_q, oi_q, ni_q, cfo_q, fcf_q, cap_q, ie_q, sbc_q))
    ann = lambda k: rows[-1][1] if series and ttm_ends and (rows := _pit_rows(series, f"annual{k}", asof)) and abs(cp._day_ord(ttm_ends[-1]) - cp._day_ord(rows[-1][0])) <= MAX_ANNUAL_TO_QUARTER_LAG_DAYS else None  # noqa: E731  # fiscal-year flow stands in only for a missing quarterly TTM
    cap_q_ttm = cap_ttm; cfo_ttm, cap_ttm, ie_ttm, sbc_ttm = (q if q is not None else ann(k) for q, k in ((cfo_ttm, "OperatingCashFlow"), (cap_ttm, "CapitalExpenditure"), (ie_ttm, "InterestExpense"), (sbc_ttm, "StockBasedCompensation")))
    if fcf_ttm is None and cfo_ttm is not None and cap_ttm is not None: fcf_ttm = cfo_ttm - abs(cap_ttm)
    assets_r, cash_r, std_r, ltd_r = ((_pit_rows(series, f"quarterly{k}", asof) or _pit_rows(series, f"annual{k}", asof)) if series else [] for k in ("TotalAssets", "CashAndCashEquivalents", "CurrentDebt", "LongTermDebt")); rev, cap0, rev_ttm = dict(rev_q), _ttm_at(cap_q, prev_ends), _ttm_at(rev_q, ttm_ends); cap_a = [(d, abs(v)) for d, v in (_pit_rows(series, "annualCapitalExpenditure", asof) if series and cap_q_ttm is None and cap_ttm is not None else ()) if v]; cap0 = _year_ago_val(cap_a, cap_a[-1][0]) if cap_a else cap0; ta, r2 = (assets_r[-1][1] if assets_r else None), next((rev_q[j - 3:j + 1] for j in range(3, len(rev_q)) if len(ttm_ends) == 4 and 700 <= cp._day_ord(ttm_ends[-1]) - cp._day_ord(rev_q[j][0]) <= 760 and _quarter_gap_ok([d for d, _ in rev_q[j - 3:j + 1]])), None); ta0 = _year_ago_val(assets_r, assets_r[-1][0]) if assets_r else None
    extras = {**{k: abs(v) if (v := _ttm_at(_pit_rows(series, f"quarterly{s}", asof), ttm_ends) if series and ttm_ends else None) is not None else None if (a := ann(s)) is None else abs(a) for k, s in (("buyback_ttm", "RepurchaseOfCapitalStock"), ("dividends_ttm", "CashDividendsPaid"))}, "prepayment_yoy": _series_yoy(series, "quarterlyCurrentDeferredRevenue", asof, a_key="annualCurrentDeferredRevenue"), "revenue_ttm_prior": _ttm_at(rev_q, prev_ends), "revenue_ttm_2y_ago": sum(v for _, v in r2) if r2 else None, "total_assets_avg": 0.5 * (ta + ta0) if ta and ta0 and ta > 0 else ta, "ebit_ttm": oi_ttm, "gross_profit": gp_ttm, "gross_profit_prior": _ttm_at(gp_q, prev_ends), "sbc_ttm": sbc_ttm, "sbc_to_revenue": _div(sbc_ttm, rev_ttm), "interest_expense": ie_ttm, "interest_coverage": None if oi_ttm is None or not ie_ttm else oi_ttm / abs(ie_ttm), "short_term_debt": std_r[-1][1] if std_r else None, "long_term_debt": ltd_r[-1][1] if ltd_r else None, "gm_history": [g / rev[d] for d, g in gp_q if rev.get(d, 0) > 0 and (not ttm_ends or d < ttm_ends[-1])][-20:], "capex_yoy": abs(cap_ttm) / abs(cap0) - 1.0 if cap_ttm is not None and cap0 else None, "capex_to_revenue": None if cap_ttm is None or not rev_ttm or rev_ttm <= 0 else abs(cap_ttm) / rev_ttm}; return gp_q, gp_ttm, oi_q, oi_ttm, ni_ttm, cfo_ttm, fcf_ttm, (assets_r[-1][1] if assets_r else None), (cash_r[-1][1] if cash_r else None), _series_yoy(series, "quarterlyOrdinarySharesNumber", asof, a_key="annualOrdinarySharesNumber", min_q=2), _series_yoy(series, "quarterlyAccountsReceivable", asof), _series_yoy(series, "quarterlyInventory", asof), extras
def erosion_flags(m: dict[str, Any], flags: Sequence[str], q_cfg: dict[str, Any]) -> list[str]: """Flag-only forensic mirrors for the pool's exit discipline; missing data never flags (unknown is never zero: unknown debt included) and net-cash issuers (cash + short-term investments >= debt) skip coverage warnings."""; gmc, cov, csh, sti, td, st, lt = (cp.finite_float(m.get(k)) for k in ("gross_margin_change", "interest_coverage", "cash", "short_term_investments", "total_debt", "short_term_debt", "long_term_debt")); debt = td if td is not None else (None if st is None and lt is None else (st or 0.0) + (lt or 0.0)); cov_bad = cov is not None and debt is not None and cov < float(q_cfg.get("interest_coverage_weak_max", 2.0)) and (csh is None or debt > csh + (sti or 0.0)); return [f for f, hit in (("MARGIN_ANOMALY", gmc is not None and gmc >= float(q_cfg.get("margin_anomaly_gm_jump", 0.10)) and bool({"INVENTORY_OUTPACING_REVENUE", "RECEIVABLES_OUTPACING_REVENUE"} & set(flags))), ("INTEREST_COVERAGE_WEAK", cov_bad)) if hit and f not in flags]
def _residual_1a(rev_q: list[tuple[str, float]], ann_rev: list[tuple[str, float]], min_yoy: float) -> tuple[float | None, float | None, str | None]:
    last4 = rev_q[-4:]
    if len(last4) < 4 or not _quarter_gap_ok([d for d, _ in last4]) or not (fy := [a for a in ann_rev if last4[0][0] <= a[0] < last4[-1][0] and a[1] > 0]): return None, None, None
    after, y_prior = [v for d, v in last4 if d > fy[-1][0]], fy[-1][1] - sum(v for d, v in last4 if d <= fy[-1][0])
    if y_prior <= 0 or len(after) < 2 or min(after) <= 0 or abs(cp._day_ord(last4[-1][0]) - cp._day_ord(fy[-1][0]) - round(91.25 * len(after))) > 20: return None, None, None
    return sum(after) / y_prior - 1.0, None, None
def _five_q_annual_bridge(rev_q: list[tuple[str, float]], ann_rev: list[tuple[str, float]]) -> tuple[float | None, float | None, str | None]:
    """Exact 5Q + annual accounting identity when Yahoo returns 5 consecutive quarters; preserves 4Q Theorem 20 behavior."""
    if len(rev_q) < 5 or not _quarter_gap_ok([d for d, _ in rev_q[-5:]]): return None, None, None
    q0, q1, q2, q3, q4 = (q5 := rev_q[-5:])
    if any(v <= 0 for _, v in q5) or not 330 <= cp._day_ord(q4[0]) - cp._day_ord(q0[0]) <= 400: return None, None, None
    pos_a = [(d, float(v)) for d, v in ann_rev if v > 0]; g_cur = q4[1] / q0[1] - 1.0
    if (ca := next(((d, v) for d, v in reversed(pos_a) if abs(cp._day_ord(d) - cp._day_ord(q4[0])) <= 7), None)):
        a_end, a_val = ca
        if (ap := next(((d, v) for d, v in reversed(pos_a) if 330 <= cp._day_ord(a_end) - cp._day_ord(d) <= 400), None)):
            if abs(sum(v for _, v in q5[1:]) / a_val - 1.0) > 0.05: return None, None, "YTD_NON_MONOTONE_OR_RESTATED"
            y_prior_prev, y_curr_prev = ap[1] - q0[1], sum(v for _, v in q5[1:4])
            if y_prior_prev <= 0 or y_prior_prev < 0.05 * ap[1]: return None, None, "YTD_NON_MONOTONE_OR_RESTATED"
            return g_cur, y_curr_prev / y_prior_prev - 1.0, None
    if (cb := next(((d, v) for d, v in reversed(pos_a) if abs(cp._day_ord(d) - cp._day_ord(q1[0])) <= 7 or abs(cp._day_ord(d) - cp._day_ord(q2[0])) <= 7), None)):
        a_end, a_val = cb; cut = q1[0] if abs(cp._day_ord(a_end) - cp._day_ord(q1[0])) <= 7 else q2[0]
        sum_tail = sum(v for d, v in q5 if d <= cut); y_prior_prev, y_curr_prev = a_val - sum_tail, sum(v for d, v in q5[1:] if cut < d < q4[0])
        if not (0.15 * a_val <= sum_tail <= 0.92 * a_val) or y_prior_prev <= 0 or y_curr_prev <= 0 or y_prior_prev < 0.08 * a_val: return None, None, "YTD_NON_MONOTONE_OR_RESTATED"
        return g_cur, y_curr_prev / y_prior_prev - 1.0, None
    return None, None, None
def _audited_residual_bridge(rev_q: list[tuple[str, float]], ann_rev: list[tuple[str, float]], min_yoy: float) -> tuple[float | None, float | None, str | None]:
    """Theorem 20: 4Q + >=2A audited residual bridge with k=0/4 calendar, monotonicity, and k=1 guards; without an annual pair it falls back to the 4Q + 1A residual."""; pairs = [i for i in range(1, len(ann_rev)) if 340 <= cp._day_ord(ann_rev[i][0]) - cp._day_ord(ann_rev[i - 1][0]) <= 390 and ann_rev[i][1] > 0 and ann_rev[i - 1][1] > 0]
    if not pairs: return _residual_1a(rev_q, ann_rev, min_yoy)
    if len(rev_q) < 4 or not _quarter_gap_ok([d for d, _ in rev_q[-4:]]): return None, None, "SEASONALITY_ALIENATION"
    last4 = rev_q[-4:]; idx = max((i for i in pairs if ann_rev[i][0] <= last4[-1][0]), default=pairs[-1])
    a1_end, a1_val = ann_rev[idx]; a0_val = ann_rev[idx - 1][1]; after, tail = [q for q in last4 if q[0] > a1_end], [q for q in last4 if q[0] <= a1_end]; k = len(after)
    if k == 0: return None, None, "TTM_OVERLAP_DOUBLE_COUNT"
    if k == 4 or abs((cp._day_ord(last4[-1][0]) - cp._day_ord(a1_end)) - round(91.25 * k)) > 20: return None, None, "FISCAL_CALENDAR_MISMATCH"
    r_tail, y_curr = sum(v for _, v in tail), sum(v for _, v in after); y_prior, ttm = a1_val - r_tail, y_curr + r_tail
    if y_prior <= 0 or y_curr <= 0: return None, None, "YTD_NON_MONOTONE_OR_RESTATED"
    g_prev = a1_val / a0_val - 1.0
    if k in (2, 3): return y_curr / y_prior - 1.0, g_prev, None
    if max(v for _, v in last4) / ttm > 0.55: return None, None, "SEASONALITY_ALIENATION"
    g_ytd, g_curr = y_curr / y_prior - 1.0, ttm / a1_val - 1.0; return (g_curr, g_prev, None) if (ttm > a1_val > a0_val and g_ytd >= min_yoy and g_curr >= min_yoy and g_prev >= min_yoy) else (g_curr, g_prev, "YOY_NOT_CONFIRMED_2Q")
def evaluate_global_symbol(symbol: str, series: dict[str, Any] | None, day: date, inp: Any, *, tw_row: dict[str, Any] | None = None, nonus_basis: dict[str, Any] | None = None) -> dict[str, Any]:
    import dynamic_pool as dp; cfg, q_cfg, asof, cut, sym = inp.cfg, inp.cfg["quality"], day.isoformat(), day.year * 10000 + day.month * 100 + day.day, str(symbol).upper(); market, roster_meta, rot_sub, layer_info, fb = market_code_of(sym), _dattr(inp, "global_identity").get(sym) or {}, _dattr(inp, "rotation_subindustries").get(sym), _dattr(inp, "static_layers").get(sym), _dattr(inp, "fallback_names"); tw_sec = str((tw_row or {}).get("sector") or "").strip(); layer, industry, phase = (rot_sub[0] if rot_sub else (layer_info[0] if layer_info else None)), (rot_sub[1] if rot_sub else (tw_sec or (layer_info[1] if layer_info else f"{MARKET_ZH.get(market, market)}・{roster_meta['sector']}" if roster_meta.get("sector") else f"{MARKET_ZH.get(market, market)}市場標的"))), _dattr(inp, "phases").get(sym); layer_ev, name, basis_ccy = ("SUBINDUSTRY_MAPPED" if (rot_sub or tw_sec or layer) else "FUNDAMENTAL_SCREENED"), (tw_row or {}).get("name") or roster_meta.get("name") or fb.get(sym) or "", (nonus_basis.get("currency") if isinstance(nonus_basis, dict) else None)
    if isinstance(nonus_basis, dict) and not basis_ccy and isinstance(ops := nonus_basis.get("operands"), list) and ops and isinstance(ops[0], list) and ops[0] and isinstance(ops[0][0], dict): basis_ccy = ops[0][0].get("unit")
    series_ccy = nsf.currency(series) if series else None; report_ccy = series_ccy or basis_ccy or roster_meta.get("currency") or MARKET_TO_CCY.get(market, "USD"); fx_rates, pit_conn = _dattr(inp, "fx_rates", {"USD": 1.0}), getattr(inp, "_conn", None) or (c if isinstance(c := getattr(inp, "global_pit", None), sqlite3.Connection) else None); memo = inp.fx_memo if isinstance(inp, _PitView) else getattr(inp, "__dict__", {}).setdefault("_fx_memo", {}).setdefault(asof, {}) if hasattr(inp, "__dict__") else {}; fx_get = lambda ccy: 1.0 if str(ccy).upper() == "USD" else memo[ccy] if ccy in memo else memo.setdefault(ccy, spot_fx_usd(pit_conn, ccy, asof, fallback=fx_rates)[0] if pit_conn is not None else fx_usd(ccy, fx_rates)); flow_fx = lambda e_ord: memo[k] if (k := (report_ccy, e_ord)) in memo else memo.setdefault(k, _flow_fx(pit_conn, report_ccy, e_ord, day, asof, report_fx, fx_rates)); report_fx, raw_quote_ccy = fx_get(report_ccy), _dattr(inp, "price_currencies").get(sym) or ("GBX" if market == "UK" and str(roster_meta.get("currency") or "").strip().upper() not in ("USD", "EUR") else MARKET_TO_CCY.get(market, str(report_ccy))); quote_fx, leads_attr, sic = fx_get(raw_quote_ccy), getattr(inp, "leads", None), roster_meta.get("sic") or (tw_row or {}).get("sic")
    base: dict[str, Any] = {"symbol": sym, "cik": None, "name": str(name).strip(), "market": market, "currency": str(report_ccy).upper(), "quote_currency": str(raw_quote_ccy), "fx_usd_per_unit": report_fx, "flow_fx_usd_per_unit": report_fx, "fx_basis": "FX_SPOT_FALLBACK", "sic": sic, "sic_group": str(sic)[:2] if sic else None, "layer": layer, "layer_evidence": layer_ev, "industry": industry, "score": 0.0, "basis": "NO_REVENUE_BASIS", "eligible": False, "exit_reason": None, "flags": [], "equity_capture": "NONE", "phase": phase, "yoy": None, "quarter": None, "ready": True, "wait_reason": None, "why_zh": "", "shares_yoy": None, "gross_margin": None, "lead": sym in (leads_attr if isinstance(leads_attr, (set, frozenset, list, tuple)) else ())}
    if report_fx is None: return {**base, "exit_reason": "NO_FX_RATE"}
    bars = inp.bars(sym) if hasattr(inp, "bars") else []; halted = is_halted_5d(bars, day, max_bad_days=int((cfg.get("gates") or {}).get("halt_max_days_5d", cfg.get("halt_max_days_5d", 2)))); rev_map: dict[str, float] = {d: v for d, v in (_pit_rows(series, "quarterlyTotalRevenue", asof) if series else ()) if v > 0}; ([rev_map.__setitem__(end_s, float(val)) for rq in nonus_basis.get("revenue_quarters") or () if cp.parse_iso_day(end_s := str(rq.get("end") or "")) and end_s <= asof and _pos_finite(val := rq.get("revenue")) and end_s not in rev_map] if isinstance(nonus_basis, dict) and (not series_ccy or not basis_ccy or str(basis_ccy).upper() == str(series_ccy).upper()) else None); rev_q, ann_rev, cision_y = sorted(rev_map.items()), (_pit_rows(series, "annualTotalRevenue", asof) if series else []), _cision_yoy(inp, sym, asof)
    if len(rev_q) < 2 and not ann_rev and cision_y is None: return {**base, "exit_reason": "INSUFFICIENT_QUARTER_HISTORY", "ready": False, "wait_reason": "COLD_START_NO_GLOBAL_HISTORY"}
    last4_ends = [d for d, _ in rev_q[-4:]] if len(rev_q) >= 4 else []; q_ok = len(rev_q) >= 4 and _quarter_gap_ok(last4_ends); semi_ok = (not q_ok) and len(rev_q) >= 4 and _semi_gap_ok(last4_ends)
    if not q_ok and not semi_ok:
        end, cur_v = (rev_q[-1][0] if rev_q else (ann_rev[-1][0] if ann_rev else None)), (rev_q[-1][1] if rev_q else None); ago_v = _year_ago_val(rev_q, end) if rev_q and end else None; yoy = (cur_v / ago_v - 1.0) if cur_v is not None and ago_v and ago_v > 0 else cision_y; yoy = (ann_rev[-1][1] / a_prev - 1.0) if yoy is None and len(ann_rev) >= 2 and (a_prev := _year_ago_val(ann_rev, ann_rev[-1][0])) and ann_rev[-1][1] > 0 else yoy; q_last_d, afresh = (cp.parse_iso_day(rev_q[-1][0]) if rev_q else None), lambda r, qd: bool(r and (ad := cp.parse_iso_day(r[-1][0])) is not None and (day - ad).days <= MAX_ANNUAL_PROXY_AGE_DAYS and (qd is None or (qd - ad).days <= MAX_ANNUAL_TO_QUARTER_LAG_DAYS)); ann_fresh = afresh(ann_rev, q_last_d); rev_ttm = ann_rev[-1][1] if ann_fresh else None; end_d = cp.parse_iso_day(end) or (cp.parse_iso_day(ann_rev[-1][0]) if ann_rev else None) or day; eff_flow_fx, fx_basis = flow_fx(end_d.toordinal()); rev_ttm_usd = rev_ttm * eff_flow_fx if rev_ttm is not None else None; gp_q, gp_a = (_pit_rows(series, "quarterlyGrossProfit", asof) if series else []), (_pit_rows(series, "annualGrossProfit", asof) if series else []); gp_a_fresh = afresh(gp_a, q_last_d); same_gp = bool(gp_q and end and gp_q[-1][0] == end); gp_latest, rev_den = (gp_q[-1][1] if same_gp else (gp_a[-1][1] if gp_a_fresh else (gp_q[-1][1] if gp_q else None))), (cur_v if same_gp and cur_v else (rev_ttm if gp_a_fresh else cur_v)); gm, shares_yoy = ((gp_latest / rev_den) if gp_latest is not None and rev_den and rev_den > 0 else None), _series_yoy(series, "quarterlyOrdinarySharesNumber", asof, a_key="annualOrdinarySharesNumber", min_q=2); metrics = {"revenue_yoy": yoy, "revenue_yoy_prev": None, "gross_margin": gm, "gross_margin_change": None, "shares_yoy": shares_yoy}; eq_sev, eq_flags = dp.equity_capture_severity(metrics, None, False, inp.limits, cfg); dil_lim = float(_dattr(inp, "limits").get(cfg["gates"]["dilution_pct_policy_key"], 20.0)); _, _, b_partial_err = _audited_residual_bridge(rev_q, ann_rev, q_cfg["yoy_confirm_min"]); blocker = ("DILUTION_BLOCK" if shares_yoy is not None and shares_yoy * 100 >= dil_lim else "REVENUE_TTM_BELOW_MIN" if rev_ttm_usd is not None and rev_ttm_usd < q_cfg["revenue_ttm_min_usd"] else "GROSS_PROFIT_NONPOSITIVE" if gp_latest is not None and gp_latest * eff_flow_fx <= float(q_cfg.get("gross_profit_min_usd", 0.0)) else b_partial_err if b_partial_err and rev_q else "YOY_NOT_CONFIRMED_2Q" if yoy is not None and yoy < q_cfg["yoy_confirm_min"] else "INSUFFICIENT_QUARTER_HISTORY" if len(rev_q) < 4 else "PERIOD_LENGTH_MISMATCH"); wait = "COLD_START_NO_GLOBAL_HISTORY" if blocker == "INSUFFICIENT_QUARTER_HISTORY" and len(rev_q) < 4 else None; flags = [*eq_flags, *(("QUARTER_GAP_DETECTED",) if len(rev_q) >= 4 else ("PARTIAL_QUARTER_FEED",)), *(("STALE_ANNUAL_PROXY",) if (ann_rev and not ann_fresh) else (("ANNUAL_REVENUE_PROXY",) if rev_ttm is not None else ())), "PARTIAL_BASIS"]; base.update(basis="PARTIAL" if yoy is not None else "NO_REVENUE_BASIS", yoy=yoy, quarter=end, flags=flags, equity_capture=eq_sev, exit_reason=blocker, ready=wait is None, wait_reason=wait, flow_fx_usd_per_unit=eff_flow_fx, fx_basis=fx_basis, shares_yoy=None if shares_yoy is None else round(shares_yoy, 4), gross_margin=None if gm is None else round(gm, 4), why_zh=_global_why_zh(market, str(report_ccy).upper(), metrics, 0.0, flags) if yoy is not None else f"{MARKET_ZH.get(market, market)}（{report_ccy}）季度財報缺漏，未能通過 Serenity 連續檢核"); base["serenity_audit"], base["archetype"] = build_serenity_audit(base, metrics, flags, cfg), archetype_of(sym, f"{industry} {layer or ''}", metrics); return base
    flags, tw_confirmed = (["SEMI_ANNUAL_2H_BASIS"] if semi_ok else []), False
    if semi_ok: ttm_ends, prev_ttm_ends, end, rev_ttm = last4_ends[-2:], last4_ends[-4:-2], last4_ends[-1], rev_q[-1][1] + rev_q[-2][1]; yoy, yoy_prev, ago_rev, rev_basis_tag = ((rev_q[-1][1] / rev_q[-3][1] - 1.0) if rev_q[-3][1] > 0 else None), ((rev_q[-2][1] / rev_q[-4][1] - 1.0) if rev_q[-4][1] > 0 else None), (rev_q[-3][1] if rev_q[-3][1] > 0 else None), "SEMI_ANNUAL_2H_BASIS"
    else: ttm_ends, p4_cand, end, rev_ttm = last4_ends, ([d for d, _ in rev_q[-8:-4]] if len(rev_q) >= 8 else []), last4_ends[-1], sum(v for _, v in rev_q[-4:]); prev_ttm_ends, ago_rev, prev_ago_rev = (p4_cand if len(p4_cand) == 4 and _quarter_gap_ok(p4_cand) else []), _year_ago_val(rev_q, end), _year_ago_val(rev_q, rev_q[-2][0]); yoy, yoy_prev, rev_basis_tag = ((rev_q[-1][1] / ago_rev - 1.0) if ago_rev and ago_rev > 0 else None), ((rev_q[-2][1] / prev_ago_rev - 1.0) if prev_ago_rev and prev_ago_rev > 0 else None), "QUARTERLY"
    end_dt_ord = cp._day_ord(end); eff_flow_fx, fx_basis = flow_fx(end_dt_ord); stale, rev_ttm_usd, cur_rev, rev_q_equiv = (day.toordinal() - end_dt_ord) > FRESH_QUARTER_DAYS, rev_ttm * eff_flow_fx, rev_q[-1][1], rev_ttm / 4.0; bridge_blocker = None
    if market == "TW" and yoy is not None and (g_tw_3m := _tw_3m_bridge(sym, day, end, rev_q, tw_row, inp)) is not None: yoy_prev, yoy, tw_confirmed, rev_basis_tag = yoy, 0.70 * g_tw_3m + 0.30 * yoy, True, "TW_MONTHLY_HYBRID"; flags.extend(["TW_OFFICIAL_MONTHLY_CONFIRM", "TW_MONTHLY_3M_BRIDGE"])
    if not semi_ok and (yoy is None or yoy_prev is None):
        bg, bg_prev, b_err = _five_q_annual_bridge(rev_q, ann_rev)
        if (bg, bg_prev, b_err) == (None, None, None): bg, bg_prev, b_err = _audited_residual_bridge(rev_q, ann_rev, q_cfg["yoy_confirm_min"])
        if b_err in ("TTM_OVERLAP_DOUBLE_COUNT", "FISCAL_CALENDAR_MISMATCH", "YTD_NON_MONOTONE_OR_RESTATED", "SEASONALITY_ALIENATION"): bridge_blocker = b_err
        elif bg is not None and bg_prev is not None: yoy, yoy_prev, rev_basis_tag = bg, bg_prev, "AUDITED_RESIDUAL_BRIDGE"; flags.append("NONUS_AUDITED_RESIDUAL_BRIDGE"); bridge_blocker = b_err if b_err is not None else bridge_blocker
    f_fresh, cadence_kind, overdue_days = statutory_freshness([d for d, _ in rev_q], market, day, basis="SEMI_ANNUAL_2H_BASIS" if semi_ok else ("TW_MONTHLY_HYBRID" if tw_confirmed else None)); gp_q, gp_ttm, oi_q, oi_ttm, ni_ttm, cfo_ttm, fcf_ttm, total_assets, cash_val, shares_yoy, ar_yoy, inv_yoy, extras = _nonsec_ttm_pack(series, asof, ttm_ends, prev_ttm_ends, rev_q); gm, gp_cur, gp_ago = ((gp_ttm / rev_ttm) if gp_ttm is not None and rev_ttm > 0 else None), dict(gp_q).get(end), _year_ago_val(gp_q, end); gm_chg = (gp_cur / cur_rev - gp_ago / ago_rev) if gp_cur is not None and gp_ago is not None and cur_rev > 0 and ago_rev and ago_rev > 0 else None; sh_rows = (_pit_rows(series, "quarterlyOrdinarySharesNumber", asof) or _pit_rows(series, "annualOrdinarySharesNumber", asof)) if series else []; quote_fx, adj_q_ccy, scale_quarantine = _lse_scale_check(market, raw_quote_ccy, quote_fx, bars, cut, end, rev_ttm, rev_ttm_usd, gp_ttm, ann_rev, sh_rows[-1][1] if sh_rows else None, series); p_rev, p_oi = (sum(v for k, v in rev_q if k in set(prev_ttm_ends)) if prev_ttm_ends else None), (_ttm_at(oi_q, prev_ttm_ends) if prev_ttm_ends else None); flags.extend(fl for cond, fl in ((scale_quarantine, "CURRENCY_SCALE_QUARANTINE"), (not scale_quarantine and str(adj_q_ccy) != str(raw_quote_ccy), "GBX_TO_GBP_NORMALIZED"), (any(a[1] > 0 and b[1] / a[1] - 1.0 >= q_cfg["step_change_qoq"] for a, b in zip(rev_q[-5:], rev_q[-4:])), "REVENUE_STEP_CHANGE"), (gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_contract_flag", -0.03)), "GROSS_MARGIN_CONTRACTING"), (oi_ttm is not None and oi_ttm > 0 and rev_ttm > 0 and (yoy or 0.0) >= 0.20 and p_rev and p_oi is not None and (p_oi <= 0 or (oi_ttm / rev_ttm - p_oi / p_rev) >= 0.01), "OPERATING_LEVERAGE_CONFIRMED"), (oi_ttm is not None and oi_ttm > 0 and cfo_ttm is not None and cfo_ttm < 0, "CASH_CONVERSION_WEAK"), (fcf_ttm is not None and fcf_ttm > 0, "FCF_POSITIVE_CONFIRMED"), (yoy is not None and ar_yoy is not None and ar_yoy > yoy + float(q_cfg.get("receivables_outpacing_gap", 0.25)), "RECEIVABLES_OUTPACING_REVENUE"), (yoy is not None and inv_yoy is not None and inv_yoy > yoy + float(q_cfg.get("inventory_outpacing_gap", 0.25)), "INVENTORY_OUTPACING_REVENUE")) if cond); raw_quote_ccy = adj_q_ccy; quality = ("CURRENCY_SCALE_QUARANTINE" if scale_quarantine else "STALE_FILING_OVERDUE" if overdue_days > 90 else "REVENUE_TTM_BELOW_MIN" if rev_ttm_usd < q_cfg["revenue_ttm_min_usd"] else bridge_blocker if bridge_blocker is not None else "YOY_NOT_CONFIRMED_2Q" if yoy is None or yoy_prev is None or yoy < q_cfg["yoy_confirm_min"] or yoy_prev < q_cfg["yoy_confirm_min"] else "REVENUE_CONCEPT_PARTIAL" if gp_ttm is not None and gp_ttm > q_cfg["gross_profit_to_revenue_max"] * rev_ttm else "GROSS_PROFIT_NONPOSITIVE" if gp_ttm is not None and gp_ttm * eff_flow_fx <= float(q_cfg.get("gross_profit_min_usd", 0.0)) else "SEVERE_MARGIN_COLLAPSE" if gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_collapse_max", -0.10)) else "FUNDING_RUNWAY_CRITICAL" if oi_ttm is not None and oi_ttm < 0 and cfo_ttm is not None and cfo_ttm < 0 and cash_val is not None and cash_val >= 0 and 4.0 * cash_val / abs(cfo_ttm) < float(q_cfg.get("funding_runway_min_quarters", 4.0)) else None); cs = top20.capture_score({"revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "gross_margin_change": gm_chg, "rpo_yoy": None})[0] if yoy is not None else 0.0; metrics = {"asof": asof, "quarter_end": end, "revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "revenue_acceleration": None if yoy is None or yoy_prev is None else (yoy - yoy_prev), "gross_margin": gm, "gross_margin_change": gm_chg, "rpo_yoy": None, "shares_yoy": shares_yoy, "offerings_12m": None, "late_notices_12m": None, "capture_score": round(cs, 4), "revenue_ttm": rev_ttm, "revenue_ttm_usd": rev_ttm_usd, "stale": stale, "rev_q_equiv": rev_q_equiv, "ebit": oi_ttm, "ebit_prior": p_oi, "revenue": rev_ttm, "revenue_prior": p_rev, "net_income": ni_ttm, "cfo": cfo_ttm, "cfo_ttm": cfo_ttm, "total_assets": total_assets, "fcf_margin": _div(fcf_ttm, rev_ttm), "cash": cash_val, "ar_yoy": ar_yoy, "inventory_yoy": inv_yoy, **extras, "disclosure_regime": "TW_MONTHLY_PIT" if market == "TW" else "NONUS_IFRS_OR_LOCAL", "flags": flags}; eq_sev, eq_flags = dp.equity_capture_severity(metrics, None, False, inp.limits, cfg); flags.extend(eq_flags); metrics["equity_capture"] = eq_sev; tier1_ok = (not stale) and (overdue_days <= 90) and (quality is None) and (eq_sev not in ("DESTROYED", "STRUCTURAL_DISQUALIFIER")) and (phase not in cfg["gates"]["phase_excluded"]) and (not halted); lead_conf = lead_fn(sym, day, metrics) if callable(lead_fn := getattr(inp, "lead_confidence_for", None)) else cp.finite_float(_dattr(inp, "lead_confidences").get(sym))
    if yoy is None: score, basis = 0.0, "NO_REVENUE_BASIS"
    else: score, basis, res5 = score_v5(metrics, sic=sic, text=f"{industry} {layer or ''}".strip(), symbol=sym, lead_confidence=lead_conf, freshness=f_fresh, tier1_eligible=tier1_ok); base["phase"] = phase = dp.cyclical_peak_phase(res5, metrics, flags, phase)
    flags.extend(erosion_flags(metrics, flags, q_cfg) + (["PARTIAL_BASIS"] if basis not in ("FULL", "V5_CONTINUOUS") else [])); liq, pending = dp.liquidity(bars, day, cfg, fx_rate=quote_fx), (inp.pending_for(day) if callable(getattr(inp, "pending_for", None)) else getattr(inp, "pending", {})); reason = dp.gate_reason(metrics, sym in pending, phase, liq, None, inp.limits, cfg, quality, eq_severity=eq_sev, actions_corrupt=bool(isinstance(pending, dict) and pending.get("__CORPORATE_ACTIONS_CORRUPT__"))); reason = "STALE_FILING_OVERDUE" if overdue_days > 90 and reason in (None, "STALE_FACTS") else reason; reason = "HALTED_OR_ILLIQUID" if halted and reason in (None, "ILLIQUID", "NO_PRICE_DATA", "HALTED_5D") else reason; base.update(score=score, basis=basis, yoy=yoy, quarter=end, revenue_ttm_usd=metrics.get("revenue_ttm_usd"), flags=flags, equity_capture=eq_sev, liquidity=liq, eligible=reason is None, quote_currency=str(raw_quote_ccy), flow_fx_usd_per_unit=eff_flow_fx, fx_basis=fx_basis, freshness=round(f_fresh, 6), cadence=cadence_kind, overdue_days=overdue_days, revenue_basis=rev_basis_tag, shares_yoy=None if shares_yoy is None else round(shares_yoy, 4), gross_margin=None if gm is None else round(gm, 4), exit_reason=reason, why_zh=_global_why_zh(market, str(report_ccy).upper(), metrics, score, flags) if yoy is not None else "")
    if (_fast_bisect_bars(bars, cut) if getattr(bars, "_sorted_ok", False) else sum(1 for b in bars if b[0] <= cut)) < cfg["cold_start"]["min_bars"]: base.update(ready=False, wait_reason="COLD_START_NO_BARS")
    elif cfg["cold_start"].get("require_name") and not base["name"]: base.update(ready=False, wait_reason="COLD_START_NO_NAME")
    elif not tw_confirmed and reason == "YOY_NOT_CONFIRMED_2Q" and len(rev_q) < 6: base.update(ready=False, wait_reason="COLD_START_NO_GLOBAL_HISTORY")
    base["serenity_audit"], base["archetype"] = build_serenity_audit(base, metrics, flags, cfg), archetype_of(sym, f"{industry} {layer or ''}", metrics); return base
def evaluate_global(inp: Any, days: list[date], pinned_symbols: Iterable[str] = ()) -> dict[date, dict[str, dict[str, Any]]]:
    cfg, cand_cfg = inp.cfg, inp.cfg.get("candidates") or {}
    if not cand_cfg.get("global_enabled", True): return {d: {} for d in days}
    nonsec_syms, nonus_bases, tw_by_sym, borderless = _dattr(inp, "nonsec_symbols"), _dattr(inp, "nonus_bases_full"), _tw_by(inp), bool(cand_cfg.get("borderless_global_mode")); cap, conn, fx = int(cand_cfg.get("borderless_prefilter_top", 0) if borderless else cand_cfg.get("global_prefilter_top", 300)), (c if borderless and isinstance(c := getattr(inp, "global_pit", None), sqlite3.Connection) else None), _dattr(inp, "fx_rates", {"USD": 1.0}); funnels = {d: run_global_funnel(conn, d.isoformat(), cfg, fx) for d in days} if conn is not None else {}; pit_series, all_syms = {d: f["series"] for d, f in funnels.items()}, {str(s).upper() for s in (*nonsec_syms, *nonus_bases, *(s for f in funnels.values() for s in f["ranked"])) if market_code_of(s) != "US"}; seq = lambda attr, typ: (v if isinstance(v := getattr(inp, attr, None), typ) else ()); pinned = all_syms & {str(s).upper() for s in (*seq("leads", (set, frozenset, list, tuple)), *seq("active_nonus", (set, frozenset, list, tuple)), *nonus_bases, *tw_by_sym, *pinned_symbols) if market_code_of(s) != "US"}; series_for = lambda s, d: (pit_series.get(d) or {}).get(s) or nonsec_syms.get(s); _pk = lambda sym, d: (0, -(rows[-1][1] / ago - 1.0), sym) if len(rows := _pit_rows(series_for(sym, d) or {}, "quarterlyTotalRevenue", d.isoformat())) >= 5 and rows[-1][1] > 0 and (ago := _year_ago_val(rows, rows[-1][0])) and ago > 0 else (1, 0.0, sym); targets = {d: sorted(all_syms if borderless and cap <= 0 else pinned | set(sorted(all_syms - pinned, key=lambda s: _pk(s, d))[:max(0, cap - len(pinned))])) for d in days}; view = {d: _PitView(inp, conn, d.isoformat(), {s: v["ccy"] for s, v in funnels[d]["features"].items() if v.get("ccy")}) for d in days} if conn is not None else {}; return {d: {s: evaluate_global_symbol(s, series_for(s, d), d, view.get(d, inp), tw_row=tw_by_sym.get(s), nonus_basis=nonus_bases.get(s)) for s in targets[d]} for d in days}  # prefilter ranks each day on its own PIT rows: no later filing picks an earlier day's targets
def runtime_bars(root: Path, sym: str, as_of: date, n: int = 260) -> list[dict[str, Any]]:
    if not _SYM_OK.fullmatch(sym) or not isinstance(raw := cp.safe_read_json(Path(root) / "data/cache/universe_prices/bars" / cp.bar_cache_name(sym), []), list) or not raw: return []
    cut, out = as_of.year * 10000 + as_of.month * 100 + as_of.day, []
    for b in raw:
        if not (isinstance(b, list) and len(b) >= 3 and type(b[0]) is int and b[0] <= cut and (c := cp.pos_float(b[2]) or cp.pos_float(b[1]))): continue
        raw_c = cp.pos_float(b[1]); o, h, lo = ((cp.pos_float(b[k]) if len(b) >= 7 else None) for k in (4, 5, 6)); rec = {"open": o * (sc := c / raw_c), "high": h * sc, "low": lo * sc, "ohlc_real": True} if raw_c and o and h and lo and lo <= min(o, raw_c) and max(o, raw_c) <= h else {"open": c, "high": c, "low": c, "ohlc_real": False}; out.append({"date": f"{b[0] // 10000:04d}-{b[0] // 100 % 100:02d}-{b[0] % 100:02d}", "close": c, **rec, "volume": cp.finite_float(b[3]) if len(b) > 3 else None})
    return out[-n:]
def adapt_chain(cycle_maps: Iterable[Any], as_of: date) -> dict[str, Any] | None:
    best: dict[tuple[str, float, str], tuple[str, dict[str, Any]]] = {}; spot: list[Any] = [None, ""]
    for cycles in cycle_maps:
        for cyc in cycles.values() if isinstance(cycles, dict) else ():
            if not isinstance(cyc, dict) or (exp := cp.parse_iso_day(cyc.get("expiry"))) is None or exp < as_of: continue
            ts, st = str(cyc.get("timestamp") or ""), cyc.get("strategies") if isinstance(cyc.get("strategies"), dict) else {}; col = st.get("collar") if isinstance(st.get("collar"), dict) else {}
            for typ, s in ([("C", s) for s in (*(cyc.get("suggestions") or ()), cyc.get("middle_suggestion"))] if cyc.get("strategy") == "COVERED_CALL" else []) + [("P", s) for s in ((st.get("csp") or {}).get("suggestions") or ())] + [("P", col.get("put"))] + [("C", i.get("call")) for i in col.get("items") or () if isinstance(i, dict)]:
                if isinstance(s, dict) and (k := cp.pos_float(s.get("strike"))) is not None:
                    d = cp.finite_float(s.get("delta")); key = (typ, k, exp.isoformat())
                    if key not in best or ts >= best[key][0]: best[key] = (ts, {"type": typ, "strike": k, "expiry": key[2], "bid": cp.finite_float(s.get("bid")), "ask": cp.finite_float(s.get("ask")), "delta": None if d is None else (-abs(d) if typ == "P" else abs(d)), **{f: cp.finite_float(s.get(f)) for f in ("iv", "oi", "volume")}})
            if cp.pos_float(cyc.get("spot")) and ts >= spot[1]: spot = [float(cyc["spot"]), ts]
    rows = sorted((r for _, r in best.values()), key=lambda r: (r["expiry"], r["type"], r["strike"])); return {"spot": spot[0], "rows": rows, "basis": "PUBLIC_DELAYED_SUGGESTIONS"} if rows and spot[0] else None
def _pair(series: dict[str, Any], keys: tuple[str, ...], asof: str) -> tuple[float | None, float | None, str | None]:
    first: tuple[float | None, float | None, str | None] = (None, None, None)
    for k in keys:
        if rows := _pit_rows(series, k, asof):
            cur = (rows[-1][1], _year_ago_val(rows, rows[-1][0]), rows[-1][0])
            if cur[1] is not None: return cur
            first = first if first[0] is not None else cur
    return first
def _nonus_fin(series: dict[str, Any], asof: str) -> dict[str, Any]:
    rev = [(d, v) for d, v in _pit_rows(series, "quarterlyTotalRevenue", asof) if v > 0]; ends = [d for d, _ in rev[-4:]]; ttm = (lambda k: _ttm_at(_pit_rows(series, k, asof), ends)) if len(ends) == 4 and _quarter_gap_ok(ends) else (lambda k: None); p = {k: _pair(series, keys, asof) for k, keys in (("rev", ("quarterlyTotalRevenue", "annualTotalRevenue")), ("ra", ("annualTotalRevenue",)), ("gp", ("annualGrossProfit",)), ("oi", ("annualOperatingIncome",)), ("inv", ("quarterlyInventory", "annualInventory")), ("ar", ("quarterlyAccountsReceivable", "annualAccountsReceivable")), ("sh", ("quarterlyOrdinarySharesNumber", "annualOrdinarySharesNumber")), ("sh_mkt", ("quarterlyActualShares", "quarterlyOrdinarySharesNumber", "annualOrdinarySharesNumber")), ("cash", ("quarterlyCashAndCashEquivalents", "annualCashAndCashEquivalents")), ("debt", ("quarterlyTotalDebt", "annualTotalDebt")), ("fcf", ("annualFreeCashFlow",)), ("ni", ("annualNetIncome",)))}; yoy, (ra, ra0, _), (gp, gp0, _), (oi, oi0, _) = (lambda k: (p[k][0] / p[k][1] - 1.0) if p[k][0] is not None and p[k][1] and p[k][1] > 0 else None), p["ra"], p["gp"], p["oi"]; rev_ttm, gp_ttm, oi_ttm = (sum(v for _, v in rev[-4:]) if ttm("quarterlyTotalRevenue") else None), ttm("quarterlyGrossProfit"), ttm("quarterlyOperatingIncome"); gm, ga, gm0 = _div(gp_ttm, rev_ttm) or _div(gp, ra), _div(gp, ra), _div(gp0, ra0); ni_ttm, cfo_ttm, debt, cash = ttm("quarterlyNetIncome") or p["ni"][0], ttm("quarterlyOperatingCashFlow"), p["debt"][0], p["cash"][0]; fcf_ttm = fq if (fq := ttm("quarterlyFreeCashFlow")) is not None else cfo_ttm - abs(cap_t) if cfo_ttm is not None and (cap_t := ttm("quarterlyCapitalExpenditure")) is not None else p["fcf"][0] if p["fcf"][2] and cp._day_ord(p["rev"][2] or asof) - cp._day_ord(p["fcf"][2]) <= MAX_ANNUAL_TO_QUARTER_LAG_DAYS else None; gchg = ga - gm0 if ga is not None and gm0 is not None else None
    return {"revenue_ttm": rev_ttm if rev_ttm is not None else ra, "revenue_basis": "TTM_4Q" if rev_ttm is not None else ("FISCAL_YEAR" if ra else None), "gross_profit_ttm": gp_ttm if gp_ttm is not None else gp, "operating_income_ttm": oi_ttm if oi_ttm is not None else oi, "net_income_ttm": ni_ttm, "fcf_ttm": fcf_ttm, **{k: abs(cv) if (cv := ttm(f"quarterly{s}")) is not None else None for k, s in (("sbc_ttm", "StockBasedCompensation"), ("buyback_ttm", "RepurchaseOfCapitalStock"), ("dividends_ttm", "CashDividendsPaid"))}, "cash": cash, "net_debt": debt - cash if debt is not None and cash is not None else None, "shares": p["sh_mkt"][0], "shares_year_ago": p["sh"][1], "quarter_end": p["rev"][2], "revenue_source": "nonsec_fundamentals", "unit_economics": {"gross_margin_pct": None if gm is None else round(gm * 100, 2), "gross_margin_change_pp": None if gchg is None else round(gchg * 100, 2), "operating_margin_pct": None if (om := _div(oi_ttm, rev_ttm) or _div(oi, ra)) is None else round(om * 100, 2), "incremental_margin_pct": None if None in (oi, oi0, ra, ra0) or ra - ra0 <= 0 else round((oi - oi0) / (ra - ra0) * 100, 2), "source": "nonsec_fundamentals"}, "metrics": {"revenue_yoy": yoy("rev"), "gross_margin": gm, "gross_margin_change": gchg, "inventory_yoy": yoy("inv"), "ar_yoy": yoy("ar"), "shares_yoy": yoy("sh"), "net_income": ni_ttm, "cfo": cfo_ttm, "cfo_ttm": cfo_ttm, "cash": cash, "ebit": oi, "ebit_prior": oi0, "revenue": ra, "revenue_prior": ra0, "fcf_margin": _div(fcf_ttm, rev_ttm)}}
def _us_fin(rep: dict[str, Any], member: dict[str, Any]) -> dict[str, Any]:
    m = rep.get("metrics") if isinstance(rep.get("metrics"), dict) else {}; f = lambda k: cp.finite_float(m.get(k)); run = lambda k: v if (v := f(f"{k}_ttm")) is not None else None if f(k) is None else 4.0 * f(k); rev, rev0, oi, oi0, inc = f("revenue"), f("revenue_prior"), f("operating_income"), f("operating_income_prior"), f("incremental_operating_margin_pct"); inc = round((oi - oi0) / (rev - rev0) * 100, 2) if inc is None and None not in (rev, rev0, oi, oi0) and rev - rev0 > 0 else inc; yoy, cash, cfo, cap = (_pct(m.get("revenue_yoy_pct")) if f("revenue_yoy_pct") is not None else cp.finite_float(member.get("yoy"))), f("cash"), f("cfo_ttm"), f("capex_ttm"); debt = None if all(f(k) is None for k in ("short_term_debt", "long_term_debt", "total_debt")) else (f("total_debt") if f("total_debt") is not None else (f("short_term_debt") or 0.0) + (f("long_term_debt") or 0.0)) + (f("operating_lease_liabilities") or f("lease_liabilities") or 0.0) - (f("short_term_investments") or 0.0)  # full net debt: short + long debt + leases, less short-term investments (cash below)
    return {"revenue_ttm": run("revenue"), "revenue_basis": "TTM_4Q" if f("revenue_ttm") is not None else "RUN_RATE_4X_LATEST_QUARTER" if rev else None, "gross_profit_ttm": run("gross_profit"), "operating_income_ttm": run("operating_income"), "net_income_ttm": run("net_income"), "fcf_ttm": cfo - abs(cap) if cfo is not None and cap is not None else cp.finite_float(member.get("fcf_ttm")), "cash": cash, "net_debt": debt - cash if debt is not None and cash is not None else None, "shares": f("diluted_shares"), "shares_year_ago": None, "net_share_change_yoy_pct": f("dilution_yoy_pct"), "quarter_end": m.get("quarter_end"), "rpo_yoy": _pct(m.get("rpo_yoy_pct")), "revenue_source": "company_deep_reports (SEC XBRL)" if rev else "active_pool", "unit_economics": {"gross_margin_pct": f("gross_margin_pct"), "gross_margin_change_pp": f("gross_margin_change_pp"), "operating_margin_pct": f("operating_margin_pct"), "incremental_margin_pct": inc, "source": "company_deep_reports (SEC XBRL)" if m else "active_pool"}, "metrics": {"revenue_yoy": yoy, "gross_margin": _pct(m.get("gross_margin_pct")), "gross_margin_change": _pct(m.get("gross_margin_change_pp")), "rpo_yoy": _pct(m.get("rpo_yoy_pct")), "inventory_yoy": _pct(m.get("inventory_yoy_pct")), "shares_yoy": _pct(m.get("dilution_yoy_pct")), "net_income": f("net_income"), "cash": cash, "ebit": oi, "ebit_prior": oi0, "revenue": rev, "revenue_prior": rev0, "capex_to_revenue": _pct(m.get("capex_share_of_revenue_pct"))}}
def _dp_inputs(root: Path) -> Any:
    import dynamic_pool as dp; return dp.Inputs(root, tw_dir if (tw_dir := root / "data/cache/tw_monthly_feeds").is_dir() else None)
_seq_attr, _tw_by = (lambda o, a: v if isinstance(v := getattr(o, a, None), (list, tuple)) else ()), (lambda inp: {str(r["symbol"]).upper(): r for r in _seq_attr(inp, "tw_rows") if isinstance(r, dict) and r.get("symbol")})  # noqa: E731
def _global_scores(root: Path, syms: list[str], series: dict[str, Any], day: date, *, inp: Any = None) -> dict[str, dict[str, Any]]:
    own = inp is None
    try: inp = inp if inp is not None else (_dp_inputs(Path(root)) if syms else None); tw_by_sym = _tw_by(inp) if syms else {}; return {s: evaluate_global_symbol(s, series.get(s) or inp.nonsec_symbols.get(s), day, inp, tw_row=tw_by_sym.get(s), nonus_basis=inp.nonus_bases_full.get(s)) for s in syms} if syms else {}
    except Exception: return {}
    finally: (inp.close() if own and inp is not None else None)
def _rt_caches(root: Path) -> tuple[Any, ...]:
    pass
    rd = lambda rel: cache_doc(root, rel); pool, deep, ns, px, sf = (rd(f"cache/{r}") for r in ("active_pool.json", "company_deep_reports_latest.json", "nonsec_fundamentals/latest.json", "prices/latest.json", "sec_filings/latest.json")); reports, filings = (d if isinstance(d, dict) else {} for d in (deep.get("reports"), sf.get("records"))); series = {str(k).upper(): v for k, v in (ns.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(ns.get("symbols"), dict) else {}; quotes = {str(k).upper(): v for k, v in (px.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(px.get("symbols"), dict) else {}; fx = {"USD": 1.0} | {str(c).upper(): float(i["usd_per_unit"]) for c, i in ((px.get("fx") or {}).get("rates") or {}).items() if isinstance(i, dict) and _pos_finite(i.get("usd_per_unit"))}; chains = (rd("v342-options/market_quotes_options.json").get("options"), rd("cache/market_quotes_options.json").get("options"), rd("v342-options/options_carry_forward.json").get("cycles"), rd("cache/options_carry_forward.json").get("cycles"))
    return pool, ns, reports, filings, series, quotes, fx, chains, {str(m["symbol"]).upper(): m for m in (pool.get("members") or ()) if isinstance(m, dict) and m.get("symbol")}, load_adr_map(root / "config/option-adr-map-v1.json") if (root / "config/option-adr-map-v1.json").is_file() else load_adr_map()
def _assemble_cand(sym: str, mkt: str, day: date, asof: str, m: dict[str, Any], g: dict[str, Any], g_eff: dict[str, Any], ev: dict[str, Any], rep: dict[str, Any], q: dict[str, Any], ser: dict[str, Any] | None, fin: dict[str, Any], fx: dict[str, float], filings: dict[str, Any], chains: tuple[Any, ...], bars: list[dict[str, Any]], *, spotlight: bool, root: Path | None = None, adr_map: dict[str, Any] | None = None) -> dict[str, Any]:
    pass
    fm, rep_ccy = fin["metrics"], ("USD" if mkt == "US" else ((nsf.currency(ser) if ser else None) or (g_eff.get("currency") if spotlight else None) or MARKET_TO_CCY.get(mkt, "USD"))); q_ccy = str(q.get("currency") or (g_eff.get("quote_currency") if spotlight else None) or ("USD" if mkt == "US" else "GBX" if mkt == "UK" else MARKET_TO_CCY.get(mkt, "USD"))); q_ok = bool(q) and (not cp.canonical_day(q.get("quote_date")) or str(q["quote_date"]) <= asof); q_px = cp.pos_float(q.get("price")) if q_ok else None; price, shares = q_px or (bars[-1]["close"] if bars else None), cp.pos_float(q.get("shares")) or cp.pos_float(q.get("effective_shares")) or cp.pos_float(fin["shares"]); px_fx, fin_fx, nsc = cp.pos_float(q.get("fx_usd_per_unit")) or fx_usd(q_ccy, fx), fx_usd(rep_ccy, fx), fin.get("net_share_change_yoy_pct"); nsc = round(float(fm["shares_yoy"]) * 100, 2) if nsc is None and fm.get("shares_yoy") is not None else (round((fin["shares"] / fin["shares_year_ago"] - 1.0) * 100, 2) if nsc is None and fin["shares"] and fin["shares_year_ago"] else nsc); sic, industry, layer = m.get("sic") or (g_eff.get("sic") if spotlight else None) or rep.get("sic"), m.get("industry") or g_eff.get("industry") or "", m.get("layer") or g_eff.get("layer"); assess, ph = sa.assess(sym, sic, f"{industry} {layer or ''}".strip(), fm), rep.get("phase") if isinstance(rep.get("phase"), dict) else {}; phase, fl_ev = (m.get("phase") or g_eff.get("phase") or ph.get("operating_phase") or ph.get("phase") or assess.get("phase")), ([str(g_eff["falsifier"])] if spotlight and g_eff.get("falsifier") else []); audit = m.get("serenity_audit") or g.get("serenity_audit") or build_serenity_audit((g_eff or m) if spotlight else m, fm, list((g.get("flags") or m.get("reasons") or ()) if spotlight else (m.get("reasons") or ())), {}); audit = {**audit, "falsifiers": [*fl_ev, *(audit.get("falsifiers") or ())]} if fl_ev and not any(x in (audit.get("falsifiers") or ()) for x in fl_ev) else audit; qe = cp.parse_iso_day(fin.get("quarter_end")); review = cp.parse_iso_day(ph.get("next_review_at")) or (qe + timedelta(days=136) if qe else None); rec, floor = (filings.get(sym) if isinstance(filings.get(sym), dict) else {}), (day - timedelta(days=365)).isoformat(); vetoes = sorted({f"{k[0]}_8K_{k[2]}" for k in rec.get("kl") or () if isinstance(k, list) and len(k) >= 3 and floor <= str(k[1]) <= asof}); opt_chain = adapt_chain((c.get(sym) if isinstance(c, dict) else None for c in chains), day) or (load_taifex_local_chain(sym, root=root, as_of=day, spot=price) if mkt == "TW" and root is not None else None); adr_sym = (adr_map or {}).get(sym, {}).get("adr"); adr_chain = adapt_chain((c.get(adr_sym) if isinstance(c, dict) else None for c in chains), day) if adr_sym else None
    row = {**{k: v for k, v in fin.items() if k != "metrics"}, "symbol": sym, "name": str(m.get("name") or (g_eff.get("name") if spotlight else None) or rep.get("name") or (g.get("name") if not spotlight else None) or q.get("display") or sym)[:60], "market": mkt, "cik": m.get("cik") or (g_eff.get("cik") if spotlight else None) or rep.get("cik") or rec.get("cik"), "sic": sic, "industry": industry, "layer": layer, "score": (cp.finite_float(m.get("score")) if m else cp.finite_float(g_eff.get("score"))) or 0.0, "eligible": bool(m) or (bool(g.get("eligible")) and not bool(ev)), "exit_reason": None if m else g_eff.get("exit_reason"), "why_zh": m.get("why_zh") or g.get("why_zh") or "", "currency": rep_ccy, "quote_currency": q_ccy, "price": price, "price_source": "prices/latest" if q_px else ("universe_prices bars" if price else None), "fx_rate": px_fx, "fin_fx": fin_fx, "shares": shares, "net_share_change_yoy_pct": nsc, "revenue_yoy": fm.get("revenue_yoy"), "mcap_usd": (cp.pos_float(q.get("market_cap_usd")) if q_ok else None) or (price * shares * px_fx if price and shares and px_fx else None), "atm": rec.get("atm") if isinstance(rec.get("atm"), dict) else None, "k8": (rec.get("k8") or [])[:5], "vetoes": vetoes, "orders": rep.get("orders") if isinstance(rep.get("orders"), dict) else None, "metrics": fm, "phase": phase, "deep_report": {"as_of": rep.get("as_of"), "phase": {k: ph.get(k) for k in ("phase", "operating_phase", "constraint_families", "reasons", "next_review_at")}, "signals": [s for s in rep.get("signals") or () if isinstance(s, dict)][:6]} if rep else None, "industry_ctx": {"value_chain": " / ".join(x for x in (industry, layer) if x) or None, "constraint": "；".join([*(ph.get("reasons") or ()), *(ph.get("constraint_families") or ())][:4]) or None, "substitution_years": None, "source": "company_deep_reports.phase" if ph else "active_pool"}, "falsifiers": [{"date": review.isoformat() if review else None, "test": t, "threshold": audit.get("standard") or "serenity-100x-v1", "source": "serenity_audit"} for t in audit.get("falsifiers") or ()], "bars": bars, "chain": opt_chain, **({"adr_chain": adr_chain} if adr_chain else {}), "assessment": {k: assess.get(k) for k in ("archetype", "basis", "phase", "phase_reason", "forensic", "checks", "scorecard")}, "archetype": assess["archetype"], **{k: gv for k in ("sbc_ttm", "buyback_ttm", "dividends_ttm", "fcf_ttm", "remaining_auth_usd") if fin.get(k) is None and (gv := cp.finite_float(g_eff.get(k) if g_eff.get(k) is not None else m.get(k))) is not None}}  # US rows: USD capital-return TTMs from the live evaluation, else the sealed active_pool member
    if spotlight: row["serenity_audit"] = audit
    return row
def runtime_facts(root: Path, as_of: date) -> dict[str, Any]:
    key = (str(Path(root)), as_of.isoformat(), tuple(p.stat().st_mtime_ns if (p := Path(root) / "data" / r).is_file() else 0 for r in RUNTIME_FILES))
    if key not in _FACTS_MEMO: (len(_FACTS_MEMO) > 3 and _FACTS_MEMO.clear()); _FACTS_MEMO[key] = _build_facts(Path(root), as_of)
    return _FACTS_MEMO[key]
def _build_facts(root: Path, day: date) -> dict[str, Any]:
    asof = day.isoformat(); pool, ns, reports, filings, series, quotes, fx, chains, members, adr_map = _rt_caches(root); waiting = [s for s in (str(x).upper() for x in pool.get("waiting_global") or ()) if market_code_of(s) != "US" and s not in members]; nonus = sorted({*(s for s in members if market_code_of(s) != "US"), *waiting, *(s for s in series if market_code_of(s) != "US")}); tw_feed_syms = {str(r.get("公司代號", "")).strip() + suf for fn, suf in (("twse.json", ".TW"), ("tpex.json", ".TWO")) for r in (cp.safe_read_json(root / "data/cache/tw_monthly_feeds" / fn, [], encoding="utf-8-sig") or ()) if isinstance(r, dict) and r.get("公司代號") and _tw_ym_pit_ok(r.get("資料年月"), day)}; glob, cands = _global_scores(root, nonus, series, day), []
    for sym in [*members, *(s for s in nonus if s not in members and (s in waiting or (glob.get(s) or {}).get("eligible")))]: m, g, rep, q = members.get(sym) or {}, glob.get(sym) or {}, reports.get(sym) if isinstance(reports.get(sym), dict) else {}, quotes.get(sym) or {}; mkt, ser = market_code_of(sym), series.get(sym); fin = _us_fin(rep, m) if mkt == "US" or not ser else _nonus_fin(ser, asof); ((fin["metrics"].__setitem__("revenue_yoy", g["yoy"]), fin.__setitem__("revenue_source", "nonsec_fundamentals + tw_monthly_feeds")) if mkt != "US" and g.get("yoy") is not None and ("TW_MONTHLY_3M_BRIDGE" in (g.get("flags") or ()) or fin["metrics"].get("revenue_yoy") is None) else ((fin["metrics"].__setitem__("revenue_yoy", myoy), fin.__setitem__("revenue_source", "nonsec_fundamentals + tw_monthly_feeds" if (mkt == "TW" and ser and sym in tw_feed_syms) else "nonsec_fundamentals + active_pool")) if mkt != "US" and fin["metrics"].get("revenue_yoy") is None and (myoy := cp.finite_float(m.get("yoy"))) is not None else (fin.__setitem__("revenue_source", "nonsec_fundamentals + tw_monthly_feeds") if mkt not in ("US",) and mkt == "TW" and ser and sym in tw_feed_syms else None))); cands.append(_assemble_cand(sym, mkt, day, asof, m, g, g, {}, rep, q, ser, fin, fx, filings, chains, runtime_bars(root, sym, day), spotlight=False, root=root, adr_map=adr_map))
    cands.sort(key=lambda c: (not c["eligible"], -c["score"], c["symbol"])); return {"as_of": asof, "fx": fx, "candidates": cands, "min_us_sec_floor": 0, "tw_monthly": ns.get("tw") if isinstance(ns.get("tw"), dict) else {}}
def evaluate_workbench_symbol(root: Path, sym: str, day: date, *, inp: Any = None) -> dict[str, Any] | None:
    root, sym, asof = Path(root), str(sym).strip().upper(), day.isoformat()
    if not sym: return None
    pool, _ns, reports, filings, series, quotes, fx, chains, members, adr_map = _rt_caches(root); own = inp is None; ev = {str(e["symbol"]).upper(): e for e in (pool.get("evicted") or ()) if isinstance(e, dict) and e.get("symbol")}.get(sym) or {}; m, rep, q = members.get(sym) or {}, reports.get(sym) if isinstance(reports.get(sym), dict) else {}, quotes.get(sym) or {}; mkt, ser, g = market_code_of(sym), series.get(sym), {}
    try:
        import dynamic_pool as dp; inp = inp if inp is not None else _dp_inputs(root)
        if mkt == "US": g = (dp.evaluate_us(inp, ciks, [day]).get(day) or {}).get(sym) or {} if (ciks := [k for k, r in inp.records.items() if str(r.get("t") or "").upper() == sym]) else {}
        else: g = evaluate_global_symbol(sym, series.get(sym) or inp.nonsec_symbols.get(sym), day, inp, tw_row=_tw_by(inp).get(sym), nonus_basis=inp.nonus_bases_full.get(sym))
    except Exception: g = {}
    finally: (inp.close() if own and inp is not None else None)
    if not m and not g and not ev and not rep and not ser and not q and not runtime_bars(root, sym, day): return None
    g_eff = {**({"name": ev.get("name"), "phase": ev.get("phase"), "archetype": ev.get("archetype"), "equity_capture": ev.get("equity_capture"), "exit_reason": ev.get("gate_reason") or ev.get("reason"), "yoy": ev.get("yoy"), "shares_yoy": ev.get("shares_yoy"), "gross_margin": ev.get("gross_margin"), "score": ev.get("last_score"), "falsifier": ev.get("falsifier")} if ev else {}), **{k: v for k, v in g.items() if v is not None}}; fin = _us_fin(rep, m or g_eff) if mkt == "US" or not ser else _nonus_fin(ser, asof); fm = fin["metrics"]; [fm.__setitem__(fk, g_eff[gk]) for fk, gk in (("revenue_yoy", "yoy"), ("shares_yoy", "shares_yoy"), ("gross_margin", "gross_margin")) if fm.get(fk) is None and g_eff.get(gk) is not None]; fin["quarter_end"] = fin.get("quarter_end") or g_eff.get("quarter") or fin.get("quarter_end"); return _assemble_cand(sym, mkt, day, asof, m, g, g_eff, ev, rep, q, ser, fin, fx, filings, chains, runtime_bars(root, sym, day), spotlight=True, root=root, adr_map=adr_map)
def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None, *, extra_tickers: Iterable[str] = ()) -> dict[str, Any]:
    facts, mk = runtime_facts(Path(root), as_of), lambda c, long_t20: {**c, "ctx": {"long_top20": long_t20, "vetoes": c["vetoes"], "fx_rate": c["fx_rate"], "flags": ["FALSIFIER"] if c["phase"] in ("BROKEN", "RELIEVING") else []}}; sorted_cands = sorted(facts["candidates"], key=lambda x: (not bool(x.get("eligible", True)), -float(x.get("score") or 0), str(x.get("symbol") or ""))); top20_syms = {c["symbol"] for c in sorted_cands[:20]}; top = [mk(c, c["symbol"] in top20_syms) for c in sorted_cands]; by_sym, spotlight, shared_inp, inp_ready = {c["symbol"]: c for c in top}, [], None, False
    try:
        for s in (str(raw or "").strip().upper() for raw in extra_tickers or () if str(raw or "").strip()):
            if s in by_sym: spotlight.append(by_sym[s])
            else:
                if not inp_ready:
                    inp_ready = True
                    try: shared_inp = _dp_inputs(Path(root))
                    except Exception: shared_inp = None
                if (ev := evaluate_workbench_symbol(Path(root), s, as_of, inp=shared_inp)) is not None: spotlight.append(mk(ev, False))
    finally: (shared_inp.close() if shared_inp is not None else None)
    markets: dict[str, int] = {}; [markets.__setitem__(c["market"], markets.get(c["market"], 0) + 1) for c in top]; return {"available": bool(top), "top20": top, "spotlight": spotlight, "markets": markets, "min_us_sec_floor": 0, "as_of": as_of.isoformat(), "fx": facts["fx"], "tw_monthly": facts.get("tw_monthly") or {}}
NAME, TAX = "nonsec_fundamentals", 0.21
_rows = lambda series, key: sorted({d.isoformat(): float(v) for r in (series or {}).get(key) or [] if isinstance(r, dict) and isinstance((v := (r.get("reportedValue") or {}).get("raw") if isinstance(r.get("reportedValue"), dict) else None), (int, float)) and not isinstance(v, bool) and math.isfinite(v) and (d := cp.parse_iso_day(a := r.get("asOfDate")) or cp.try_do(lambda a=a: date.fromisoformat(str(a)), None, (TypeError, ValueError))) is not None}.items())
currency, quarters = (lambda series: next((r["currencyCode"].upper() for rows in (series or {}).values() for r in rows or [] if isinstance(r, dict) and isinstance(r.get("currencyCode"), str) and len(r["currencyCode"]) == 3), None)), (lambda series: [{"end": e, "revenue": v} for e, v in _rows(series, "quarterlyTotalRevenue") if v > 0])
_ttm = lambda series, key: (lambda rev, rows: (lambda ends: (sum(rows[e] for e in ends), ends[-1]) if len(ends) == 4 and all(e in rows for e in ends) and all(75 <= (date.fromisoformat(y) - date.fromisoformat(x)).days <= 110 for x, y in zip(ends, ends[1:])) else None)([e for e, _ in rev][-4:]))(_rows(series, "quarterlyTotalRevenue"), dict(_rows(series, key)))
annual = lambda series, need_prior=True: {'end': rows[0][0], 'revenue': rows[0][1]} if len(rows := [(e, v) for e, v in _rows(series, "annualTotalRevenue") if v > 0]) == 1 and (not need_prior) else {'end': rows[-1][0], 'revenue': rows[-1][1], 'prior': rows[-2][1]} if len(rows) >= 2 and 330 <= (date.fromisoformat(rows[-1][0]) - date.fromisoformat(rows[-2][0])).days <= 400 else None
_annual = lambda series, key: (rows[-1][1], rows[-1][0]) if (rows := _rows(series, key)) else None
def metrics(series: Any, today: date) -> dict[str, Any]:
    if not series: return {k: "NONSEC_CACHE_MISSING" for k in ("yoy", "nim", "gm", "roic", "fcf", "fm", "nde")} | {"pc": "NON_SEC"}
    no, ref, rev, out, q = "YAHOO_NO_ITEM", (lambda v, end: [v, end, end]), _ttm(series, "quarterlyTotalRevenue"), {"pc": "NON_SEC"}, _rows(series, "quarterlyTotalRevenue"); out["yoy"] = ref(round((q[-1][1] / q[-5][1] - 1) * 100, 1), q[-1][0]) if len(q) >= 5 and q[-5][1] > 0 and 330 <= (date.fromisoformat(q[-1][0]) - date.fromisoformat(q[-5][0])).days <= 400 else no
    if out["yoy"] == no and (ann := annual(series)): out["yoy"], out["yb"] = ref(round((ann["revenue"] / ann["prior"] - 1) * 100, 1), ann["end"]), ref(1, ann["end"])
    if out["yoy"] == no and _rows(series, "annualTotalRevenue"): out["yoy"] = "YAHOO_ONE_YEAR_ONLY"
    quarters_ok = rev is not None; ttm = lambda key: _ttm(series, "quarterly" + key) if quarters_ok else _annual(series, "annual" + key)
    if not quarters_ok and (rev := _annual(series, "annualTotalRevenue")): out["tb"] = ref(1, rev[1])
    ni, gp, fcf, oi = ttm("NetIncome"), ttm("GrossProfit"), ttm("FreeCashFlow"), ttm("OperatingIncome"); out["nim"] = ref(round(ni[0] / rev[0] * 100, 1), ni[1]) if rev and ni and rev[0] > 0 else no; out["gm"] = ref(round(gp[0] / rev[0] * 100, 1), gp[1]) if rev and gp and rev[0] > 0 else no; out["fcf"], out["fm"] = (ref(round(fcf[0]), fcf[1]) if fcf else no), (ref(round(fcf[0] / rev[0] * 100, 1), fcf[1]) if rev and fcf and rev[0] > 0 else no); debt, cash, eq, ebitda = _annual(series, "annualTotalDebt"), _annual(series, "annualCashAndCashEquivalents"), _annual(series, "annualStockholdersEquity"), _annual(series, "annualEBITDA"); out["nde"] = ref(round((debt[0] - cash[0]) / ebitda[0], 2), debt[1]) if debt and cash and ebitda and ebitda[0] > 0 else no; at = oi[1] if oi else None; bal = lambda qk, ak: got if (got := dict(_rows(series, qk)).get(at)) is not None else (a[0] if (a := _annual(series, ak)) and a[1] == at else None); d_, c_, e_ = bal("quarterlyTotalDebt", "annualTotalDebt"), bal("quarterlyCashAndCashEquivalents", "annualCashAndCashEquivalents"), bal("quarterlyStockholdersEquity", "annualStockholdersEquity"); ic = None if None in (d_, c_, e_) else d_ + e_ - c_; out["roic"] = ref(round(oi[0] * (1 - TAX) / ic * 100, 1), oi[1]) if oi and ic is not None and ic > 0 else no; return out
nsf = sys.modules[__name__]
from datetime import datetime
import gzip
import json
# --- merged from sec_universe_t11a.py
ROOT = Path(__file__).resolve().parents[1]
MAPPING, LAYERS = ROOT / "config" / "universe-layer-map-v1.json", ROOT / "config" / "bottleneck-layers-v3.json"
TEXT_LIMIT, FRESH_QUARTER_DAYS, SHARDS, ANCHOR_PASS_PCT = 400_000, 400, 8, 70.0
SCORE_RULES = ("R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R03_GM_EXPAND_2PP", "R04_RPO_GROWTH_20", "R05_DILUTION_BELOW_5")
RD_TAGS = [("us-gaap", "ResearchAndDevelopmentExpense"), ("us-gaap", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost")]
PROXY_LABEL = "SEC 指標代理，未經人工層級驗證"
CANDIDATE_STATES = frozenset(("LAYERED", "CANDIDATE_NOT_ASSIGNED", "CANDIDATE_AMBIGUOUS_NO_TEXT", "CANDIDATE_NO_FINANCIALS"))
CLASSIFIED_STATES = CANDIDATE_STATES | {"OUT_OF_SCOPE_SIC"}
T11_ttm, load_mapping, mapping_sha256 = cp.ttm_sum, (lambda path=MAPPING: json.loads(path.read_text(encoding="utf-8"))), (lambda path=MAPPING: cp.sha256_hex(path.read_bytes()))
candidate_layers = lambda sic, mapping: [layer for layer, row in mapping["layers"].items() if sic and str(sic) in row["sic"]]
def item1_text(raw: bytes) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw.decode("utf-8", errors="replace"))).lower()
    if starts := [m.start() for m in re.finditer(r"item\s*1\s*[\.\-:–—]?\s*business", text)]: begin = starts[1] if len(starts) > 1 else starts[0]; end = text.find("item 1a", begin + 20); return text[begin: end if end > 0 else begin + TEXT_LIMIT][:TEXT_LIMIT]
    return text[:TEXT_LIMIT]
keyword_hits = lambda text, keywords: [w for w in keywords if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text)]
def pit_facts_for(facts: dict[str, Any], asof: str, tags: Iterable[tuple[str, str]]) -> dict[str, Any]: out: dict[str, dict[str, dict[str, Any]]] = {}; [out.setdefault(tax, {}).__setitem__(tag, {"units": units}) for tax, tag in tags if (node := (facts.get("facts") or {}).get(tax, {}).get(tag)) and (units := {u: kept for u, rows in (node.get("units") or {}).items() if (kept := [r for r in rows if str(r.get("filed", "9999")) <= asof])})]; return {"cik": facts.get("cik"), "facts": out}
def facts_metrics_bundle(facts: dict[str, Any] | None, cik: int, today: date) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    if not facts or not facts.get("facts"): return None, {}
    import bottleneck_top20_v3 as top20; asof = today.isoformat(); pit = pit_facts_for(facts, asof, tuple(FACT_TAXONOMIES) + tuple(RD_TAGS)); rev_tag, revenue = top20._quarter_series(pit, cp.REVENUE_TAGS); annual = False
    if not revenue: rev_tag, revenue = fpi_annual_revenue(pit, cp.REVENUE_TAGS); annual = bool(revenue)
    if not revenue: return None, {}
    if (fund := top20.sec_fundamentals("", cik, pit, revenue_series=(rev_tag, revenue))) is None: return None, revenue
    prev = fund.get("revenue_yoy_prev"); rpo = fund["rpo_yoy"] if fund.get("rpo_end") and (cp._day_ord(fund["quarter_end"]) - cp._day_ord(fund["rpo_end"])) <= RPO_MAX_STALE_DAYS else None; feats = {"asof": asof, "quarter_end": fund["quarter_end"], "filed": fund["filed"], "revenue_yoy": fund["revenue_yoy"], "revenue_yoy_prev": prev, "revenue_acceleration": None if prev is None else fund["revenue_yoy"] - prev, "gross_margin_change": fund["gross_margin_change"], "rpo_yoy": rpo, "shares_yoy": fund["shares_yoy"], "offerings_12m": None, "late_notices_12m": None, "capture_score": round(top20.capture_score({**fund, "rpo_yoy": rpo})[0], 4)}; _, rd = top20._quarter_series(pit, RD_TAGS); rev_ttm, rd_ttm = (revenue[max(revenue)]["val"] if annual else T11_ttm(revenue)), T11_ttm(rd) if rd else None; fresh = ANNUAL_FRESH_DAYS if annual else FRESH_QUARTER_DAYS; return {**feats, "revenue_ttm": rev_ttm, "rd_ratio": None if not rev_ttm or rd_ttm is None else round(rd_ttm / rev_ttm, 4), "gross_margin": fund.get("gross_margin"), "stale": (today.toordinal() - cp._day_ord(feats["quarter_end"])) > fresh, **({"basis_period": "FPI_ANNUAL", "fresh_days": fresh} if annual else {})}, revenue
ANNUAL_FRESH_DAYS = 550
def fpi_annual_revenue(pit: dict[str, Any], tags: Iterable[tuple[str, str]]) -> tuple[str | None, dict[str, dict[str, Any]]]:
    """Foreign private issuers file no quarterly XBRL: their 20-F/40-F annual revenue series (>= 2 years; newest end, then USD) is the basis."""
    best = (None, {})
    for tax, tag in tags:
        for unit, rows in (((pit.get("facts") or {}).get(tax) or {}).get(tag, {}).get("units") or {}).items():
            ann = {r["end"]: {**r, "unit": unit} for r in cp.scan_unit_quarter_buckets(rows, unit)[3] if str(r.get("form") or "").split("/")[0] in ("20-F", "40-F")}
            if len(ann) >= 2 and (not best[1] or (max(ann), unit == "USD") > (max(best[1]), best[1][max(best[1])]["unit"] == "USD")): best = (f"{tax}:{tag}", ann)
    return best
facts_metrics = lambda facts, cik, today: facts_metrics_bundle(facts, cik, today)[0]
gate_ok = lambda gate, metrics: False if metrics is None or (metrics.get("revenue_ttm") or 0) < gate.get("revenue_ttm_min", 0) else True if not (tests := gate.get("any")) else any("rd_ratio_min" in t and metrics.get("rd_ratio") is not None and metrics["rd_ratio"] >= t["rd_ratio_min"] or ("gross_margin_min" in t and metrics.get("gross_margin") is not None and metrics["gross_margin"] >= t["gross_margin_min"]) or ("revenue_ttm_min" in t and (metrics.get("revenue_ttm") or 0) >= t["revenue_ttm_min"]) for t in tests)
needs_text = lambda sic, metrics, mapping: any(gate_ok(mapping["gates"][mapping["layers"][l]["gate"]], metrics) for l in candidate_layers(sic, mapping))
def classify(sic: str | None, text: str | None, metrics: dict[str, Any] | None, mapping: dict[str, Any]) -> dict[str, Any]:
    if not (cands := candidate_layers(sic, mapping)): return {"layer": None, "state": "OUT_OF_SCOPE_SIC", "basis": "SIC", "hits": 0}
    if not (passing := [l for l in cands if gate_ok(mapping["gates"][mapping["layers"][l]["gate"]], metrics)]): return {"layer": None, "state": "CANDIDATE_NO_FINANCIALS" if metrics is None else "CANDIDATE_NOT_ASSIGNED", "basis": "SIC+GATE", "hits": 0}
    if text is None: return {"layer": passing[0], "state": "LAYERED", "basis": "SIC_ONLY+GATE", "hits": 0} if len(passing) == 1 else {"layer": None, "state": "CANDIDATE_AMBIGUOUS_NO_TEXT", "basis": "SIC+GATE", "hits": 0}
    hits, _, layer = max((len(keyword_hits(text, mapping["layers"][l]["keywords"])), -list(mapping["layers"]).index(l), l) for l in passing); ok = hits >= mapping.get("min_hits_default", 2); return {"layer": layer if ok else None, "state": "LAYERED" if ok else "CANDIDATE_NOT_ASSIGNED", "basis": "SIC+ITEM1+GATE", "hits": hits}
def score(metrics: dict[str, Any] | None) -> tuple[float, str, dict[str, str]]:
    if metrics is None: return 0.0, "NO_REVENUE_BASIS", {}
    rules = {rid: st for rid, st in evaluate(metrics)["rules"].items() if rid in SCORE_RULES}; known = [s for s in rules.values() if s in ("PASS", "FAIL")]; share = sum(1 for s in known if s == "PASS") / len(known) if known else 0.0; return round(100 * (0.6 * min(max(metrics["capture_score"], 0.0), 30.0) / 30 + 0.4 * share), 2), "FULL" if len(known) == len(SCORE_RULES) else "PARTIAL", rules
def score_v5(metrics: dict[str, Any] | None, *, sic: Any = None, text: str = "", symbol: str = "", lead_confidence: float | None = None, freshness: float = 1.0, tier1_eligible: bool = True) -> tuple[float, str, dict[str, Any]]:
    import serenity_archetypes as sa; res = sa.precision_score_v5(symbol, sic, text, metrics, lead_confidence=lead_confidence, freshness=freshness, tier1_eligible=tier1_eligible); return (res["score"], "V5_CONTINUOUS" if metrics else "NO_REVENUE_BASIS", res)
build_record = lambda cik, ticker, name, sic, metrics, text, mapping, day: (lambda cls, sc: {"c": cik, "t": ticker, "n": name[:40], "s": sic, "l": cls["layer"], "st": cls["state"], "b": cls["basis"], "h": cls["hits"], "sc": sc[0], "sb": sc[1], "q": None if metrics is None else metrics["quarter_end"], "y": None if metrics is None or metrics["revenue_yoy"] is None else round(metrics["revenue_yoy"], 4), "stale": bool(metrics and metrics["stale"]), "u": day})(classify(sic, text, metrics, mapping), score(metrics))
ranked = lambda records, layered_only=False: sorted((r for r in records.values() if r["sb"] != "NO_REVENUE_BASIS" and not r["stale"] and (r["l"] is not None or not layered_only)), key=lambda r: (-r["sc"], r["c"]))
def summary(records: dict[str, dict[str, Any]], universe_count: int | Iterable[Any]) -> dict[str, Any]:
    """universe_count may be the universe CIK collection: classified_pct then counts only classified records still in it (a bare count is capped at 100%)."""; uni = None if isinstance(universe_count, int) else {f"{int(c):010d}" for c in universe_count}; universe_count = universe_count if uni is None else len(uni); states, layers = {}, {}; [states.__setitem__(rec["st"], states.get(rec["st"], 0) + 1) or (layers.__setitem__(rec["l"], layers.get(rec["l"], 0) + 1) if rec["l"] else None) for rec in records.values()]; classified, candidates = sum(n for s, n in states.items() if s in CLASSIFIED_STATES), sum(n for s, n in states.items() if s in CANDIDATE_STATES); return {"universe": universe_count, "records": len(records), "classified": classified, "classified_pct": round(100 * (min(classified, universe_count) if uni is None else sum(1 for k, r in records.items() if k in uni and r["st"] in CLASSIFIED_STATES)) / universe_count, 2) if universe_count else 0.0, "layered": states.get("LAYERED", 0), "layered_pct": round(100 * states.get("LAYERED", 0) / candidates, 2) if candidates else 0.0, "states": dict(sorted(states.items())), "layers": dict(sorted(layers.items())), "ranked_all": len(ranked(records)), "ranked_layered": len(ranked(records, layered_only=True))}
def anchor_audit(records: dict[str, dict[str, Any]], tickers: dict[str, int], layers_path: Path = LAYERS) -> dict[str, Any]:
    doc, rows, hits, missing = json.loads(layers_path.read_text(encoding="utf-8")), [], 0, []
    for layer in doc["layers"]:
        for cap in layer["capturers"]:
            if (cik := tickers.get(cap["symbol"].upper())) is None: continue
            rec = records.get(f"{cik:010d}"); got = rec["l"] if rec else None; rows.append(cap["symbol"]); (hits := hits + 1) if got == layer["id"] else missing.append({"symbol": cap["symbol"], "expected": layer["id"], "got": got, "state": rec["st"] if rec else "NOT_CLASSIFIED"})
    return {"anchors": len(rows), "same_layer": hits, "same_layer_pct": round(100 * hits / len(rows), 1) if rows else None, "misses": missing}
def gate(summary_: dict[str, Any], audit: dict[str, Any]) -> dict[str, Any]: pct = audit.get("same_layer_pct"); ok = pct is not None and pct >= ANCHOR_PASS_PCT; return {"pass": ok, "anchor_pct": pct, "anchors": audit.get("anchors"), "layered_pct": summary_.get("layered_pct"), "label": None if ok else PROXY_LABEL}
shard_of = lambda ticker: int(cp.sha256_hex(ticker.upper()), 16) % SHARDS
def lookup_shards(records: dict[str, dict[str, Any]]) -> dict[str, str]: rank, shards = {r["c"]: i for i, r in enumerate(ranked(records), 1)}, {i: [] for i in range(SHARDS)}; [shards[shard_of(rec["t"])].append([rec["t"], rec["c"], rec["n"], rec["l"], rec["sc"], rank.get(rec["c"]), rec["st"]]) for rec in records.values() if rec["t"]]; return {f"v213:universe:v1:s{i}": json.dumps({"schema": "v213-universe-lookup-v1", "shard": i, "rows": sorted(rows)}, ensure_ascii=False, separators=(",", ":")) for i, rows in shards.items()}
TOP_N, BUFFER, MIN_DELTA, INDUSTRY_POINTS = 20, 10, 3.0, 3.0
REASONS = {"INITIAL": ("首次排名", "initial ranking"), "ENTER_OUTSCORED": ("指標超越現有最低名次達門檻", "outscored the weakest incumbent by the minimum delta"), "ENTER_VACANT": ("遞補空缺名次", "filled a vacant seat"), "UP_LEADS_ABOVE": ("指標領先上一名次達門檻", "now leads the name above by the minimum delta"), "DOWN_OVERTAKEN": ("被下一名次超越達門檻", "overtaken by the name below by the minimum delta"), "UP_SEAT_FREED": ("上方名次離開而上移", "moved up because a seat above was vacated"), "HELD_WITHIN_DELTA": ("指標變動未達門檻，名次維持", "score moved less than the minimum delta, rank kept")}
quarter_label = lambda day: f"{(d := date.fromisoformat(day)).year}Q{(d.month - 1) // 3 + 1}"
def sticky_rank(prev_order: list[str], scores: dict[str, float], *, top_n: int = TOP_N, buffer: int = BUFFER, min_delta: float = MIN_DELTA) -> dict[str, Any]:
    ordered = sorted(scores, key=lambda i: (-scores[i], i)); pos, reasons, exits = {i: n for n, i in enumerate(ordered, 1)}, {}, {}; seats = [i for i in prev_order if i in pos and pos[i] <= top_n + buffer]; exits = {i: ("UNAVAILABLE" if i not in pos else "FELL_OUT_OF_BUFFER") for i in prev_order if i not in seats}; seats = seats[:top_n]
    for ch in (i for i in ordered if i not in seats):
        if len(seats) < top_n: seats.append(ch); reasons[ch] = "ENTER_VACANT" if prev_order else "INITIAL"; continue
        weakest = min(seats, key=lambda i: (scores[i], i))
        if round(scores[ch] - scores[weakest], 6) < min_delta: break
        seats[seats.index(weakest)] = ch; reasons[ch] = "ENTER_OUTSCORED"; exits[weakest] = "OUTSCORED"
    order, changed = sorted(seats, key=lambda i: prev_order.index(i) if i in prev_order else len(prev_order) + pos[i]), True
    while changed:
        changed = False
        for n in range(len(order) - 1):
            a, b = order[n], order[n + 1]
            if round(scores[b] - scores[a], 6) >= min_delta: order[n], order[n + 1] = b, a; changed = True
    for n, i in enumerate(order, 1):
        if i in reasons: continue
        before = prev_order.index(i) + 1 if i in prev_order else None; reasons[i] = "INITIAL" if before is None else (("UP_LEADS_ABOVE" if [j for j in order[n:] if j in prev_order and prev_order.index(j) + 1 < before] else "UP_SEAT_FREED") if n < before else ("DOWN_OVERTAKEN" if n > before else "HELD_WITHIN_DELTA"))
    return {"order": order, "reasons": reasons, "exits": exits}
industry_adjustment = lambda sic, macro: None if not macro or not sic or not (s := [r["strength"] for r in macro.get("industries", []) if sic in [str(x) for x in r.get("sic", [])] and isinstance(r.get("strength"), (int, float))]) else round((max(s) - 50) / 50 * INDUSTRY_POINTS, 3)
def advance(prev: dict[str, Any] | None, candidates: list[dict[str, Any]], quarter: str, *, top_n: int = TOP_N, min_delta: float = MIN_DELTA, force: bool = False) -> dict[str, Any]:
    if prev and prev.get("quarter") == quarter and not force: return {**prev, "reranked": False}
    by_id, prev_rows = {c["id"]: c for c in candidates}, {r["id"]: r for r in (prev or {}).get("rows", [])}; res = sticky_rank([r["id"] for r in (prev or {}).get("rows", [])], {i: c["score"] for i, c in by_id.items()}, top_n=top_n, min_delta=min_delta); rows = [{"id": i, "label": c["label"], "rank": rank, "prev_rank": pr, "move": "NEW" if pr is None else (f"+{pr - rank}" if rank < pr else f"-{rank - pr}" if rank > pr else "="), "score": c["score"], "base": c.get("base"), "adj": c.get("adj"), "layer": c.get("layer"), "y": c.get("y"), "score_change": None if not before else round(c["score"] - before["score"], 2), "reason": code, "reason_zh": REASONS[code][0], "reason_en": REASONS[code][1]} for rank, i in enumerate(res["order"], 1) for c, before, code in ((by_id[i], prev_rows.get(i), res["reasons"][i]),) for pr in (before["rank"] if before else None,)]; exits = [{"id": i, "label": (prev_rows.get(i) or {}).get("label"), "why": why, "prev_rank": (prev_rows.get(i) or {}).get("rank")} for i, why in sorted(res["exits"].items())]; return {"version": 1, "quarter": quarter, "reranked": True, "top_n": top_n, "min_delta": min_delta, "rows": rows, "exits": exits}
def advance_from_records(records: dict[str, dict[str, Any]], prev: dict[str, Any] | None, macro: dict[str, Any] | None, now: datetime) -> dict[str, Any]: layered = ranked(records, layered_only=True); quarters = sorted(r["q"] for r in layered if r["q"]); quarter = quarter_label(quarters[len(quarters) // 2]) if quarters else quarter_label(now.date().isoformat()); cands = [{"id": f"{r['c']:010d}", "label": r["t"] or r["n"], "score": round(r["sc"] + (adj or 0.0), 2), "base": r["sc"], "adj": adj, "layer": r["l"], "y": r["y"]} for r in layered for adj in [industry_adjustment(r["s"], macro)]]; inds = [{"id": str(r["industry_id"]), "label": r.get("name_en") or str(r["industry_id"]), "score": float(r["strength"]), "layer": None, "y": None} for r in (macro or {}).get("industries", []) if isinstance(r.get("strength"), (int, float))]; ps = prev or {}; return {"companies": advance(ps.get("companies"), cands, quarter), "industries": advance(ps.get("industries"), inds, quarter, top_n=10) if inds else ps.get("industries")}
POLICY, PERIODIC_FORMS, TERMINAL_FORMS = ROOT / "config" / "thesis-phase-policy-v1.json", frozenset(("10-K", "10-K405", "10-KT", "10-Q", "10-QT", "20-F", "40-F", "10-K/A", "10-Q/A")), {"25": "FORM_25", "25-NSE": "FORM_25", "15-12B": "FORM_15_12", "15-12G": "FORM_15_12", "15-15D": "FORM_15_12"}
INDEX_FORMS, OFFERING_FORMS = PERIODIC_FORMS | frozenset(TERMINAL_FORMS) | {"424B5", "S-3", "S-3ASR", "S-3/A", "NT 10-K", "NT 10-Q"}, ("424B5", "S-3", "S-3ASR", "S-3/A")
KILLER_ITEMS, MAX_SILENCE_DAYS, KILLER_WINDOW_DAYS = {"3.01": "LISTING_DEFICIENCY", "4.02": "NON_RELIANCE_ON_FINANCIALS", "1.03": "BANKRUPTCY", "2.04": "DEBT_ACCELERATION"}, 550, 365
_MASTER, _AMOUNT, _ATM, _day = re.compile(r"^(\d+)\|(.+)\|([^|]+)\|(\d{4}-\d{2}-\d{2})\|"), re.compile(r"(?:aggregate\s+offering\s+price|gross\s+proceeds|offering\s+price)\s+(?:of\s+)?(?:up\s+to\s+)?(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I), re.compile(r"at[\s-]the[\s-]market|equity\s+distribution\s+agreement|(?:controlled\s+equity\s+offering|sales\s+agreement)\s+(?:with|sm)|\"?atm\"?\s+(?:offering|program)", re.I), date.fromisoformat
TOXIC_TERMS = {"VARIABLE_CONVERSION": re.compile(r"(?:conversion|exercise)\s+price\s+(?:that\s+)?(?:will\s+)?(?:float|vary|reset|be\s+adjusted\s+based)|variable\s+(?:conversion|exercise)\s+price|floating\s+conversion", re.I), "DISCOUNT_TO_MARKET": re.compile(r"\d{2}(?:\.\d+)?\s?%\s+of\s+the\s+(?:lowest|average)\s+(?:daily\s+)?(?:vwap|volume[\s-]weighted|closing)", re.I), "PREFUNDED_OR_PENNY_WARRANTS": re.compile(r"pre[\s-]funded\s+warrants?", re.I), "RESET_PROVISION": re.compile(r"(?:full[\s-]ratchet|anti[\s-]dilution\s+(?:price\s+)?reset|ratchet\s+provision)", re.I)}
def parse_master_index(raw: bytes, forms: Iterable[str] = INDEX_FORMS) -> list[tuple[int, str, str, str]]: text, wanted = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("latin-1"), set(forms); return [(int(m.group(1)), m.group(3), m.group(4), m.group(2).strip()) for line in text.splitlines() if (m := _MASTER.match(line)) and m.group(3) in wanted]
def build_archive(rows: Iterable[tuple[int, str, str, str]]) -> dict[str, dict[str, Any]]:
    archive: dict[str, dict[str, Any]] = {}
    for cik, form, filed, company in rows:
        e = archive.setdefault(str(cik), {"name": company, "periodic": [], "terminal": [], "offerings": [], "late": []}); e["name"] = company
        if form in PERIODIC_FORMS: e["periodic"].append(filed)
        elif form in TERMINAL_FORMS: e["terminal"].append({"form": form, "filed": filed, "kind": TERMINAL_FORMS[form]})
        elif form in OFFERING_FORMS: e["offerings"].append(filed)
        elif form.startswith("NT "): e["late"].append(filed)
    [e.__setitem__(k, sorted(set(e[k]))) for e in archive.values() for k in ("periodic", "offerings", "late")]; [e.__setitem__("terminal", sorted(e["terminal"], key=lambda ev: ev["filed"])) for e in archive.values()]; return archive
member_as_of = lambda entry, asof: not any(ev["filed"] <= asof for ev in entry["terminal"]) and any((_day(asof) - timedelta(days=MAX_SILENCE_DAYS)).isoformat() <= f <= asof for f in entry["periodic"])
universe_as_of = lambda archive, asof: sorted((cik for cik, e in archive.items() if member_as_of(e, asof)), key=int)
terminal_within = lambda entry, asof, days: next((ev for ev in entry["terminal"] if asof < ev["filed"] <= (_day(asof) + timedelta(days=days)).isoformat()), None)
survivorship_report = lambda archive, asof, listed_today: (lambda members: {"asof": asof, "members": len(members), "still_listed_today": len(members & listed_today), "gone_since": len(members - listed_today), "survivor_share": round(len(members & listed_today) / len(members), 4) if members else None})(set(universe_as_of(archive, asof)))
load_thresholds = lambda path=POLICY: json.loads(path.read_text(encoding="utf-8"))["thresholds"]
def parse_offering_text(text: str, form: str) -> dict[str, Any]: plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)); atm = _ATM.search(plain); amounts = [float(m.group(1).replace(",", "")) * {"million": 1e6, "billion": 1e9}.get((m.group(2) or "").lower(), 1.0) for m in _AMOUNT.finditer(plain[max(0, atm.start() - 600): atm.end() + 1200])] if atm else []; return {"form": form, "atm": bool(atm), "capacity_usd": max(amounts) if amounts else None, "toxic_terms": sorted(n for n, pat in TOXIC_TERMS.items() if pat.search(plain))}
def dilution_flags(offerings: list[dict[str, Any]], market_cap_usd: float | None, shares_yoy: float | None, thresholds: dict[str, float] | None = None) -> dict[str, Any]:
    limits, cap = thresholds or load_thresholds(), max((x["capacity_usd"] for x in offerings if x.get("atm") and x.get("capacity_usd")), default=None); ratio, flags = cap / market_cap_usd * 100 if cap and market_cap_usd else None, []
    if ratio is not None and ratio >= limits["atm_block_pct_of_market_cap"]: flags.append("ATM_BLOCK")
    elif ratio is not None and ratio >= limits["atm_overhang_pct_of_market_cap"]: flags.append("ATM_OVERHANG")
    elif any(x.get("atm") for x in offerings) and ratio is None: flags.append("ATM_CAPACITY_UNKNOWN")
    if shares_yoy is not None and shares_yoy * 100 >= limits["dilution_broken_pct"]: flags.append("SHARES_BROKEN")
    if any(x.get("toxic_terms") for x in offerings): flags.append("TOXIC_FINANCING")
    return {"flags": flags, "atm_capacity_usd": cap, "atm_pct_of_market_cap": None if ratio is None else round(ratio, 2)}
def killer_flags(submission_rows: list[dict[str, str]], asof: str, window_days: int = KILLER_WINDOW_DAYS) -> list[str]:
    floor, flags = (_day(asof) - timedelta(days=window_days)).isoformat(), set()
    for row in (r for r in submission_rows if floor <= r["filed"] <= asof):
        if row["form"] in TERMINAL_FORMS: flags.add("DELISTING_OR_DEREGISTRATION")
        elif row["form"].startswith("NT "): flags.add("LATE_FILING_NOTICE")
        elif row["form"] in ("8-K", "8-K/A"): flags.update(KILLER_ITEMS[k] for i in str(row.get("items", "")).split(",") if (k := i.strip()) in KILLER_ITEMS)
    return sorted(flags)
submission_rows = lambda recent: [{"form": f, "filed": d, "items": it} for f, d, it in zip(recent["form"], recent["filingDate"], recent.get("items") or [""] * len(recent["form"]))]
offering_count = lambda entry_or_rows, asof, days=365: (lambda floor: sum(1 for d in (entry_or_rows["offerings"] if isinstance(entry_or_rows, dict) else [r["filed"] for r in entry_or_rows if r["form"] in OFFERING_FORMS]) if floor <= d <= asof))((_day(asof) - timedelta(days=days)).isoformat())
import public_options_provider_gate as core
# --- merged from workbench_options_4way.py
bs = rules = core
CFG_PATH, ADR_PATH, TAIFEX_MAP_PATH, TRACK, STRATEGIES = ROOT / "config/workbench-options-v1.json", ROOT / "config/option-adr-map-v1.json", ROOT / "config/taifex-stock-option-underlyings-v1.json", {"track": "WORKBENCH_LOCAL_ONLY", "public_kv": False}, ("SELL_CALL", "SELL_PUT", "BUY_CALL", "BUY_PUT")
SUFFIX_MARKET = {"": "US", "TW": "TW", "TWO": "TW", "T": "JP", "KS": "KR", "KQ": "KR", "ST": "SE", "DE": "DE", "PA": "EU", "AS": "EU", "BR": "EU", "MI": "EU", "MC": "EU", "L": "UK", "TO": "CA", "V": "CA", "HK": "HK", "AX": "AU", "NS": "IN", "BO": "IN", "SI": "SG", "HE": "FI", "CO": "DK", "IC": "IS", "SW": "CH"}
_TAIFEX_CACHE: dict[tuple[str, int, int], dict[str, list[dict[str, Any]]]] = {}
_f, _r, load_cfg = cp.finite_float, (lambda x, n=6: None if x is None else round(x, n)), (lambda path=None: cp.read_json(Path(path or CFG_PATH)))
W4_day, _em_pct = (lambda v: v if isinstance(v, date) else core.iso_date(v)), (lambda iv, dte: iv * math.sqrt(rules.effective_days(dte) / 365) * 100 if core.is_positive(iv) else None)
_leg = lambda r, spot: {"strike": r["strike"], "bid": r["bid"], "ask": r["ask"], "mid": round((r["bid"] + r["ask"]) / 2, 4), "delta": r.get("delta"), "iv": r.get("iv"), "oi": r.get("oi"), "volume": r.get("volume"), "moneyness": round(r["strike"] / spot, 4)}
market_of = lambda symbol: SUFFIX_MARKET.get(s.rsplit(".", 1)[1] if "." in (s := str(symbol).strip().upper()) else "", "GLOBAL")
def load_adr_map(path: Path | None = None) -> dict[str, dict[str, Any]]: doc = cp.safe_read_json(Path(path or ADR_PATH), {}) or {}; out = {str(k).upper(): {"adr": str(v["adr"]).upper(), "ratio": v.get("ratio"), "ratio_verified": True} for k, v in (doc.get("listings") or {}).items() if isinstance(v, dict) and v.get("adr")}; [out.setdefault(str(k).upper(), {"adr": str(v["adr"]).upper(), "ratio": v.get("ratio"), "ratio_verified": False}) for k, v in (doc.get("workbench_liquid_adrs") or {}).items() if isinstance(v, dict) and v.get("adr")]; return out
def liquidity_reasons(row: dict[str, Any], *, max_spread: float, min_oi: float, min_vol: float = 0) -> list[str]:
    bid, ask, out = _f(row.get("bid")), _f(row.get("ask")), []
    if not (bid and bid > 0): out.append("BID_NOT_POSITIVE")
    if not core.is_two_sided(bid, ask): out.append("NO_TWO_SIDED_QUOTE")
    elif (ask - bid) / ((ask + bid) / 2) > max_spread + 1e-12: out.append("SPREAD_TOO_WIDE")
    return [*out, *(["OPEN_INTEREST_LOW"] if (_f(row.get("oi")) or 0) < min_oi else []), *(["VOLUME_LOW"] if (_f(row.get("volume")) or 0) < min_vol else [])]
def resolve_option_source(symbol: str, *, adr_chain: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None, adr_map: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    cfg, adr_map = cfg or load_cfg(), load_adr_map() if adr_map is None else adr_map; sym, mkt = str(symbol).strip().upper(), market_of(symbol); base, adr = {"symbol": sym, "market": mkt, "underlying": sym, **TRACK}, adr_map.get(sym)
    if mkt in cfg["sources"]: src = cfg["sources"][mkt]; return {**base, "route": src["route"], "status": src["quote_basis"], "providers": list(src["providers"]), "flags": list(src["flags"]), "executable": bool(src["executable"]), **({"adr_alternate": adr["adr"]} if adr else {})}
    if adr and any((_f(r.get("bid")) or 0) > cfg["adr_liquidity"]["min_bid_exclusive"] and (_f(r.get("oi")) or 0) >= cfg["adr_liquidity"]["min_open_interest"] for r in ((adr_chain or {}).get("rows") or [])): us = cfg["sources"]["US"]; return {**base, "route": "US_ADR_CHAIN", "underlying": adr["adr"], "adr_ratio": adr["ratio"], "adr_ratio_verified": adr["ratio_verified"], "status": us["quote_basis"], "providers": list(us["providers"]), "flags": [*us["flags"], "ADR_PROXY"], "executable": True}
    reason = ("ADR_CHAIN_ILLIQUID" if (adr_chain or {}).get("rows") else "ADR_CHAIN_NOT_READ") if adr else "NO_LIQUID_US_ADR"; return {**base, "route": "NORDIC_LOCAL_WORKBENCH", "status": "DELAYED_PUBLIC_WORKBENCH_ONLY", "providers": ["nasdaq_nordic_option_chain_local"], "flags": ["WORKBENCH_ONLY", "NEVER_PUBLIC_KV", "INDICATIVE"], "executable": True, **({"adr_alternate": adr["adr"]} if adr else {})} if mkt in ("FI", "DK", "IS") else {**base, "route": "THEORETICAL", "status": "NO_LICENSED_PUBLIC_CHAIN", "providers": [], "executable": False, "flags": ["THEORETICAL_REFERENCE_ONLY", reason], "adr": adr["adr"] if adr else None}
def _taifex_index(root: Path) -> dict[str, list[dict[str, Any]]]:
    r = Path(root)
    if not (src := next((p for p in (r / "data/cache/taifex-options-eod-latest.json", r.parent / "local-observations/taifex/taifex-options-eod-latest.json") if p.is_file()), None)): return {}
    st = src.stat(); key = (str(src), st.st_mtime_ns, st.st_size)
    if key not in _TAIFEX_CACHE: by_code: dict[str, list[dict[str, Any]]] = {}; [by_code.setdefault(cc, []).append(it) for it in ((cp.safe_read_json(src, {}) or {}).get("items") or ()) if isinstance(it, dict) and (cc := str(it.get("contract_code") or "").upper())]; _TAIFEX_CACHE.clear(); _TAIFEX_CACHE[key] = by_code
    return _TAIFEX_CACHE[key]
def load_taifex_local_chain(symbol: str, *, root: Path = ROOT, as_of: date | None = None, spot: float | None = None) -> dict[str, Any] | None:
    if not (sym := str(symbol or "").strip().upper()).endswith((".TW", ".TWO")) or not (ccode := ((cp.safe_read_json(TAIFEX_MAP_PATH, {}) or {}).get("single_stock_options") or {}).get(sym.rsplit(".", 1)[0])) or not (raw_rows := _taifex_index(root).get(str(ccode).upper())): return None
    rows, nonstd = [], False
    for it in raw_rows:
        if not ((sp := cp.pos_float(it.get("settlement_price"))) and (k := cp.pos_float(it.get("strike")))): continue
        cmw = str(it.get("contract_month_week") or "").strip().upper(); exp = rules._nth_weekday(int(cmw[:4]), int(cmw[4:6]), 2, 3) if re.fullmatch(r"\d{6}", cmw) else (cp.try_call(lambda m=m: rules._nth_weekday(int(m.group(1)), int(m.group(2)), 2, int(m.group(3))), None, ValueError) if (m := re.fullmatch(r"(\d{4})(\d{2})W([1-5])", cmw)) else None)
        if exp is None or (as_of and exp < as_of): continue
        if (mult := cp.pos_float(it.get("contract_multiplier"))) is not None and abs(mult - 2000.0) > 1e-6: nonstd = True
        if opt_t := ("C" if "call" in str(it.get("option_type") or "").lower() else "P" if "put" in str(it.get("option_type") or "").lower() else None): rows.append({"type": opt_t, "strike": k, "expiry": exp.isoformat(), "bid": None, "ask": None, "settlement_price": sp, "delta": cp.finite_float(it.get("delta")), "oi": cp.finite_float(it.get("open_interest_contracts")) or 0.0, "volume": cp.finite_float(it.get("volume_contracts")) or 0.0})
    return None if not rows else {"spot": spot, "settlement_only": True, "venue": "TAIFEX", "contract_code": ccode, "contract_multiplier": 2000, "flags": ["EOD_SETTLEMENT_NON_EXECUTABLE", "DERIVED_TAIFEX_3RD_WED", *(["NONSTANDARD_CONTRACT_MULTIPLIER"] if nonstd else ())], "rows": rows}
_ann = lambda xs: (lambda m: math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (len(xs) - 1)) * math.sqrt(252))(math.fsum(xs) / len(xs))
hv = lambda closes, window: _ann([math.log(b / a) for a, b in zip(c[-window - 1:], c[-window:])]) if len(c := [x for x in (_f(v) for v in closes) if x and x > 0]) >= window + 1 and window >= 2 else None
parkinson = lambda highs, lows, window: math.sqrt(math.fsum(math.log(h / lo) ** 2 for h, lo in pairs) / (4 * math.log(2) * window)) * math.sqrt(252) if len(pairs := [(h, lo) for h, lo in ((_f(a), _f(b)) for a, b in zip(highs, lows)) if h and lo and 0 < lo <= h][-window:]) == window else None
def vol_pack(bars: list[dict[str, Any]], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    t = (cfg or load_cfg())["theoretical"]; w, tail = int(t["parkinson_window"]), (bars[-int(t["parkinson_window"]):] if len(bars) >= int(t["parkinson_window"]) else []); out: dict[str, Any] = {f"hv{k}": _r(hv([b.get("close") for b in bars], k)) for k in t["hv_windows"]}; bad_ohlc, pairs, quads = not tail or any(b.get("ohlc_real") is False for b in tail), [], []
    for b in tail:
        h, lo, c, o = (_f(b.get(k)) for k in ("high", "low", "close", "open"))
        if h and lo and 0 < lo <= h and (c is None or lo <= c <= h) and (o is None or lo <= o <= h): pairs.append((h, lo)); (quads.append((o, h, lo, c)) if o and c and lo <= min(o, c) and max(o, c) <= h else None)
    degraded = bad_ohlc or len(pairs) < w or (sum(1 for h, lo in pairs if h > lo) / w < 0.80); park = None if degraded else math.sqrt(math.fsum(math.log(h / lo) ** 2 for h, lo in pairs) / (4 * math.log(2) * w)) * math.sqrt(252); gk = None if (degraded or len(quads) < w) else math.sqrt(max(0.0, math.fsum(0.5 * math.log(h / lo) ** 2 - (2 * math.log(2) - 1) * math.log(c / o) ** 2 for o, h, lo, c in quads) / w) * 252); rs = None if (degraded or len(quads) < w) else math.sqrt(max(0.0, math.fsum(math.log(h / c) * math.log(h / o) + math.log(lo / c) * math.log(lo / o) for o, h, lo, c in quads) / w) * 252); return {**out, "parkinson": _r(park), "garman_klass20": _r(gk), "rogers_satchell20": _r(rs), "ohlc_degraded": degraded}
def _strike_for_call_delta(spot: float, years: float, vol: float, target: float, rate: float) -> float | None:
    lo, hi = spot * 0.2, spot * 5.0; d_lo, d_hi = bs.bs_call_delta(spot, lo, years, vol, rate, None), bs.bs_call_delta(spot, hi, years, vol, rate, None)
    if d_lo is None or d_hi is None or not d_lo >= target >= d_hi: return None
    for _ in range(80):
        if (d := bs.bs_call_delta(spot, mid := (lo + hi) / 2, years, vol, rate, None)) is None: return None
        lo, hi = (mid, hi) if d > target else (lo, mid)
    return k if (k := round((lo + hi) / 2, 2)) > 0 else None
def theoretical_bands(spot: float | None, vol: float | None, dte: int, *, cfg: dict[str, Any]) -> dict[str, Any] | None:
    if not (core.is_positive(spot) and core.is_positive(vol)): return None
    t, years = cfg["theoretical"], rules.effective_days(dte) / 365; rate = t["rate"]; return {"basis": "THEORETICAL_REFERENCE_ONLY", "vol": round(vol, 4), "dte": dte, "expected_move_1sigma_pct": round(vol * math.sqrt(years) * 100, 3), "bands": {name: [{"abs_delta": d, "strike": k, "premium": round(p, 4), "breakeven": round(k - p if put else k + p, 4)} for d in deltas if (k := _strike_for_call_delta(spot, years, vol, 1 - d if put else d, rate)) and (p := (bs.bs_put_price if put else bs.bs_call_price)(spot, k, years, vol, rate)) is not None] for name, put, deltas in (("SELL_CALL", False, t["call_deltas"]), ("SELL_PUT", True, t["put_deltas"]))}}
def cycle_expiries(expiries: Iterable[Any], as_of: date, verified: Iterable[date] = (), venue: str = "US") -> dict[str, date]: ds = sorted({d for d in map(W4_day, expiries) if d}); w = rules.select_weekly_expiry(ds, as_of); m = next((d for d in ds if 0 <= (d - as_of).days <= rules.MONTHLY_DTE_BUCKET[1] and d == rules._nth_weekday(d.year, d.month, 2, 3)), None) if venue == "TAIFEX" else rules.select_monthly_expiry(ds, as_of, verified_monthly_expiries=tuple(verified)); return {k: v for k, v in (("WEEKLY", w.expiry if w else None), ("MONTHLY", m)) if v}
def _theta_pct(r: dict[str, Any], spot: float, dte: int, call: bool, rate: float) -> float | None:
    if (th := _f(r.get("theta"))) is not None: return round(abs(th) / r["ask"] * 100, 3)
    iv, price = _f(r.get("iv")), (bs.bs_call_price if call else bs.bs_put_price); return None if (not iv or dte <= 1 or (p0 := price(spot, r["strike"], dte / 365, iv, rate)) is None or (p1 := price(spot, r["strike"], (dte - 1) / 365, iv, rate)) is None or not p0) else round((p0 - p1) / p0 * 100, 3)
def _sell(rows: list[dict[str, Any]], kind: str, spot: float, ctx: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    s, put = cfg["sell"], kind == "SELL_PUT"; lo, hi = s["delta_band"]; cands = [r for r in rows if r.get("type") == ("P" if put else "C") and (r["strike"] < spot if put else r["strike"] > spot) and (d := _f(r.get("delta"))) is not None and (d < 0 if put else d > 0) and lo - 1e-9 <= abs(d) <= hi + 1e-9 and not liquidity_reasons(r, max_spread=s["max_spread_mid"], min_oi=s["min_open_interest"])]
    if not cands: return {"status": "NO_CANDIDATE", "reasons": ["NO_TWO_SIDED_CONSERVATIVE_DELTA_CONTRACT"], "flags": []}
    flags: list[str] = []; high = not put and ctx.get("phase") in cfg["cap_risk_phases"]; pick, pref = (max(cands, key=lambda r: r["strike"]), "HIGH_STRIKE") if high else (min(cands, key=lambda r: (abs(abs(r["delta"]) - rules.MIDDLE_DELTA), r["strike"] if put else -r["strike"])), "BALANCED"); (flags.append("CAP_RISK_EARLY_INFLECTION") if high else None); out = {"status": "CANDIDATE", **_leg(pick, spot), "entry_fill": pick["bid"], "preference": pref, "premium_yield_pct": round(pick["bid"] / spot * 100, 3), "flags": flags}
    if put: eff, floor = pick["strike"] - pick["bid"], _f(ctx.get("bear_floor")); out["effective_net_assignment_price"] = round(eff, 4); flags.append("BEAR_FLOOR_ADR_UNCONVERTED" if ctx.get("bear_floor_adr_unconverted") else "BEAR_FLOOR_UNKNOWN" if floor is None else "MARGIN_OF_SAFETY_OK" if eff <= floor else "MARGIN_OF_SAFETY_THIN")
    else: out["called_away_return_pct"] = round((pick["strike"] - spot + pick["bid"]) / spot * 100, 3)
    return out
def _buy(rows: list[dict[str, Any]], kind: str, spot: float, ctx: dict[str, Any], cfg: dict[str, Any], dte: int, expiry: date, as_of: date, source: dict[str, Any]) -> dict[str, Any]:
    call, g, reasons = kind == "BUY_CALL", cfg[kind.lower()], []; near = [(abs(r["strike"] - spot), r["strike"], x) for r in rows if r.get("type") == ("C" if call else "P") and (x := _f(r.get("iv"))) and x > 0]; atm, rank, hv30 = _f(ctx.get("atm_iv")) or (min(near)[2] if near else None), _f(ctx.get("iv_rank")), _f(ctx.get("hv30")); ratio = atm / hv30 if atm and hv30 and hv30 > 0 else None
    if rank is None and ratio is None: reasons.append("IV_CONTEXT_MISSING")
    elif (rank is not None and rank > g["iv_rank_max"]) or (ratio is not None and ratio > g["iv_hv30_max"]): reasons.append("IV_TOO_RICH")
    phase, marks = ctx.get("phase"), {str(x) for x in (*(ctx.get("vetoes") or ()), *(ctx.get("flags") or ()))}
    if call:
        if phase not in g["phases"]: reasons.append(f"PHASE_NOT_ELIGIBLE:{phase}")
        reasons += [f"VETO:{v}" for v in g["vetoes"] if v in marks or v == phase]; cat, gap = _f(ctx.get("catalyst_days")), _f(ctx.get("expectation_gap")); asym = cat is not None and 0 <= cat <= g["catalyst_max_days"]
        if not asym and not (gap is not None and gap > 0): reasons.append("NO_CATALYST_60D_OR_EXPECTATION_GAP")
        bands = [g["delta_core"], *([g["delta_catalyst"]] if asym else [])]
    else:
        if not (ctx.get("bearish") or phase in g["bear_phases"] or marks & set(g["bear_flags"]) or (ctx.get("mode") == "PROTECTIVE_HEDGE" and bool(ctx.get("long_top20")))): reasons.append("NO_BEARISH_TRIGGER_OR_PROTECTIVE_HEDGE")
        bands = [g["delta_abs"]]
    if not source.get("executable"): reasons.append(f"SOURCE_NOT_EXECUTABLE:{source.get('status')}")
    best, seen = None, set()
    for r in rows:
        if r.get("type") != ("C" if call else "P"): continue
        rr = liquidity_reasons(r, max_spread=g["max_spread_mid"], min_oi=g["min_open_interest"], min_vol=g["min_volume"]); d, ask, em = _f(r.get("delta")), _f(r.get("ask")), _em_pct(_f(r.get("iv")) or atm, dte); be = be_move = None
        if d is None or not (d > 0 if call else d < 0) or not any(lo - 1e-9 <= abs(d) <= hi + 1e-9 for lo, hi in bands): rr.append("DELTA_OUT_OF_BAND")
        if ask and ask > 0:
            be, be_move = (r["strike"] + ask if call else r["strike"] - ask), ((r["strike"] + ask) / spot - 1) * 100 if call else (1 - (r["strike"] - ask) / spot) * 100
            if be <= 0: rr.append("BREAKEVEN_NONPOSITIVE")
            if em is None or be_move > g["breakeven_em_mult"] * em: rr.append("BREAKEVEN_BEYOND_1_25X_EXPECTED_MOVE")
        if rr: seen.update(rr)
        elif best is None or be_move < best[2]: best = (r, be, be_move, em)
    if best is None: reasons += sorted(f"CONTRACT:{x}" for x in (seen or {"NO_CONTRACTS_IN_CYCLE"}))
    if reasons: return {"status": "REJECTED", "rejection_reasons": reasons}
    r, be, be_move, em = best; ed, n = W4_day(ctx.get("earnings_date")), max(1, int(ctx.get("contracts") or 1)); return {"status": "CANDIDATE", **_leg(r, spot), "entry_fill": r["ask"], "contracts": n, "max_loss_usd": round(r["ask"] * cfg["contract_multiplier"] * n, 2), "daily_theta_decay_pct": _theta_pct(r, spot, dte, call, cfg["theoretical"]["rate"]), "breakeven_price": round(be, 4), "breakeven_move_pct": round(be_move, 3), "expected_move_1sigma_pct": round(em, 3), "flags": ["EARNINGS_IV_CRUSH_RISK"] if ed and as_of <= ed <= expiry else []}
def _taifex_sell(rows: list[dict[str, Any]], kind: str, spot: float, dte: int, ctx: dict[str, Any], cfg: dict[str, Any], ch_flags: Iterable[str]) -> dict[str, Any]:
    put = kind == "SELL_PUT"; otm = [r for r in rows if r.get("type") == ("P" if put else "C") and _f(r.get("settlement_price")) and (r["strike"] < spot if put else r["strike"] > spot)]
    if not otm: return {"status": "NO_CANDIDATE", "reasons": ["NO_POSITIVE_SETTLEMENT_CONTRACT"], "flags": []}
    liq_otm, vp = [r for r in otm if (_f(r.get("oi")) or 0) > 0 or (_f(r.get("volume")) or 0) > 0], ctx.get("vol") or {}; vol = max((v for v in (_f(vp.get("hv30")), _f(vp.get("parkinson")), _f(ctx.get("hv30")), 0.30) if v and v > 0)); years, rate, scored = rules.effective_days(dte) / 365, cfg["theoretical"]["rate"], []
    for r in (liq_otm or otm):
        d, est = _f(r.get("delta")), False
        if d is None: cd = bs.bs_call_delta(spot, r["strike"], years, vol, rate, None); d, est = ((cd - 1.0 if put else cd) if cd is not None else None), (cd is not None)
        if d is not None: scored.append((abs(abs(d) - rules.MIDDLE_DELTA), round(d, 4), est, r))
    _, pdelta, est, pick = (0, None, False, min(liq_otm or otm, key=lambda r: abs(r["strike"] / spot - (0.92 if put else 1.08)))) if not scored else min([x for x in scored if 0.20 <= abs(x[1]) <= 0.30] or scored, key=lambda x: x[0]); flags = list(dict.fromkeys(["EOD_SETTLEMENT_NON_EXECUTABLE", "DERIVED_TAIFEX_3RD_WED", "UNHEDGED_EOD_SETTLEMENT", *ch_flags, *(["BS_DELTA_REF"] if est else ()), *(["ZERO_OI_VOL_THEORETICAL_MARK"] if not liq_otm else ())])); return {"status": "EOD_SETTLEMENT_REFERENCE_ONLY", "strike": pick["strike"], "bid": None, "ask": None, "settlement_price": pick["settlement_price"], "delta": pdelta, "oi": pick.get("oi"), "volume": pick.get("volume"), "moneyness": round(pick["strike"] / spot, 4), "flags": flags}
def recommend_4way_options(chain: dict[str, Any] | None, ctx: dict[str, Any] | None = None, *, as_of: date, source: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg, ctx, chain = cfg or load_cfg(), dict(ctx or {}), chain or {}; source = dict(source or {"route": "US_PUBLIC_CHAIN", "status": "DELAYED_PUBLIC", "executable": True, "flags": ["INDICATIVE"]}); vp = ctx.get("vol") or {}; ctx.setdefault("hv30", vp.get("hv30")); adr = source.get("route") == "US_ADR_CHAIN"; spot = cp.pos_float(chain.get("spot")) if adr else (cp.pos_float(chain.get("spot")) or cp.pos_float(ctx.get("spot"))); parity_hold = False
    if adr:
        local, usd, fx, ratio = _f(ctx.get("bear_floor")), _f(ctx.get("bear_floor_usd")), cp.pos_float(ctx.get("fx_rate")), cp.pos_float(ctx.get("adr_ratio") or (source.get("adr_ratio") if source.get("adr_ratio_verified") else None))
        if (local_spot := cp.pos_float(ctx.get("local_spot"))) and fx and ratio and spot and abs(local_spot * fx * ratio / spot - 1.0) > 0.08: parity_hold, source["flags"], usd = True, [*source.get("flags", ()), "RATIO_UNVERIFIED_HOLD"], None
        elif usd is None and local is not None and fx and ratio: usd = local * fx * ratio
        ctx["bear_floor"], ctx["bear_floor_adr_unconverted"] = usd, (parity_hold or (usd is None and local is not None))
    rows, out = [r for r in chain.get("rows") or [] if isinstance(r, dict) and core.is_positive(r.get("strike")) and W4_day(r.get("expiry"))], {"symbol": source.get("symbol"), "as_of": as_of.isoformat(), "source": source, **TRACK, "cycles": {}}
    if source.get("route") == "THEORETICAL" or not rows or not spot:
        vols = [v for v in (_f(vp.get("hv30")), _f(vp.get("parkinson")), _f(ctx.get("hv30"))) if v]; rej = {"status": "REJECTED", "rejection_reasons": [f"NO_EXECUTABLE_PUBLIC_QUOTE:{source.get('status') if source.get('route') == 'THEORETICAL' or rows else 'NO_CHAIN_ROWS'}"]}
        for label, key in (("WEEKLY", "weekly_dte"), ("MONTHLY", "monthly_dte")): tb = theoretical_bands(spot, max(vols) if vols else None, cfg["theoretical"][key], cfg=cfg); ref = lambda k: {"status": "THEORETICAL_REFERENCE_ONLY", "bands": tb["bands"][k], "vol": tb["vol"]} if tb else {"status": "NO_VOL_HISTORY"}; out["cycles"][label] = {"dte": cfg["theoretical"][key], "expected_move_1sigma_pct": tb and tb["expected_move_1sigma_pct"], "SELL_CALL": ref("SELL_CALL"), "SELL_PUT": ref("SELL_PUT"), "BUY_CALL": dict(rej), "BUY_PUT": dict(rej)}
        return out
    venue, exps = ("TAIFEX" if source.get("route") == "TAIFEX_EOD_LOCAL" else "US"), cycle_expiries([r["expiry"] for r in rows], as_of, chain.get("verified_monthly") or (), "TAIFEX" if source.get("route") == "TAIFEX_EOD_LOCAL" else "US")
    if chain.get("settlement_only") is True:
        srej = {"status": "REJECTED", "rejection_reasons": ["SOURCE_NOT_EXECUTABLE:EOD_SETTLEMENT_NON_EXECUTABLE"]}
        for label, exp in exps.items(): cyc, dte = [r for r in rows if W4_day(r["expiry"]) == exp], (exp - as_of).days; out["cycles"][label] = {"expiry": exp.isoformat(), "dte": dte, **{k: _taifex_sell(cyc, k, spot, dte, ctx, cfg, chain.get("flags") or ()) for k in STRATEGIES[:2]}, "BUY_CALL": dict(srej), "BUY_PUT": dict(srej)}
        return out
    for label, exp in exps.items(): cyc, dte = [r for r in rows if W4_day(r["expiry"]) == exp], (exp - as_of).days; res = {"expiry": exp.isoformat(), "dte": dte, **{k: _sell(cyc, k, spot, ctx, cfg) for k in STRATEGIES[:2]}, **{k: _buy(cyc, k, spot, ctx, cfg, dte, exp, as_of, source) for k in STRATEGIES[2:]}}; [(res[k].__setitem__("flags", [*res[k]["flags"], "RATIO_UNVERIFIED_HOLD"]) if parity_hold and "flags" in res[k] else None, (res[k].__setitem__("status", "EOD_REFERENCE"), res[k]["flags"].append(str(source.get("status")))) if not source.get("executable") and res[k]["status"] == "CANDIDATE" else None) for k in STRATEGIES[:2]]; out["cycles"][label] = res
    return out
