#!/usr/bin/env python3
"""v4.0 global point-in-time store (SQLite WAL, data/cache/global_pit.sqlite) and 3-stage borderless funnel."""; from __future__ import annotations; import json, os, re, sqlite3, statistics, time, urllib.parse, urllib.request; from datetime import date, datetime, timedelta, timezone; from itertools import groupby; from pathlib import Path; from typing import Any, Callable, Iterable, Mapping; from urllib.parse import quote
import core_primitives as cp
DEFAULT_REL, WAL_BATCH_SIZE, WAL_CHECKPOINT_BYTES = Path("data") / "cache" / "global_pit.sqlite", 5_000, 64 * 1024 * 1024
SCHEMA = "CREATE TABLE IF NOT EXISTS prices_daily(symbol TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, adj_close REAL, volume REAL, ccy TEXT, PRIMARY KEY(symbol, trade_date)) WITHOUT ROWID;CREATE INDEX IF NOT EXISTS ix_prices_day ON prices_daily(trade_date);CREATE TABLE IF NOT EXISTS fundamentals_pit(symbol TEXT NOT NULL, metric TEXT NOT NULL, period_end TEXT NOT NULL, filed_date TEXT NOT NULL, observed_at_utc TEXT NOT NULL DEFAULT '', value REAL NOT NULL, ccy TEXT, tier INTEGER, source_id TEXT NOT NULL, PRIMARY KEY(symbol, metric, period_end, filed_date, observed_at_utc, source_id)) WITHOUT ROWID;CREATE INDEX IF NOT EXISTS ix_fund_filed ON fundamentals_pit(filed_date);CREATE INDEX IF NOT EXISTS ix_fund_lookup ON fundamentals_pit(symbol, metric, period_end, filed_date);CREATE TABLE IF NOT EXISTS filings_cursor(symbol TEXT NOT NULL, source_id TEXT NOT NULL, last_filed_date TEXT, last_checked_utc TEXT, etag TEXT, PRIMARY KEY(symbol, source_id)) WITHOUT ROWID;CREATE TABLE IF NOT EXISTS fx_daily(ccy TEXT NOT NULL, rate_date TEXT NOT NULL, usd_per_unit REAL NOT NULL, source_id TEXT NOT NULL, PRIMARY KEY(ccy, rate_date)) WITHOUT ROWID;CREATE TABLE IF NOT EXISTS symbol_terminal(symbol TEXT NOT NULL PRIMARY KEY, terminal_status TEXT NOT NULL, terminal_date TEXT NOT NULL, observed_at_utc TEXT NOT NULL, source_id TEXT NOT NULL) WITHOUT ROWID;CREATE TRIGGER IF NOT EXISTS tr_terminal_no_update BEFORE UPDATE ON symbol_terminal BEGIN SELECT RAISE(ABORT, 'TERMINAL_STATUS_IMMUTABLE'); END;CREATE TRIGGER IF NOT EXISTS tr_terminal_no_delete BEFORE DELETE ON symbol_terminal BEGIN SELECT RAISE(ABORT, 'TERMINAL_STATUS_IMMUTABLE'); END;"
JURISDICTIONS: dict[str, tuple[str, int]] = {"US": ("sec-edgar", 1), "TW": ("tw-mops", 30), "JP": ("jp-edinet", 1), "KR": ("kr-opendart", 1), "HK": ("hkex-news", 7), "OTHER": ("issuer-quarterly", 91)}
_SUFFIX_JUR, QUARTER_FILING_DUE_DAYS, NONSEC_LAG_DAYS, BENCHMARK_SYMBOLS = {".TW": "TW", ".TWO": "TW", ".T": "JP", ".KS": "KR", ".KQ": "KR", ".HK": "HK"}, 100, {"quarterly": 60, "annual": 90}, ("ACWI", "SPY", "QQQ", "SOXX")
jurisdiction_of = lambda symbol: "US" if "." not in (up := str(symbol or "").strip().upper()) else _SUFFIX_JUR.get("." + up.rsplit(".", 1)[1], "OTHER")  # noqa: E731
_norm_ccy = lambda raw: None if not (s := str(raw or "").strip()) else (("GBP", 0.01) if s in ("GBp", "GBX", "GBx") else (s.upper(), 1.0))  # noqa: E731
_term_dict = lambda r: {"symbol": r[0], "terminal_status": r[1], "terminal_date": r[2], "observed_at_utc": r[3], "source_id": r[4]}  # noqa: E731
_asof_cutoffs = lambda asof: (str(asof)[:10], str(asof) if "T" in str(asof) else f"{str(asof)[:10]}T23:59:59Z")  # noqa: E731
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
prices_asof = lambda conn, symbol, asof, limit=60: conn.execute("SELECT trade_date, close, adj_close, volume, ccy FROM prices_daily WHERE symbol=? AND trade_date<=? ORDER BY trade_date DESC LIMIT ?", (str(symbol).upper(), asof, int(limit))).fetchall()[::-1]  # noqa: E731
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
_tw_monthly_due = lambda asof, checked: checked is None or checked < (asof.replace(day=10) if asof.day >= 10 else (asof.replace(day=1) - timedelta(days=1)).replace(day=10))  # noqa: E731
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
    import global_universe as gu; db, rt, repo = Path(os.path.abspath(db_path)), Path(os.path.abspath(root)).resolve(), Path(__file__).resolve().parents[1]; [cp.assert_no_reparse(s, err="GLOBAL_PIT_UNSAFE_PATH") for s in (db, db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm"))]; cp.req(not any(base == db.resolve() or base in db.resolve().parents for base in (rt, repo)), "GLOBAL_PIT_DB_INSIDE_RUNTIME_OR_REPO"); asof, rd = as_of.isoformat(), lambda rel: gu.cache_doc(rt, rel); pool, px = rd("cache/active_pool.json"), rd("cache/prices/latest.json"); deep, nsf, su = ((rd(f"cache/{r}").get(k) or {}) for r, k in (("company_deep_reports_latest.json", "reports"), ("nonsec_fundamentals/latest.json", "symbols"), ("sec_universe/latest.json", "records"))); quotes = px.get("symbols") if isinstance(px.get("symbols"), dict) else {}
    if symbols is None: symbols = [*(m.get("symbol") for k in ("members", "global_top20") for m in pool.get(k) or () if isinstance(m, dict)), *(pool.get("waiting_global") or ()), *deep, *nsf]
    universe, ok, f_rows, p_rows, cut = sorted({str(s).upper() for s in symbols if s}), (lambda end, filed: bool(cp.canonical_day(end) and cp.canonical_day(filed) and end <= filed <= asof)), [], [], int(as_of.strftime("%Y%m%d"))
    for sym, rep in deep.items():
        m, filed = ((rep.get("metrics") or {}) if isinstance(rep, dict) else {}), (((rep.get("orders") or {}).get("filed") or (rep.get("metrics") or {}).get("filed") or rep.get("filed")) if isinstance(rep, dict) else None)
        if str(sym).upper() in universe and ok(end := m.get("quarter_end"), filed): [f_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "value": v * scale, "ccy": None if scale != 1.0 else "USD", "tier": 1, "source_id": "sec-deep-report"}) for metric, key, scale in (("quarterlyTotalRevenue", "revenue", 1.0), ("quarterlyGrossProfit", "gross_profit", 1.0), ("quarterlyOperatingIncome", "operating_income", 1.0), ("quarterlyNetIncome", "net_income", 1.0), ("revenueYoY", "revenue_yoy_pct", 0.01)) if (v := cp.finite_float(m.get(key))) is not None]
    [f_rows.append({"symbol": rec["t"], "metric": "revenueYoY", "period_end": rec["q"], "filed_date": rec["u"], "value": float(rec["y"]), "tier": 1, "source_id": "sec-universe-observed"}) for rec in (su.values() if isinstance(su, dict) else ()) if isinstance(rec, dict) and str(rec.get("t") or "").upper() in universe and cp.finite_float(rec.get("y")) is not None and ok(rec.get("q"), rec.get("u"))]
    for sym, ser in nsf.items():
        if str(sym).upper() in universe and isinstance(ser, dict): ccy = gu.nsf.currency(ser); [f_rows.append({"symbol": sym, "metric": key, "period_end": end, "filed_date": filed, "value": v, "ccy": ccy, "tier": 2, "source_id": "nonsec-timeseries-lag"}) for key in ser for end, v in gu.nsf._rows(ser, key) if ok(end, filed := (date.fromisoformat(end) + timedelta(days=NONSEC_LAG_DAYS["quarterly" if key.startswith("quarterly") else "annual"])).isoformat())]
    for sym in (*universe, *BENCHMARK_SYMBOLS): q, mkt = quotes.get(sym) if isinstance(quotes.get(sym), dict) else {}, gu.market_code_of(sym); ccy = q.get("currency") or ("GBX" if mkt == "UK" else gu.MARKET_TO_CCY.get(mkt, "USD")); raw = cp.safe_read_json(rt / "data/cache/universe_prices/bars" / f"{sym}.json", []) if gu._SYM_OK.fullmatch(sym) else []; [p_rows.append({"symbol": sym, "trade_date": f"{(d := str(b[0]))[:4]}-{d[4:6]}-{d[6:8]}", "close": b[1], "adj_close": b[2], "volume": b[3] if len(b) > 3 else None, **({"open": b[4], "high": b[5], "low": b[6]} if len(b) >= 7 else {}), "ccy": ccy}) for b in (raw if isinstance(raw, list) else ()) if isinstance(b, list) and len(b) >= 3 and isinstance(b[0], int) and b[0] <= cut]
    [p_rows.append({"symbol": b, "trade_date": row[0], "close": row[1], "ccy": info.get("currency") or "USD"}) for b, info in (px.get("benchmarks") or {}).items() if isinstance(info, dict) for row in (info.get("closes_w") or ()) if isinstance(row, list) and len(row) >= 2 and cp.canonical_day(row[0]) and row[0] <= asof]; conn = connect(db)
    try:
        import build_price_shards as t05
        if isinstance(px, Mapping) and px.get("fx"):
            try: t05.sync_fx_to_pit_store(px, pit_conn=conn)
            except (OSError, ValueError, sqlite3.Error): pass
        return {"symbols": len(universe), "fundamentals": upsert_fundamentals(conn, f_rows), "prices": upsert_prices(conn, p_rows)}
    finally: close_safely(conn)
def _run_bt(conn: sqlite3.Connection, asof: str, signals: list[dict[str, Any]], syms: Iterable[str], limit: int, as_of: date, bench: tuple[str, ...] | None = None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if not ((prices := {s: px for s in dict.fromkeys(syms) if (px := [[d, adj if adj and adj > 0 else c] for d, c, adj, _, _ in prices_asof(conn, s, asof, limit=limit)])}) and signals and (bench is None or bench)): return prices, None
    import workbench_backtest_pit as bt; return prices, bt.run_pit_backtest(signals, prices, [(as_of - timedelta(days=30 * k)).isoformat() for k in range(12, 0, -1)], as_of=as_of, **({"benchmarks": bench} if bench is not None else {}))
def _synced_payload(root: Path, as_of: date, out_dir: Path) -> dict[str, Any]:
    out = Path(os.path.abspath(out_dir)); safe_db = out / "global_pit.sqlite"; cp.assert_no_reparse(safe_db, err="GLOBAL_PIT_UNSAFE_PATH"); cp.assert_inside(out, safe_db, err="GLOBAL_PIT_UNSAFE_PATH"); counts, asof = sync_runtime_caches(root, safe_db, as_of), as_of.isoformat(); conn = connect(safe_db, readonly=True)
    try: signals = [s for s in pit_revenue_signals(conn, asof, max_tier=2) if s["basis"] == "PIT_REVENUE_YOY"] + pit_yoy_signals(conn, asof); bench = tuple(b for b in BENCHMARK_SYMBOLS if prices_asof(conn, b, asof, 1)); _, backtest = _run_bt(conn, asof, signals, (*(r["symbol"] for r in signals), *bench), 800, as_of, bench); base = {"available": True, "sync": counts, "db": safe_db.name, "signals": len(signals), "benchmarks": list(bench)}; return {**base, "backtest": backtest} if backtest is not None else base
    finally: conn.close()
def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None) -> dict[str, Any]:
    if (conn := open_runtime_store(root)) is None: return {"available": False} if out_dir is None else _synced_payload(root, as_of, out_dir)
    try: asof = as_of.isoformat(); signals = pit_revenue_signals(conn, asof); prices, backtest = _run_bt(conn, asof, signals, (*(r["symbol"] for r in signals), "ACWI", "SPY", "QQQ"), 420, as_of); return {"available": True, "backtest": backtest} if backtest is not None else {"available": True, "signals": len(signals), "prices": len(prices)}
    finally: conn.close()
OPENDART_URL, EDINET_DOCS_URL, EDINET_DOC_FORMS, _Q_END = "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json", "https://api.edinet-fsa.go.jp/api/v2/documents.json", frozenset(("120", "140", "160")), {"11013": "03-31", "11012": "06-30", "11014": "09-30", "11011": "12-31"}; _ACCT = {"매출액": "Revenue", "수익(매출액)": "Revenue", "영업수익": "Revenue", "매출총이익": "GrossProfit", "영업이익": "OperatingIncome", "당기순이익": "NetIncome", "자본총계": "StockholdersEquity", "자산총계": "TotalAssets"}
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
        for rc, m_end in _Q_END.items():
            if (end := f"{yr:04d}-{m_end}") > asof.isoformat(): continue
            qstr = urllib.parse.urlencode({"crtfc_key": key, "corp_code": corp, "bsns_year": str(yr), "reprt_code": rc, "fs_div": "CFS"})
            try:
                sleep_fn(wait); doc = json.loads(get(f"{OPENDART_URL}?{qstr}").decode("utf-8"))
                if doc.get("status") == "013": sleep_fn(wait); doc = json.loads(get(f"{OPENDART_URL}?{qstr[:-3]}OFS").decode("utf-8"))
                if doc.get("status") != "000" or not isinstance(lst := doc.get("list"), list): continue
                for r in ([x for x in lst if x.get("fs_div") == "CFS"] or [x for x in lst if x.get("fs_div") == "OFS"] or lst):
                    if str(r.get("currency") or "KRW").upper() == "KRW" and (acct := _ACCT.get(str(r.get("account_nm") or "").strip())) and (filed := (f"{fd[:4]}-{fd[4:6]}-{fd[6:8]}" if len(fd := str(r.get("rcept_dt") or "").strip()) == 8 and fd.isdigit() else end)) >= end and (val := _num(r.get("thstrm_amount"))) is not None: _emit_pit(by_sym, pit_rows, sym, f"{'annual' if rc == '11011' else 'quarterly'}{'TotalRevenue' if acct == 'Revenue' else acct}", end, filed, val, "KRW", obs_utc, "kr-opendart")
            except Exception: failed += 1
    return {"provider": "fss_dart", "status": "OK" if failed == 0 else "PARTIAL", "failed": failed, "symbols": by_sym, "pit_rows": pit_rows}
def collect_jp_edinet(targets: Iterable[str] | None = None, *, fetch_fn: Callable[[str, dict[str, str]], bytes] | None = None, today: date | None = None, max_rps: float = 1.5, sleep_fn: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Collect JP EDINET v2 filings (Subscription-Key header only, exclude withdrawn) when EDINET_API_KEY is set."""
    if not (key := os.environ.get("EDINET_API_KEY", "").strip()): return {"provider": "fsa_edinet", "status": "SKIPPED_UNCONFIGURED", "failed": 0, "symbols": {}, "pit_rows": []}
    asof, want, hdrs, get, by_sym, pit_rows, failed, obs_utc = (today or datetime.now(timezone.utc).date()), ({str(s).upper() for s in targets} if targets else set()), {"Subscription-Key": key}, fetch_fn or _http_bytes, {}, [], 0, cp.utc_iso()
    try:
        sleep_fn(1.0 / max(max_rps, 0.1)); meta = json.loads(get(f"{EDINET_DOCS_URL}?date={asof.isoformat()}&type=2", hdrs).decode("utf-8"))
        for row in meta.get("results") or ():
            if not isinstance(row, dict) or str(row.get("withdrawalStatus") or "0") != "0" or str(row.get("docTypeCode") or "") not in EDINET_DOC_FORMS or not re.fullmatch(r"\d{4,5}", sec_code := str(row.get("secCode") or "").strip()): continue
            sym, filed, end = f"{sec_code[:4]}.T", str(row.get("submitDateTime") or "")[:10], str(row.get("periodEnd") or "").strip()
            if not ((want and sym not in want) or not (cp.canonical_day(filed) and cp.canonical_day(end) and filed >= end) or str(row.get("currency") or "JPY").upper() != "JPY"): [_emit_pit(by_sym, pit_rows, sym, f"{'annual' if row.get('docTypeCode') == '120' else 'quarterly'}{acct}", end, filed, val, "JPY", obs_utc, "jp-edinet") for skey, acct in (("revenue", "TotalRevenue"), ("gross_profit", "GrossProfit"), ("operating_income", "OperatingIncome"), ("net_income", "NetIncome")) if (val := _num(row.get(skey))) is not None]
    except Exception: failed += 1
    return {"provider": "fsa_edinet", "status": "OK" if failed == 0 else "PARTIAL", "failed": failed, "symbols": by_sym, "pit_rows": pit_rows}
def collect_asia_filings(root: Path, now: datetime, *, kr_targets: Iterable[Mapping[str, Any]] | Mapping[str, str] = (), jp_targets: Iterable[str] | None = None, kr_fetch: Any = None, jp_fetch: Any = None) -> dict[str, Any]:
    """Run optional KR OpenDART and JP EDINET v2 collectors; return aggregated status and PIT rows."""; day = now.date(); kr, jp = collect_kr_opendart(kr_targets, fetch_fn=kr_fetch, today=day), collect_jp_edinet(jp_targets, fetch_fn=jp_fetch, today=day); merged = {**kr["symbols"]}
    for sym, ser in jp["symbols"].items(): merged[sym] = {**merged.get(sym, {}), **ser}
    return {"collector": "asia_filings", "status": "OK" if kr["failed"] + jp["failed"] == 0 else "PARTIAL", "kr": kr["status"], "jp": jp["status"], "symbols": merged, "pit_rows": [*kr["pit_rows"], *jp["pit_rows"]], "failed": kr["failed"] + jp["failed"]}
