#!/usr/bin/env python3
"""v4.0 Workbench strict point-in-time (PIT) backtester and 4-way option ledger rows (local-only, never sealed).

PIT: a signal is visible on a rebalance only when filed_date <= rebalance_date (later filings are counted, never used). Delisting returns
and split / cash corporate actions are applied; slippage is charged per leg (20 bps US, 40 bps non-US). The equal-weight Top-N book is
compared with ACWI / SPY / QQQ on +30 / +90 / +180 / +365 days: alpha, win rate, Sharpe, Sortino, max drawdown, turnover.
shortcut: windows of one horizon overlap when rebalances are closer than the horizon; Sharpe / drawdown then read the window sequence."""
from __future__ import annotations

import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path
from statistics import NormalDist
from typing import Any, Iterable, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp  # noqa: E402
import estimate_scorecard as sc  # noqa: E402

HORIZONS, BENCHMARKS, PRIMARY = (30, 90, 180, 365), ("ACWI", "SPY", "QQQ"), "ACWI"
SLIPPAGE_BPS, PRICE_SLACK_DAYS = {"US": 20.0, "NONUS": 40.0}, 7
TRACK = {"track": "WORKBENCH_LOCAL_ONLY", "public_kv": False}
settle_option = sc.v4_option_pnl
append_v4_ledger, load_v4_ledger, score_v4_ledger = sc.append_v4_ledger, sc.load_v4_ledger, sc.score_v4_ledger


def _d(v: Any) -> date | None:
    return v if isinstance(v, date) else cp.parse_iso_day(v)


def slippage_bps(symbol: str, market: str | None = None) -> float:
    return SLIPPAGE_BPS["US" if (market or ("US" if "." not in str(symbol) else "NONUS")) == "US" else "NONUS"]


def price_at(series: Any, day: date, slack: int = PRICE_SLACK_DAYS) -> float | None:
    """The close on or before `day` (at most `slack` days earlier) from [[iso day, close], ...] or {iso day: close}."""
    best = None
    for d, c in (series.items() if isinstance(series, dict) else series or ()):
        dd, cc = _d(d), cp.pos_float(c)
        if dd and cc and dd <= day and (best is None or dd > best[0]):
            best = (dd, cc)
    return best[1] if best and (day - best[0]).days <= slack else None


def _score(s: dict[str, Any]) -> float | None:
    return cp.finite_float(s.get("score"))


def _canon(s: dict[str, Any]) -> str:
    return json.dumps(s, sort_keys=True, ensure_ascii=True, default=str)


def pit_visible(signals: Iterable[dict[str, Any]], rebalance: date) -> tuple[dict[str, dict[str, Any]], int]:
    """({SYMBOL: newest signal filed on or before the rebalance}, number of signals filed later = withheld). A signal without a finite score is
    ignored; same-day filings of one symbol are broken deterministically by (filed, score, canonical JSON)."""
    keep: dict[str, dict[str, Any]] = {}
    future = 0
    for s in signals:
        if _score(s) is None: continue
        f = _d(s.get("filed_date"))
        if f is None or f > rebalance:
            future += 1
            continue
        k = str(s["symbol"]).upper()
        if k not in keep or (f, _score(s), _canon(s)) > (_d(keep[k]["filed_date"]), _score(keep[k]), _canon(keep[k])):
            keep[k] = s
    return keep, future


def _last_close_in(series: Any, start: date, end: date) -> float | None:
    """The last positive close in (start, end]: a long suspension before a delisting keeps its pre-suspension drawdown."""
    best = None
    for d, c in (series.items() if isinstance(series, dict) else series or ()):
        dd, cc = _d(d), cp.pos_float(c)
        if dd and cc and start < dd <= end and (best is None or dd > best[0]):
            best = (dd, cc)
    return best[1] if best else None


def position_return(symbol: str, entry_day: date, exit_day: date, prices: dict[str, Any], *, market: str | None = None,
                    delistings: dict[str, Any] | None = None, actions: dict[str, list[dict[str, Any]]] | None = None) -> float | None:
    """Net return of one long leg after entry and exit slippage; None without an entry price. A delisting inside the window exits at the last
    close in the holding window times (1 + delisting return), or at the delisting return alone without any close. Corporate actions inside the
    window: gross = stock_gross x product(split_factor) + sum(cash per entry share) / entry (a pre-split cash amount is never magnified)."""
    series = prices.get(symbol) or []
    entry = price_at(series, entry_day)
    if entry is None: return None
    dl, end = (delistings or {}).get(symbol), exit_day
    dd = _d(dl.get("date")) if dl else None
    if dd and dd <= entry_day: return None
    if dd and dd <= exit_day:
        last, end, dlr = price_at(series, dd, slack=30) or _last_close_in(series, entry_day, dd), dd, cp.finite_float(dl.get("return"))
        stock_gross = (last / entry) * (1 + (dlr if dlr is not None else 0.0)) if last else 1 + (dlr if dlr is not None else -1.0)
    else:
        if (ex := price_at(series, exit_day)) is None: return None
        stock_gross = ex / entry
    sf_prod, cash_sum = 1.0, 0.0
    for a in sorted((actions or {}).get(symbol, ()), key=lambda x: (_d(x.get("date")) or date.min, _canon(x))):
        if (ad := _d(a.get("date"))) and entry_day < ad <= end:
            sf_prod *= cp.pos_float(a.get("split_factor", 1.0)) or 1.0
            cash_sum += cp.finite_float(a.get("cash", 0.0)) or 0.0
    gross = stock_gross * sf_prod + cash_sum / entry
    s = slippage_bps(symbol, market) / 1e4
    return max(gross, 0.0) * (1 - s) / (1 + s) - 1


def _bench(prices: dict[str, Any], b: str, start: date, end: date) -> float | None:
    s0, s1 = price_at(prices.get(b) or [], start), price_at(prices.get(b) or [], end)
    return s1 / s0 - 1 if s0 and s1 else None


def _sd(xs: list[float], *, zero_mean: bool = False) -> float | None:
    if len(xs) < 2: return None
    m = 0.0 if zero_mean else sum(xs) / len(xs)
    v = sum((x - m) ** 2 for x in xs) / (len(xs) - 1)
    return math.sqrt(v) if v > 0 else None


def _metrics(ws: list[dict[str, Any]], h: int, benchmarks: tuple[str, ...] = BENCHMARKS) -> dict[str, Any]:
    if not ws: return {"n": 0}
    primary = PRIMARY if PRIMARY in benchmarks else (benchmarks[0] if benchmarks else None)
    r, ann = [w["port"] for w in ws], math.sqrt(365 / h)
    m, sd, down = sum(r) / len(r), _sd(r), _sd([min(x, 0.0) for x in r], zero_mean=True)
    eq = peak = 1.0
    mdd = 0.0
    for x in r:
        eq *= 1 + x
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    alpha = {b: round(sum(a) / len(a), 6) for b in benchmarks if (a := [w["alpha"][b] for w in ws if b in w["alpha"]])}
    wins = [int(w["alpha"].get(primary, w["port"]) > 0) for w in ws]
    return {"n": len(r), "mean_return": round(m, 6), "alpha_vs": alpha, "win_rate": round(sum(wins) / len(wins), 4),
            "sharpe": round(m / sd * ann, 4) if sd else None, "sortino": round(m / down * ann, 4) if down else None, "max_drawdown": round(mdd, 6)}


def _turnover(books: list[tuple[date, list[str]]]) -> float | None:
    steps = [len(set(b) - set(a)) / len(b) for (_, a), (_, b) in zip(books, books[1:]) if b]
    return round(sum(steps) / len(steps), 4) if steps else None


def _avg_ranks(vals: Sequence[float]) -> list[float]:
    n = len(vals)
    order = sorted(range(n), key=lambda i: vals[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        while j < n and vals[order[j]] == vals[order[i]]:
            j += 1
        avg = (i + j - 1) / 2.0 + 1.0
        for k in range(i, j):
            ranks[order[k]] = avg
        i = j
    return ranks


def _spearman_ic(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 2 or len(xs) != len(ys): return None
    rx, ry = _avg_ranks(xs), _avg_ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    dx, dy = [a - mx for a in rx], [b - my for b in ry]
    den = math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))
    return sum(a * b for a, b in zip(dx, dy)) / den if den > 0 else None


def staggered_max_drawdown(windows: Sequence[Mapping[str, Any]], horizon_days: int, rebalance_step_days: int = 30, *, as_of: date | None = None) -> float | None:
    """Active sleeve portfolio MaxDD in [-1.0, 0.0] averaging K = max(1, ceil(horizon_days / rebalance_step_days)) overlapping sleeves."""
    h = max(1, int(horizon_days))
    step = max(1, int(rebalance_step_days))
    sleeves: list[tuple[date, date, float]] = []
    for idx, w in enumerate(windows):
        ret = cp.finite_float(w.get("port"))
        if ret is None: continue
        rb = _d(w.get("rebalance")) or (date(2000, 1, 1) + timedelta(days=idx * step))
        ex = _d(w.get("exit_day")) or (rb + timedelta(days=h))
        if as_of is not None and ex > as_of: continue
        if ex > rb: sleeves.append((rb, ex, ret))
    if not sleeves: return None
    sleeves.sort(key=lambda t: (t[0], t[1]))
    pts = sorted({d for rb, ex, _ in sleeves for d in (rb, ex)})
    eq = peak = 1.0
    mdd = 0.0
    for d0, d1 in zip(pts, pts[1:]):
        dt = (d1 - d0).days
        if dt <= 0: continue
        act = []
        for rb, ex, r in sleeves:
            if rb <= d0 and d1 <= ex:
                dur = (ex - rb).days
                act.append((max(1.0 + r, 0.0) ** (dt / dur) - 1.0) if 1.0 + r > 0 else (-dt / dur))
        if not act: continue
        eq = max(0.0, eq * (1.0 + sum(act) / len(act)))
        peak = max(peak, eq)
        if peak > 0: mdd = min(mdd, eq / peak - 1.0)
    return round(max(-1.0, min(0.0, mdd)), 6)


def newey_west_sharpe(returns: Sequence[float], lag: int, ann_factor: float) -> dict[str, float | None]:
    """Bartlett-kernel Newey-West HAC Sharpe, conservative SE max(se_iid, se_nw), and effective sample size n_eff."""
    xs = [float(x) for x in returns if cp.finite_float(x) is not None]
    n = len(xs)
    if n < 2 or cp.pos_float(ann_factor) is None:
        return {"sharpe_hac": None, "se_hac": None, "se_iid": None, "n_eff": float(n)}
    L = min(max(0, int(lag)), n - 1)
    mean = sum(xs) / n
    devs = [x - mean for x in xs]
    gamma = [sum(devs[t] * devs[t - l] for t in range(l, n)) / n for l in range(L + 1)]
    g0 = gamma[0]
    se_iid = math.sqrt((sum(d * d for d in devs) / (n - 1)) / n)
    v_nw = g0 + 2.0 * sum((1.0 - l / (L + 1.0)) * gamma[l] for l in range(1, L + 1))
    se_hac = max(se_iid, math.sqrt(max(v_nw, 1e-12) / n))
    if g0 <= 0:
        return {"sharpe_hac": None, "se_hac": round(se_hac, 6), "se_iid": round(se_iid, 6), "n_eff": float(n)}
    rho_sum = sum((1.0 - l / (L + 1.0)) * max(0.0, gamma[l] / g0) for l in range(1, L + 1))
    n_eff = min(float(n), n / (1.0 + 2.0 * rho_sum))
    sharpe_hac = (mean / (se_hac * math.sqrt(n))) * float(ann_factor)
    return {"sharpe_hac": round(sharpe_hac, 4), "se_hac": round(se_hac, 6), "se_iid": round(se_iid, 6), "n_eff": round(n_eff, 4)}


def deflated_sharpe_ratio(sharpe_hat: float, n_eff: float, skew: float, kurt: float, n_trials: int = 6) -> float:
    """Bailey-Lopez de Prado (2014) Deflated Sharpe Ratio in [0.0, 1.0] via error function."""
    if any(cp.finite_float(v) is None for v in (sharpe_hat, n_eff, skew, kurt)) or n_eff < 2.0 or n_trials < 1:
        return 0.0
    sr = float(sharpe_hat)
    if n_trials <= 1:
        sr0 = 0.0
    else:
        emc, nd = 0.5772156649015329, NormalDist()
        sr0 = ((1.0 - emc) * nd.inv_cdf(1.0 - 1.0 / n_trials) + emc * nd.inv_cdf(1.0 - 1.0 / (n_trials * math.e))) / math.sqrt(max(float(n_eff) - 1.0, 1.0))
    denom_sq = max(1e-12, 1.0 - float(skew) * sr + ((float(kurt) - 1.0) / 4.0) * (sr * sr))
    z = (sr - sr0) * math.sqrt(float(n_eff) - 1.0) / math.sqrt(denom_sq)
    return round(max(0.0, min(1.0, 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))))), 6)


def top_bottom_decile_spread(signals: Iterable[dict[str, Any]], prices: dict[str, Any], rebalances: Iterable[Any], horizon_days: int,
                             as_of: date | None = None, *, delistings: dict[str, Any] | None = None,
                             actions: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, float | int | None]:
    """Mean Top-Decile minus Bottom-Decile net return spread and average Spearman RankIC across PIT rebalances with exit_day <= as_of."""
    sig_list = list(signals)
    spreads, ics = [], []
    for rb in sorted(d for d in map(_d, rebalances) if d and (as_of is None or d <= as_of)):
        exit_day = rb + timedelta(days=int(horizon_days))
        if as_of is not None and exit_day > as_of: continue
        vis, _ = pit_visible(sig_list, rb)
        items = []
        for sym, row in vis.items():
            ret = position_return(sym, rb, exit_day, prices, market=row.get("market"), delistings=delistings, actions=actions)
            if ret is not None and (sc_v := _score(row)) is not None:
                items.append((sc_v, sym, ret))
        if len(items) < 2: continue
        items.sort(key=lambda t: (-t[0], t[1]))
        k = max(1, len(items) // 10)
        spreads.append(sum(r for _, _, r in items[:k]) / k - sum(r for _, _, r in items[-k:]) / k)
        if (ic := _spearman_ic([t[0] for t in items], [t[2] for t in items])) is not None:
            ics.append(ic)
    return {"spread_1_10": round(sum(spreads) / len(spreads), 6) if spreads else None,
            "rank_ic": round(sum(ics) / len(ics), 4) if ics else None, "n_rebalances": len(spreads)}


def calibrate_kelly_v5(raw_kelly: float, oos_stats: Mapping[str, Any] | None, regime: str = "POSITIVE_CASHFLOW", vetoes: Sequence[str] = ()) -> float:
    """Safe fractional-Kelly calibration gated by OOS effective N_eff, DSR, valuation regime, and Tier-1 vetoes."""
    rk = cp.finite_float(raw_kelly)
    if regime == "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR" or any(True for _ in (vetoes or ())) or rk is None or rk <= 0:
        return 0.0
    stats = oos_stats or {}
    n_eff = cp.finite_float(stats.get("n_eff")) or 0.0
    dsr = cp.finite_float(stats.get("dsr")) or 0.0
    if n_eff < 12 or dsr <= 0.50:
        return min(0.02, round(0.25 * rk * (0.50 if n_eff < 12 else 0.25), 4))
    return min(0.15, round(0.25 * rk * min(1.0, dsr), 4))


def _moments(xs: Sequence[float]) -> tuple[float, float]:
    n = len(xs)
    if n < 4: return 0.0, 3.0
    m = sum(xs) / n
    m2 = sum((x - m) ** 2 for x in xs) / n
    if m2 <= 0: return 0.0, 3.0
    m3 = sum((x - m) ** 3 for x in xs) / n
    m4 = sum((x - m) ** 4 for x in xs) / n
    return m3 / (m2 ** 1.5), m4 / (m2 ** 2)


def _hac_calibration_for(h: int, ws: list[dict[str, Any]], signals: list[dict[str, Any]], prices: dict[str, Any],
                         rbs_used: list[date], pending: int, as_of: date | None,
                         delistings: dict[str, Any] | None, actions: dict[str, list[dict[str, Any]]] | None) -> dict[str, Any]:
    if not ws:
        return {"n": 0, "n_eff": 0.0, "sharpe_hac": None, "se_hac": None, "se_iid": None, "dsr": 0.0,
                "staggered_max_drawdown": None, "spread_1_10": None, "rank_ic": None,
                "calibration_status": "INSUFFICIENT_OOS_HISTORY", "pending_windows_withheld": pending}
    rb_days = sorted({_d(w["rebalance"]) for w in ws if _d(w.get("rebalance"))})
    gaps = [(b - a).days for a, b in zip(rb_days, rb_days[1:]) if (b - a).days > 0]
    step = sorted(gaps)[len(gaps) // 2] if gaps else 30
    lag = max(0, math.ceil(h / max(1, step)) - 1)
    rets, ann = [w["port"] for w in ws], math.sqrt(365.0 / h)
    nw = newey_west_sharpe(rets, lag=lag, ann_factor=ann)
    skew, kurt = _moments(rets)
    n_eff = nw["n_eff"] or 0.0
    sr_obs = (nw["sharpe_hac"] / ann) if nw["sharpe_hac"] is not None else 0.0
    dsr = round(deflated_sharpe_ratio(sr_obs, n_eff, skew, kurt, n_trials=6), 4) if nw["sharpe_hac"] is not None and n_eff >= 2 else 0.0
    dec = top_bottom_decile_spread(signals, prices, rbs_used, h, as_of=as_of, delistings=delistings, actions=actions)
    status = "INSUFFICIENT_OOS_HISTORY" if n_eff < 12 else ("DSR_UNCONFIRMED" if dsr <= 0.50 else "CALIBRATED")
    return {"n": len(ws), "lag": lag, "step_days": step, **nw, "dsr": dsr,
            "staggered_max_drawdown": staggered_max_drawdown(ws, h, step, as_of=as_of),
            "spread_1_10": dec["spread_1_10"], "rank_ic": dec["rank_ic"],
            "calibration_status": status, "pending_windows_withheld": pending}


def run_pit_backtest(signals: list[dict[str, Any]], prices: dict[str, Any], rebalances: Iterable[Any], *, as_of: date | None = None, top_n: int = 20,
                     horizons: tuple[int, ...] = HORIZONS, benchmarks: tuple[str, ...] = BENCHMARKS, delistings: dict[str, Any] | None = None,
                     actions: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """signals = [{symbol, filed_date, score, market?}]; prices = {SYMBOL | benchmark: [[iso day, close], ...]}. A window whose exit is after
    `as_of` is pending and not scored. Raises ValueError if a pick was filed after its rebalance (cannot happen: guard)."""
    windows: list[dict[str, Any]] = []
    books: list[tuple[date, list[str]]] = []
    pending_by_h: dict[int, int] = {h: 0 for h in horizons}
    rbs_by_h: dict[int, list[date]] = {h: [] for h in horizons}
    withheld = 0
    for rb in sorted(d for d in map(_d, rebalances) if d and (as_of is None or d <= as_of)):
        vis, fut = pit_visible(signals, rb)
        withheld += fut
        picks = sorted(vis.values(), key=lambda s: (-(_score(s) or 0.0), str(s["symbol"])))[:top_n]
        if any(_d(p["filed_date"]) > rb for p in picks): raise ValueError("PIT_VIOLATION")
        books.append((rb, [str(p["symbol"]).upper() for p in picks]))
        for h in horizons:
            exit_day = rb + timedelta(days=h)
            if as_of and exit_day > as_of:
                pending_by_h[h] += 1
                continue
            rbs_by_h[h].append(rb)
            rets = [x for p in picks if (x := position_return(str(p["symbol"]).upper(), rb, exit_day, prices, market=p.get("market"),
                                                             delistings=delistings, actions=actions)) is not None]
            if not rets: continue
            port = sum(rets) / len(rets)
            bench = {b: _bench(prices, b, rb, exit_day) for b in benchmarks}
            windows.append({"rebalance": rb.isoformat(), "horizon": h, "n": len(rets), "port": round(port, 6), "bench": bench,
                            "alpha": {b: round(port - v, 6) for b, v in bench.items() if v is not None}})
    scored_windows = [w for w in windows if as_of is None or (_d(w["rebalance"]) + timedelta(days=int(w["horizon"]))) <= as_of]
    horizons_out, hac_cal = {}, {}
    for h in horizons:
        ws_h = [w for w in scored_windows if w["horizon"] == h]
        horizons_out[str(h)] = _metrics(ws_h, h, tuple(benchmarks))
        hac_cal[str(h)] = _hac_calibration_for(h, ws_h, signals, prices, rbs_by_h[h], pending_by_h[h], as_of, delistings, actions)
    return {**TRACK, "schema": "workbench-pit-backtest-v1", "pit_rule": "filed_date <= rebalance_date", "future_signals_withheld": withheld,
            "slippage_bps": dict(SLIPPAGE_BPS), "benchmarks": list(benchmarks), "turnover": _turnover(books),
            "horizons": horizons_out, "hac_calibration": hac_cal, "windows": scored_windows}


def option_ledger_rows(rec: dict[str, Any], window: str) -> list[dict[str, Any]]:
    """OPEN ledger rows for the CANDIDATE contracts of one recommend_4way_options result (theoretical / rejected ones are never traded).
    The subject is the traded underlying (the US ADR on an ADR route, so expiry settlement uses the ADR close); `listing` keeps the home symbol."""
    out, subject = [], (rec.get("source") or {}).get("underlying") or rec.get("symbol")
    for label, cyc in (rec.get("cycles") or {}).items():
        for rule in ("SELL_CALL", "SELL_PUT", "BUY_CALL", "BUY_PUT"):
            leg = cyc.get(rule) or {}
            if leg.get("status") == "CANDIDATE":
                out.append({"kind": "opt", "id": f"{subject}|{rule}|{cyc.get('expiry')}|{leg['strike']}", "state": "OPEN", "rule": rule,
                            "side": rule.split("_")[0], "type": "C" if rule.endswith("CALL") else "P", "strike": leg["strike"], "bid": leg["bid"], "ask": leg["ask"],
                            "expiry": cyc.get("expiry"), "cycle": label, "window": window, "contracts": leg.get("contracts", 1), "subject": subject,
                            "listing": rec.get("symbol")})
    return out


def settle_rows(rows: list[dict[str, Any]], closes: dict[str, float]) -> list[dict[str, Any]]:
    """SETTLED copies of OPEN option rows whose subject has an expiry close in `closes` ({subject|expiry: close})."""
    return [{**r, "state": "SETTLED", "settle_close": closes[f"{r['subject']}|{r['expiry']}"]} for r in rows
            if r.get("kind") == "opt" and r.get("state") == "OPEN" and f"{r['subject']}|{r['expiry']}" in closes]
