#!/usr/bin/env python3
"""v4.0 global point-in-time store (SQLite WAL, data/cache/global_pit.sqlite, gitignored) and the 3-stage borderless funnel.

Stage 0 filters daily prices by USD liquidity, stage 1 builds an event-driven refresh queue by jurisdiction cadence,
stage 2 extracts PIT features for every survivor in one query (no row cap, no file LRU). Every read is strictly
point in time: trade_date <= asof and filed_date <= asof, so a value filed after asof is never visible.
Fundamentals rows use the Yahoo timeseries keys (quarterlyTotalRevenue, ...) so pit_series() feeds
global_universe.evaluate_global_symbol unchanged.
"""
from __future__ import annotations

import os, sqlite3, statistics
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import quote

import core_primitives as cp

DEFAULT_REL = Path("data") / "cache" / "global_pit.sqlite"
SCHEMA = """
CREATE TABLE IF NOT EXISTS prices_daily(symbol TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL,
  adj_close REAL, volume REAL, ccy TEXT, PRIMARY KEY(symbol, trade_date)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_prices_day ON prices_daily(trade_date);
CREATE TABLE IF NOT EXISTS fundamentals_pit(symbol TEXT NOT NULL, metric TEXT NOT NULL, period_end TEXT NOT NULL, filed_date TEXT NOT NULL,
  observed_at_utc TEXT NOT NULL DEFAULT '', value REAL NOT NULL, ccy TEXT, tier INTEGER, source_id TEXT NOT NULL,
  PRIMARY KEY(symbol, metric, period_end, filed_date, observed_at_utc, source_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_fund_filed ON fundamentals_pit(filed_date);
CREATE TABLE IF NOT EXISTS filings_cursor(symbol TEXT NOT NULL, source_id TEXT NOT NULL, last_filed_date TEXT, last_checked_utc TEXT,
  etag TEXT, PRIMARY KEY(symbol, source_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS fx_daily(ccy TEXT NOT NULL, rate_date TEXT NOT NULL, usd_per_unit REAL NOT NULL, source_id TEXT NOT NULL,
  PRIMARY KEY(ccy, rate_date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS symbol_terminal(symbol TEXT NOT NULL PRIMARY KEY, terminal_status TEXT NOT NULL, terminal_date TEXT NOT NULL,
  observed_at_utc TEXT NOT NULL, source_id TEXT NOT NULL) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS tr_terminal_no_update BEFORE UPDATE ON symbol_terminal BEGIN SELECT RAISE(ABORT, 'TERMINAL_STATUS_IMMUTABLE'); END;
CREATE TRIGGER IF NOT EXISTS tr_terminal_no_delete BEFORE DELETE ON symbol_terminal BEGIN SELECT RAISE(ABORT, 'TERMINAL_STATUS_IMMUTABLE'); END;
"""
# jurisdiction -> (source_id, cadence days); TW official monthly revenue is due by the 10th of each month
JURISDICTIONS: dict[str, tuple[str, int]] = {"US": ("sec-edgar", 1), "TW": ("tw-mops", 30), "JP": ("jp-edinet", 1), "KR": ("kr-opendart", 1),
                                             "HK": ("hkex-news", 7), "OTHER": ("issuer-quarterly", 91)}
_SUFFIX_JUR = {".TW": "TW", ".TWO": "TW", ".T": "JP", ".KS": "KR", ".KQ": "KR", ".HK": "HK"}
QUARTER_FILING_DUE_DAYS = 100   # a quarterly report is overdue when the last filing is older than this


def jurisdiction_of(symbol: str) -> str:
    up = str(symbol or "").strip().upper()
    return "US" if "." not in up else _SUFFIX_JUR.get("." + up.rsplit(".", 1)[1], "OTHER")


def fx_usd(raw_ccy: Any, fx_rates: Mapping[str, Any] | None) -> float | None:
    """USD per unit of `raw_ccy`; GBp/GBX pence are GBP / 100; None without a positive finite rate."""
    s, rates = str(raw_ccy or "").strip(), fx_rates or {}
    if not s: return None
    if s in ("GBp", "GBX", "GBx"):
        gbp = cp.pos_float(rates.get("GBP"))
        return gbp * 0.01 if gbp is not None else None
    return 1.0 if s.upper() == "USD" else cp.pos_float(rates.get(s.upper()))


def connect(path: Path | str = ":memory:", *, readonly: bool = False) -> sqlite3.Connection:
    """Open (and create) the store; WAL on disk, schema ensured. Reparse-point (symlink/junction) paths are refused."""
    if str(path) == ":memory:":
        conn = sqlite3.connect(":memory:"); conn.execute("PRAGMA busy_timeout=5000")
    else:
        p = Path(path)
        for side in (p, p.with_name(p.name + "-wal"), p.with_name(p.name + "-shm")): cp.assert_no_reparse(side, err="GLOBAL_PIT_UNSAFE_PATH")
        if readonly:
            posix = p.resolve().as_posix()   # ?, # and % in the path are percent-escaped so they cannot become URI query/fragment
            conn = sqlite3.connect("file://" + ("" if posix.startswith("/") else "/") + quote(posix, safe="/:") + "?mode=ro", uri=True)
            conn.execute("PRAGMA busy_timeout=5000")
        else:
            p.parent.mkdir(parents=True, exist_ok=True); conn = sqlite3.connect(str(p))
            conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL"); conn.execute("PRAGMA busy_timeout=5000")
    if not readonly:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(fundamentals_pit)")}
        if cols and "observed_at_utc" not in cols:
            with conn:
                conn.execute("ALTER TABLE fundamentals_pit RENAME TO _fundamentals_pit_old")
                conn.executescript(SCHEMA)
                conn.execute("INSERT INTO fundamentals_pit SELECT symbol, metric, period_end, filed_date, '', value, ccy, tier, source_id FROM _fundamentals_pit_old")
                conn.execute("DROP TABLE _fundamentals_pit_old")
        else:
            conn.executescript(SCHEMA)
    return conn


def close_safely(conn: sqlite3.Connection | None) -> None:
    """Run a non-blocking WAL checkpoint before closing a SQLite store connection."""
    if conn is None: return
    try:
        if not conn.in_transaction: conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def _norm_ccy(raw_ccy: Any) -> tuple[str, float] | None:
    s = str(raw_ccy or "").strip()
    if not s: return None
    return ("GBP", 0.01) if s in ("GBp", "GBX", "GBx") else (s.upper(), 1.0)


def upsert_fx_daily(conn: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> int:
    keep = []
    for r in rows:
        ccy = str(r.get("ccy") or r.get("currency") or "").strip().upper()
        rd = r.get("rate_date") or r.get("date") or r.get("as_of")
        val = cp.pos_float(r.get("usd_per_unit") if "usd_per_unit" in r else r.get("rate"))
        if ccy and cp.canonical_day(rd) and val is not None:
            keep.append((ccy, rd, val, str(r.get("source_id") or r.get("source") or "unknown")))
    with conn: conn.executemany("INSERT OR REPLACE INTO fx_daily VALUES (?,?,?,?)", keep)
    return len(keep)


def spot_fx_usd(conn: sqlite3.Connection | None, ccy: Any, asof_iso: str, fallback: Mapping[str, Any] | None = None) -> tuple[float | None, str]:
    norm = _norm_ccy(ccy)
    if norm is None: return None, "NO_FX_RATE"
    code, scale = norm
    if code == "USD": return 1.0, "FX_SPOT_USD"
    if conn is not None and cp.canonical_day(day := str(asof_iso or "")[:10]):
        row = conn.execute("SELECT usd_per_unit FROM fx_daily WHERE ccy=? AND rate_date<=? ORDER BY rate_date DESC LIMIT 1", (code, day)).fetchone()
        if row and (val := cp.pos_float(row[0])) is not None: return val * scale, "FX_SPOT_DAILY"
    if (fb := fx_usd(ccy, fallback)) is not None: return fb, "FX_SPOT_FALLBACK"
    return None, "NO_FX_RATE"


def flow_avg_fx_usd(conn: sqlite3.Connection | None, ccy: Any, start_iso: str, end_iso: str, asof_iso: str, fallback: Mapping[str, Any] | None = None) -> tuple[float | None, str]:
    norm = _norm_ccy(ccy)
    if norm is None: return None, "NO_FX_RATE"
    code, scale = norm
    if code == "USD": return 1.0, "FX_PERIOD_AVERAGE"
    lo, hi = str(start_iso or "")[:10], min(str(end_iso or "")[:10], str(asof_iso or "")[:10])
    if conn is not None and cp.canonical_day(lo) and cp.canonical_day(hi) and lo <= hi:
        row = conn.execute("SELECT AVG(usd_per_unit), COUNT(*) FROM fx_daily WHERE ccy=? AND rate_date>=? AND rate_date<=?", (code, lo, hi)).fetchone()
        if row and row[1] and (val := cp.pos_float(row[0])) is not None: return val * scale, "FX_PERIOD_AVERAGE"
    spot, _ = spot_fx_usd(conn, ccy, asof_iso, fallback)
    return (spot, "FX_SPOT_FALLBACK") if spot is not None else (None, "NO_FX_RATE")


def record_terminal(conn: sqlite3.Connection, symbol: str, terminal_status: str, terminal_date: str, *, observed_at_utc: str | None = None, source_id: str = "unknown") -> bool:
    sym, st = str(symbol or "").strip().upper(), str(terminal_status or "").strip().upper()
    if not sym or not st or not cp.canonical_day(terminal_date): raise ValueError("TERMINAL_RECORD_INVALID")
    with conn:
        cur = conn.execute("INSERT OR IGNORE INTO symbol_terminal VALUES (?,?,?,?,?)", (sym, st, terminal_date, str(observed_at_utc or cp.utc_iso()), str(source_id or "unknown")))
    return cur.rowcount > 0


def terminal_asof(conn: sqlite3.Connection, symbol: str, asof: str) -> dict[str, str] | None:
    row = conn.execute("SELECT symbol, terminal_status, terminal_date, observed_at_utc, source_id FROM symbol_terminal WHERE symbol=? AND terminal_date<=?", (str(symbol or "").upper(), str(asof)[:10])).fetchone()
    return {"symbol": row[0], "terminal_status": row[1], "terminal_date": row[2], "observed_at_utc": row[3], "source_id": row[4]} if row else None


def terminals_asof(conn: sqlite3.Connection, asof: str, symbols: Iterable[str] | None = None) -> dict[str, dict[str, str]]:
    rows = conn.execute("SELECT symbol, terminal_status, terminal_date, observed_at_utc, source_id FROM symbol_terminal WHERE terminal_date<=? ORDER BY symbol", (str(asof)[:10],)).fetchall()
    keep = None if symbols is None else {str(s).upper() for s in symbols}
    return {r[0]: {"symbol": r[0], "terminal_status": r[1], "terminal_date": r[2], "observed_at_utc": r[3], "source_id": r[4]} for r in rows if keep is None or r[0] in keep}


def upsert_prices(conn: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> int:
    keep = []
    for r in rows:
        if not (cp.canonical_day(r.get("trade_date")) and (c := cp.pos_float(r.get("close"))) is not None): continue
        o, h, lo, adj, vol = (cp.finite_float(r.get(k)) for k in ("open", "high", "low", "adj_close", "volume"))
        if any(x is not None and x <= 0 for x in (o, h, lo, adj)) or (vol is not None and vol < 0): continue
        if lo is not None and h is not None and lo > h: continue
        keep.append((str(r["symbol"]).upper(), r["trade_date"], o, h, lo, c, adj, vol, r.get("ccy")))
    with conn: conn.executemany("INSERT OR REPLACE INTO prices_daily VALUES (?,?,?,?,?,?,?,?,?)", keep)
    return len(keep)


def _tier(t: Any) -> int | None:
    """None stays NULL (ranked behind every tier by COALESCE(tier, 99)); otherwise only the integers 1, 2, 3."""
    if t is None or (isinstance(t, int) and not isinstance(t, bool) and t in (1, 2, 3)): return t
    raise ValueError(f"INVALID_TIER:{t!r}")


def upsert_fundamentals(conn: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> int:
    """Append-only PIT fundamentals (period_end <= filed_date); explicit observed_at_utc rows never overwrite prior observations."""
    obs_rows, legacy_rows = [], []
    for r in rows:
        tier = _tier(r.get("tier"))
        metric = str(r.get("metric") or r.get("concept") or "").strip()
        obs = str(r.get("observed_at_utc") or "").strip()
        filed = r.get("filed_date") or (obs[:10] if cp.canonical_day(obs[:10]) else None)
        if metric and cp.canonical_day(r.get("period_end")) and cp.canonical_day(filed) and filed >= r["period_end"] and cp.finite_float(r.get("value")) is not None:
            tup = (str(r["symbol"]).upper(), metric, r["period_end"], filed, obs, float(r["value"]), r.get("ccy"), tier, str(r.get("source_id") or "unknown"))
            (obs_rows if obs else legacy_rows).append(tup)
    with conn:
        if obs_rows: conn.executemany("INSERT OR IGNORE INTO fundamentals_pit VALUES (?,?,?,?,?,?,?,?,?)", obs_rows)
        if legacy_rows: conn.executemany("INSERT OR REPLACE INTO fundamentals_pit VALUES (?,?,?,?,?,?,?,?,?)", legacy_rows)
    return len(obs_rows) + len(legacy_rows)


def upsert_cursor(conn: sqlite3.Connection, symbol: str, source_id: str, last_filed_date: str | None, last_checked_utc: str | None, etag: str | None = None) -> None:
    with conn: conn.execute("INSERT OR REPLACE INTO filings_cursor VALUES (?,?,?,?,?)", (str(symbol).upper(), source_id, last_filed_date, last_checked_utc, etag))


def prices_asof(conn: sqlite3.Connection, symbol: str, asof: str, limit: int = 60) -> list[tuple]:
    """[(trade_date, close, adj_close, volume, ccy)] oldest first, trade_date <= asof."""
    rows = conn.execute("SELECT trade_date, close, adj_close, volume, ccy FROM prices_daily WHERE symbol=? AND trade_date<=? ORDER BY trade_date DESC LIMIT ?", (str(symbol).upper(), asof, int(limit))).fetchall()
    return rows[::-1]


def _temp_symbols(conn: sqlite3.Connection, symbols: Iterable[str] | None) -> str:
    if symbols is None: return ""
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS _gp_syms(symbol TEXT PRIMARY KEY)"); conn.execute("DELETE FROM _gp_syms")
    conn.executemany("INSERT OR IGNORE INTO _gp_syms VALUES (?)", ((str(s).upper(),) for s in symbols))
    return " AND f.symbol IN (SELECT symbol FROM _gp_syms)"


def _asof_cutoffs(asof: str) -> tuple[str, str]:
    s = str(asof)
    return s[:10], s if "T" in s else f"{s[:10]}T23:59:59Z"


def pit_rows(conn: sqlite3.Connection, asof: str, symbols: Iterable[str] | None = None) -> list[tuple]:
    """Single query: at asof, highest-authority tier wins (Tier-1 < Tier-2 < Tier-3), then newest filed_date & observed_at_utc <= asof."""
    where, (asof_day, obs_cut) = _temp_symbols(conn, symbols), _asof_cutoffs(asof)
    sql = ("SELECT symbol, metric, period_end, value, ccy, tier FROM (SELECT f.*, ROW_NUMBER() OVER (PARTITION BY f.symbol, f.metric, f.period_end "
           f"ORDER BY COALESCE(f.tier, 99) ASC, f.filed_date DESC, f.observed_at_utc DESC, f.source_id) AS rn FROM fundamentals_pit f "
           f"WHERE f.filed_date <= ? AND f.period_end <= ? AND f.observed_at_utc <= ?{where}) WHERE rn = 1 ORDER BY symbol, metric, period_end")
    return conn.execute(sql, (asof_day, asof_day, obs_cut)).fetchall()


def pit_series(conn: sqlite3.Connection, asof: str, symbols: Iterable[str] | None = None) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """{SYMBOL: {yahooKey: [{asOfDate, currencyCode, reportedValue:{raw}}]}} as known at asof (the nonsec_fundamentals shape)."""
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for sym, metric, end, val, ccy, _tier in pit_rows(conn, asof, symbols):
        out.setdefault(sym, {}).setdefault(metric, []).append({"asOfDate": end, "currencyCode": ccy, "reportedValue": {"raw": float(val)}})
    return out


def liquidity_screen(conn: sqlite3.Connection, asof: str, cfg: Mapping[str, Any], fx_rates: Mapping[str, Any] | None) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """Stage 0: {symbol: {px_usd, dv_usd, last, ccy}} of names whose last close (fresh <= 10 days) and median adj_close*volume over the window pass the USD floors."""
    gate = cfg.get("gates") or {}
    window, min_px, min_dv = int(gate.get("liquidity_window", 20)), float(gate.get("min_price_usd", 1.0)), float(gate.get("min_median_dollar_volume_usd", 5e6))
    floor = (date.fromisoformat(asof) - timedelta(days=window * 3 + 10)).isoformat()
    sql = ("SELECT symbol, trade_date, close, adj_close, volume, ccy FROM (SELECT p.*, ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn "
           "FROM prices_daily p WHERE trade_date <= ? AND trade_date >= ?) WHERE rn <= ? ORDER BY symbol, trade_date")
    by_sym: dict[str, list[tuple]] = {}
    for row in conn.execute(sql, (asof, floor, window)): by_sym.setdefault(row[0], []).append(row)
    delisted = set(terminals_asof(conn, asof))
    passed, rejected = {}, {"NO_PRICE_DATA": 0, "NO_FX_RATE": 0, "STALE_PRICE": 0, "PRICE_BELOW_MIN": 0, "ILLIQUID": 0}
    for sym in sorted(by_sym):
        if sym in delisted: rejected["DELISTED"] = rejected.get("DELISTED", 0) + 1; continue
        rows = by_sym[sym]
        if len(rows) < window: rejected["NO_PRICE_DATA"] += 1; continue
        fx, _ = spot_fx_usd(conn, rows[-1][5], asof, fallback=fx_rates)
        if fx is None: rejected["NO_FX_RATE"] += 1; continue
        last = rows[-1][1]
        if (date.fromisoformat(asof) - date.fromisoformat(last)).days > 10: rejected["STALE_PRICE"] += 1; continue
        px_usd = float(rows[-1][2]) * fx
        dv_usd = statistics.median(float(r[3] if r[3] is not None else r[2]) * float(r[4] or 0.0) for r in rows) * fx
        reason = "PRICE_BELOW_MIN" if px_usd < min_px else "ILLIQUID" if dv_usd < min_dv else None
        if reason: rejected[reason] += 1; continue
        passed[sym] = {"px_usd": round(px_usd, 4), "dv_usd": round(dv_usd, 2), "last": last, "ccy": rows[-1][5]}
    return passed, rejected


def _tw_monthly_due(asof: date, checked: date | None) -> bool:
    due = asof.replace(day=10) if asof.day >= 10 else (asof.replace(day=1) - timedelta(days=1)).replace(day=10)
    return checked is None or checked < due


def build_refresh_queue(conn: sqlite3.Connection, asof: str, symbols: Iterable[str] = (), *, limit: int | None = None) -> list[dict[str, Any]]:
    """Stage 1: stale or newly due filings first. Never-checked names lead (priority 100+); otherwise days since last check / jurisdiction cadence
    (+2 when a quarterly report is overdue); TW also turns due once its monthly revenue deadline (the 10th) passes after the last check."""
    day, delisted = date.fromisoformat(asof), set(terminals_asof(conn, asof))
    cursors = {(r[0], r[1]): r for r in conn.execute("SELECT symbol, source_id, last_filed_date, last_checked_utc FROM filings_cursor ORDER BY symbol, source_id")}
    universe = sorted({str(s).upper() for s in symbols} | {k[0] for k in cursors})
    out: list[dict[str, Any]] = []
    for sym in universe:
        if sym in delisted: continue
        jur = jurisdiction_of(sym); source, cadence = JURISDICTIONS[jur]
        cur = cursors.get((sym, source))
        checked_dt = cp.parse_utc_iso(cur[3]) if cur else None
        checked = checked_dt.date() if checked_dt else None
        filed = cp.parse_iso_day(cur[2]) if cur else None
        if checked is not None and checked > day: checked = None   # a check after asof is invisible at asof: replay sees NEVER_CHECKED
        if filed is not None and filed > day: filed = None
        if checked is None: prio, reason = 100.0 + 1.0 / cadence, "NEVER_CHECKED"
        else:
            age = (day - checked).days; prio, reason = age / cadence, "STALE_CADENCE"
            if jur == "TW" and _tw_monthly_due(day, checked): prio, reason = max(prio, 1.0) + 0.5, "TW_MONTHLY_DUE"
            if filed is None or (day - filed).days > QUARTER_FILING_DUE_DAYS: prio, reason = prio + 2.0, "QUARTERLY_FILING_DUE"
            if prio < 1.0: continue
        out.append({"symbol": sym, "source_id": source, "jurisdiction": jur, "reason": reason, "priority": round(prio, 4)})
    out.sort(key=lambda r: (-r["priority"], r["symbol"]))
    return out[:limit] if limit else out


def _feature(series: Mapping[str, list[dict[str, Any]]]) -> dict[str, Any]:
    valid = [r for r in series.get("quarterlyTotalRevenue", []) if r["reportedValue"]["raw"] > 0]
    ccy = valid[-1].get("currencyCode") if valid else None   # only the latest reporting currency: a USD -> TWD 20-F switch never mixes units
    rev = [(r["asOfDate"], r["reportedValue"]["raw"]) for r in valid if r.get("currencyCode") == ccy]
    if len(rev) < 5: return {"revenue_yoy": None, "currency": ccy, "reason": "INSUFFICIENT_QUARTER_HISTORY"}
    def ago(i: int) -> float | None:
        end = date.fromisoformat(rev[i][0])
        hits = [v for d, v in rev[:i] if 330 <= (end - date.fromisoformat(d)).days <= 400]
        return hits[-1] if hits else None
    yoy, prev = cp.yoy_ratio(rev[-1][1], ago(len(rev) - 1)), cp.yoy_ratio(rev[-2][1], ago(len(rev) - 2))
    gp = dict((r["asOfDate"], r["reportedValue"]["raw"]) for r in series.get("quarterlyGrossProfit", []) if r.get("currencyCode") == ccy)
    gm = cp.gross_margin_from(rev[-1][1], gp.get(rev[-1][0]))
    return {"quarter_end": rev[-1][0], "revenue_yoy": yoy, "revenue_yoy_prev": prev, "revenue_ttm": sum(v for _, v in rev[-4:]), "gross_margin": gm,
            "currency": ccy or None, "reason": None if yoy is not None else "NO_YEAR_AGO_QUARTER"}


def run_global_funnel(conn: sqlite3.Connection, asof: str, cfg: Mapping[str, Any], fx_rates: Mapping[str, Any] | None = None, *, queue_limit: int | None = None) -> dict[str, Any]:
    """Stage 0 liquidity -> stage 1 refresh queue -> stage 2 single-query PIT features; `ranked` is the deterministic borderless prefilter order."""
    passed, rejected = liquidity_screen(conn, asof, cfg, fx_rates)
    queue = build_refresh_queue(conn, asof, passed, limit=queue_limit)
    series = pit_series(conn, asof, passed)
    features = {s: {**_feature(series.get(s, {})), **passed[s]} for s in passed}
    ranked = sorted(features, key=lambda s: (features[s]["revenue_yoy"] is None, -(features[s]["revenue_yoy"] or 0.0), -features[s]["dv_usd"], s))
    return {"asof": asof, "stage0": {"scanned": len(passed) + sum(rejected.values()), "passed": len(passed), "rejected": rejected},
            "refresh_queue": queue, "features": features, "ranked": ranked, "series": series, "terminals": terminals_asof(conn, asof)}


def open_runtime_store(root: Path) -> sqlite3.Connection | None:
    """Read-only handle on <root>/data/cache/global_pit.sqlite, or None when absent or unreadable (the pool then runs on the JSON caches alone)."""
    path = Path(root) / DEFAULT_REL
    if not path.is_file(): return None
    try: return connect(path, readonly=True)
    except (sqlite3.Error, ValueError, OSError): return None


def pit_revenue_signals(conn: sqlite3.Connection, asof: str, *, max_tier: int = 1) -> list[dict[str, Any]]:
    """One signal per (symbol, filed_date <= asof) from Tier-1 (up to max_tier) quarterly revenue known at that filing (same-currency YoY, _feature logic).
    Short histories emit score 0.0 with the named reason as basis, so each historical rebalance sees the genuine PIT state."""
    asof_day, obs_cut = _asof_cutoffs(asof)
    rows = conn.execute("SELECT symbol, period_end, filed_date, value, ccy FROM fundamentals_pit WHERE metric = 'quarterlyTotalRevenue' AND tier <= ? "
                        "AND filed_date <= ? AND period_end <= ? AND observed_at_utc <= ? ORDER BY symbol, filed_date, period_end, observed_at_utc, source_id", (int(max_tier), asof_day, asof_day, obs_cut)).fetchall()
    out: list[dict[str, Any]] = []
    for sym, grp in groupby(rows, key=lambda r: r[0]):
        known: dict[str, tuple[float, Any]] = {}
        for fd, batch in groupby(grp, key=lambda r: r[2]):
            for _, end, _, val, ccy in batch: known[end] = (float(val), ccy)   # a later filing restates the period from its filed date on
            feat = _feature({"quarterlyTotalRevenue": [{"asOfDate": e, "currencyCode": c, "reportedValue": {"raw": v}} for e, (v, c) in sorted(known.items())]})
            yoy = feat["revenue_yoy"]
            out.append({"symbol": sym, "filed_date": fd, "score": round(yoy, 6) if yoy is not None else 0.0, "basis": "PIT_REVENUE_YOY" if yoy is not None else feat["reason"]})
    return out


def pit_yoy_signals(conn: sqlite3.Connection, asof: str) -> list[dict[str, Any]]:
    """Signals of issuer-reported revenue YoY rows (metric revenueYoY, decimal) filed on or before asof."""
    asof_day, obs_cut = _asof_cutoffs(asof)
    return [{"symbol": s, "filed_date": fd, "score": round(float(v), 6), "basis": "PIT_REPORTED_YOY"} for s, fd, v in conn.execute(
        "SELECT symbol, filed_date, value FROM fundamentals_pit WHERE metric = 'revenueYoY' AND filed_date <= ? AND period_end <= ? AND observed_at_utc <= ? ORDER BY symbol, filed_date, observed_at_utc, source_id", (asof_day, asof_day, obs_cut))]


NONSEC_LAG_DAYS = {"quarterly": 60, "annual": 90}   # conservative availability lag of an undated non-SEC timeseries value (period end + lag = filed)
BENCHMARK_SYMBOLS = ("ACWI", "SPY", "QQQ", "SOXX")


def sync_runtime_caches(root: Path, db_path: Path, as_of: date, *, symbols: Iterable[str] | None = None) -> dict[str, int]:
    """Read-only <root>/data caches -> the Workbench PIT store at db_path, which must not sit inside root or this repository (refused otherwise).
    Prices: universe bars and prices/latest benchmark closes with trade_date <= as_of. Fundamentals with period_end <= filed_date <= as_of:
    SEC deep reports (Tier 1, real 10-Q / 10-K filed date), SEC-universe YoY (Tier 1, observed date) and non-SEC timeseries (Tier 2, period end +
    NONSEC_LAG_DAYS). symbols=None: active pool, waiting_global, deep-report and non-SEC names (the backtestable universe)."""
    import global_universe as gu
    db, rt, repo = Path(os.path.abspath(db_path)), Path(os.path.abspath(root)).resolve(), Path(__file__).resolve().parents[1]
    for side in (db, db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm")): cp.assert_no_reparse(side, err="GLOBAL_PIT_UNSAFE_PATH")
    if any(base == db.resolve() or base in db.resolve().parents for base in (rt, repo)): raise ValueError("GLOBAL_PIT_DB_INSIDE_RUNTIME_OR_REPO")
    asof, rd = as_of.isoformat(), lambda rel: gu.cache_doc(rt, rel)
    pool, px = rd("cache/active_pool.json"), rd("cache/prices/latest.json")
    deep, nsf, su = ((rd(f"cache/{r}").get(k) or {}) for r, k in (("company_deep_reports_latest.json", "reports"), ("nonsec_fundamentals/latest.json", "symbols"), ("sec_universe/latest.json", "records")))
    quotes = px.get("symbols") if isinstance(px.get("symbols"), dict) else {}
    if symbols is None:
        symbols = [*(m.get("symbol") for k in ("members", "global_top20") for m in pool.get(k) or () if isinstance(m, dict)), *(pool.get("waiting_global") or ()), *deep, *nsf]
    universe = sorted({str(s).upper() for s in symbols if s})
    ok = lambda end, filed: bool(cp.canonical_day(end) and cp.canonical_day(filed) and end <= filed <= asof)   # noqa: E731
    f_rows: list[dict[str, Any]] = []
    for sym, rep in deep.items():
        m = (rep.get("metrics") or {}) if isinstance(rep, dict) else {}
        filed = ((rep.get("orders") or {}).get("filed") or m.get("filed") or rep.get("filed")) if isinstance(rep, dict) else None
        if str(sym).upper() not in universe or not ok(end := m.get("quarter_end"), filed): continue
        for metric, key, scale in (("quarterlyTotalRevenue", "revenue", 1.0), ("quarterlyGrossProfit", "gross_profit", 1.0), ("quarterlyOperatingIncome", "operating_income", 1.0),
                                   ("quarterlyNetIncome", "net_income", 1.0), ("revenueYoY", "revenue_yoy_pct", 0.01)):
            if (v := cp.finite_float(m.get(key))) is not None:
                f_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "value": v * scale, "ccy": None if scale != 1.0 else "USD", "tier": 1, "source_id": "sec-deep-report"})
    for rec in su.values() if isinstance(su, dict) else ():
        if isinstance(rec, dict) and str(rec.get("t") or "").upper() in universe and cp.finite_float(rec.get("y")) is not None and ok(rec.get("q"), rec.get("u")):
            f_rows.append({"symbol": rec["t"], "metric": "revenueYoY", "period_end": rec["q"], "filed_date": rec["u"], "value": float(rec["y"]), "tier": 1, "source_id": "sec-universe-observed"})
    for sym, ser in nsf.items():
        if str(sym).upper() not in universe or not isinstance(ser, dict): continue
        ccy = gu.nsf.currency(ser)
        for key in ser:
            lag = NONSEC_LAG_DAYS["quarterly" if key.startswith("quarterly") else "annual"]
            for end, v in gu.nsf._rows(ser, key):
                if ok(end, filed := (date.fromisoformat(end) + timedelta(days=lag)).isoformat()):
                    f_rows.append({"symbol": sym, "metric": key, "period_end": end, "filed_date": filed, "value": v, "ccy": ccy, "tier": 2, "source_id": "nonsec-timeseries-lag"})
    p_rows: list[dict[str, Any]] = []
    cut = int(as_of.strftime("%Y%m%d"))
    for sym in (*universe, *BENCHMARK_SYMBOLS):
        q = quotes.get(sym) if isinstance(quotes.get(sym), dict) else {}
        mkt = gu.market_code_of(sym)
        ccy = q.get("currency") or ("GBX" if mkt == "UK" else gu.MARKET_TO_CCY.get(mkt, "USD"))
        raw = cp.safe_read_json(rt / "data/cache/universe_prices/bars" / f"{sym}.json", []) if gu._SYM_OK.fullmatch(sym) else []
        for b in raw if isinstance(raw, list) else ():
            if isinstance(b, list) and len(b) >= 3 and isinstance(b[0], int) and b[0] <= cut:
                d = str(b[0])
                p_rows.append({"symbol": sym, "trade_date": f"{d[:4]}-{d[4:6]}-{d[6:8]}", "close": b[1], "adj_close": b[2], "volume": b[3] if len(b) > 3 else None, "ccy": ccy})
    for b, info in (px.get("benchmarks") or {}).items():
        for row in (info.get("closes_w") or ()) if isinstance(info, dict) else ():
            if isinstance(row, list) and len(row) >= 2 and cp.canonical_day(row[0]) and row[0] <= asof:
                p_rows.append({"symbol": b, "trade_date": row[0], "close": row[1], "ccy": info.get("currency") or "USD"})
    conn = connect(db)
    try:
        import build_t05_prices_fx as t05
        if isinstance(px, Mapping) and px.get("fx"):
            try: t05.sync_fx_to_pit_store(px, pit_conn=conn)
            except (OSError, ValueError, sqlite3.Error): pass
        return {"symbols": len(universe), "fundamentals": upsert_fundamentals(conn, f_rows), "prices": upsert_prices(conn, p_rows)}
    finally: close_safely(conn)


def _synced_payload(root: Path, as_of: date, out_dir: Path) -> dict[str, Any]:
    """No runtime store: sync the runtime caches into <out_dir>/global_pit.sqlite (Workbench out dir only) and backtest on it."""
    out = Path(os.path.abspath(out_dir))
    safe_db = out / "global_pit.sqlite"
    cp.assert_no_reparse(safe_db, err="GLOBAL_PIT_UNSAFE_PATH")
    cp.assert_inside(out, safe_db, err="GLOBAL_PIT_UNSAFE_PATH")
    counts, asof = sync_runtime_caches(root, safe_db, as_of), as_of.isoformat()
    conn = connect(safe_db, readonly=True)
    try:
        signals = [s for s in pit_revenue_signals(conn, asof, max_tier=2) if s["basis"] == "PIT_REVENUE_YOY"] + pit_yoy_signals(conn, asof)
        bench = tuple(b for b in BENCHMARK_SYMBOLS if prices_asof(conn, b, asof, 1))
        prices = {s: px for s in dict.fromkeys((*(r["symbol"] for r in signals), *bench)) if (px := [[d, adj if adj and adj > 0 else c] for d, c, adj, _, _ in prices_asof(conn, s, asof, limit=800)])}
        base = {"available": True, "sync": counts, "db": safe_db.name, "signals": len(signals), "benchmarks": list(bench)}
        if not (signals and prices and bench): return base
        import workbench_backtest_pit as bt
        rbs = [(as_of - timedelta(days=30 * k)).isoformat() for k in range(12, 0, -1)]
        return {**base, "backtest": bt.run_pit_backtest(signals, prices, rbs, as_of=as_of, benchmarks=bench)}
    finally: conn.close()


def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None) -> dict[str, Any]:
    conn = open_runtime_store(root)
    if conn is None: return {"available": False} if out_dir is None else _synced_payload(root, as_of, out_dir)
    try:
        asof = as_of.isoformat()
        signals = pit_revenue_signals(conn, asof)
        syms = list(dict.fromkeys(r["symbol"] for r in signals))
        prices: dict[str, list[list[Any]]] = {}
        for s in dict.fromkeys((*syms, "ACWI", "SPY", "QQQ")):
            px = [[d, adj if adj and adj > 0 else c] for d, c, adj, _, _ in prices_asof(conn, s, asof, limit=420)]
            if px: prices[s] = px
        if not (signals and prices): return {"available": True, "signals": len(signals), "prices": len(prices)}
        import workbench_backtest_pit as bt
        rbs = [(as_of - timedelta(days=30 * k)).isoformat() for k in range(12, 0, -1)]
        return {"available": True, "backtest": bt.run_pit_backtest(signals, prices, rbs, as_of=as_of)}
    finally: conn.close()
