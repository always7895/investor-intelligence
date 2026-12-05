#!/usr/bin/env python3
"""v4.0 Workbench strict point-in-time (PIT) backtester and 4-way option ledger rows (local-only, never sealed)."""
from __future__ import annotations
import bisect, copy, itertools, json, math, operator, sys
from datetime import date, timedelta
from pathlib import Path
from statistics import NormalDist
from typing import Any, Iterable, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp, estimate_scorecard as sc  # noqa: E402

HORIZONS, BENCHMARKS, PRIMARY = (30, 90, 180, 365), ("ACWI", "SPY", "QQQ"), "ACWI"
SLIPPAGE_BPS, PRICE_SLACK_DAYS, TRACK, SEVERE_LOSS = {"US": 20.0, "NONUS": 40.0}, 7, {"track": "WORKBENCH_LOCAL_ONLY", "public_kv": False}, -0.25
settle_option, append_v4_ledger, load_v4_ledger, score_v4_ledger = sc.v4_option_pnl, sc.append_v4_ledger, sc.load_v4_ledger, sc.score_v4_ledger
_d = lambda v: v if isinstance(v, date) else cp.parse_iso_day(v)  # noqa: E731
slippage_bps = lambda symbol, market=None: SLIPPAGE_BPS["US" if (market or ("US" if "." not in str(symbol) else "NONUS")) == "US" else "NONUS"]  # noqa: E731
_score, _canon, _tupled = (lambda s: cp.finite_float(s.get("score"))), (lambda s: json.dumps(s, sort_keys=True, ensure_ascii=True, default=str)), (lambda prices: {k: tuple(tuple(r) if type(r) is list else r for r in v) if type(v) is list else v for k, v in prices.items()})  # _tupled: tuple rows are indexed without per-row copies; caller lists stay untouched

_IDX: dict[int, tuple[Any, list[date], list[float]]] = {}; _IDX_ROWS, _MAX_IDX_ROWS = [0], 5_000_000  # id(series) -> (snapshot with copied rows, sorted unique days, first valid close per day); FIFO past 16,384 series or 5M cached rows, so dead snapshots cannot grow memory without bound

def _index(series: Any) -> tuple[list[date], list[float]]:
    # C-speed == against the snapshot sees appends, row/cell edits and reorders, so a mutated or recycled-id series is re-indexed, never served stale.
    # shortcut: == misses an equal-valued cross-type swap (1.0 -> True/Decimal) and ndarray rows would raise; snapshot value types if such feeds appear.
    view = (*series, *series.values()) if isinstance(series, dict) else series if type(series) in (list, tuple) else None
    if view is not None and (hit := _IDX.get(id(series))) and hit[0] == view: return hit[1], hit[2]
    rows = series.items() if isinstance(series, dict) else series or ()
    try: ok = view is not None and set(map(len, rows)) == {2} and all(ds := list(map(cp._DAY_CACHE.get, map(operator.itemgetter(0), rows)))) and set(map(type, cs := list(map(operator.itemgetter(1), rows)))) == {float} and min(cs) > 0.0 and math.isfinite(sum(cs))
    except Exception: ok = False  # C-speed build only for pair rows of memoized ISO days and finite positive floats; anything else takes the reference loop
    if ok and ds[0] > ds[-1]: ds.reverse(); cs.reverse()  # newest-first feeds (pit_store.prices_asof) index without a sort
    if not (ok and all(map(operator.lt, ds, ds[1:]))):
        first: dict[date, float] = {}
        for d, c in rows:
            if (dd := _d(d)) and (cc := cp.pos_float(c)) and dd not in first: first[dd] = cc  # first valid row wins a duplicate day, as the old scan did
        ds = sorted(first); cs = [first[d] for d in ds]
    if view is not None:
        while len(_IDX) >= 16384 or (_IDX and _IDX_ROWS[0] + len(ds) > _MAX_IDX_ROWS): _IDX_ROWS[0] -= len(_IDX.pop(next(iter(_IDX)))[1])  # evict the oldest series only: past 512 the old clear() rebuilt on every rotating lookup (G9, 3.4x slower)
        _IDX_ROWS[0] = (_IDX_ROWS[0] if _IDX else 0) + len(ds) - len((_IDX.pop(id(series), None) or (0, ()))[1]); _IDX[id(series)] = (view if isinstance(series, dict) else type(series)([r[:] if type(r) is list else r if type(r) is tuple else copy.copy(r) for r in series]), ds, cs)
    return ds, cs

def _latest_close(series: Any, hi: date, lo: date | None = None) -> tuple[date, float] | None:
    ds, cs = _index(series); i = bisect.bisect_right(ds, hi) - 1
    return (ds[i], cs[i]) if i >= 0 and (lo is None or ds[i] > lo) else None

price_at = lambda series, day, slack=PRICE_SLACK_DAYS: b[1] if (b := _latest_close(series, day)) and (day - b[0]).days <= slack else None  # noqa: E731
_last_close_in = lambda series, start, end: b[1] if (b := _latest_close(series, end, start)) else None  # noqa: E731

def pit_visible(signals: Iterable[dict[str, Any]], rebalance: date) -> tuple[dict[str, dict[str, Any]], int]:
    keep: dict[str, dict[str, Any]] = {}; future = 0
    for s in signals:
        if _score(s) is None: continue
        if (f := _d(s.get("filed_date"))) is None or f > rebalance: future += 1; continue
        if (k := str(s["symbol"]).upper()) not in keep or (f, _score(s), _canon(s)) > (_d(keep[k]["filed_date"]), _score(keep[k]), _canon(keep[k])): keep[k] = s
    return keep, future

def position_return(symbol: str, entry_day: date, exit_day: date, prices: dict[str, Any], *, market: str | None = None, delistings: dict[str, Any] | None = None, actions: dict[str, list[dict[str, Any]]] | None = None) -> float | None:
    series = prices.get(symbol) or []
    if (entry := price_at(series, entry_day)) is None: return None
    dl, end = (delistings or {}).get(symbol), exit_day; dd = _d(dl.get("date")) if dl else None
    if dd and dd <= entry_day: return None
    if dd and dd <= exit_day:
        last, end, dlr = price_at(series, dd, slack=30) or _last_close_in(series, entry_day, dd), dd, cp.finite_float(dl.get("return"))
        stock_gross = (last / entry) * (1 + (dlr if dlr is not None else 0.0)) if last else 1 + (dlr if dlr is not None else -1.0)
    else:
        if (ex := price_at(series, exit_day)) is None: return None
        stock_gross = ex / entry
    sf_prod, cash_sum = 1.0, 0.0
    for a in sorted((actions or {}).get(symbol, ()), key=lambda x: (_d(x.get("date")) or date.min, _canon(x))):
        if (ad := _d(a.get("date"))) and entry_day < ad <= end: sf_prod *= cp.pos_float(a.get("split_factor", 1.0)) or 1.0; cash_sum += cp.finite_float(a.get("cash", 0.0)) or 0.0
    s = slippage_bps(symbol, market) / 1e4
    return max(stock_gross * sf_prod + cash_sum / entry, 0.0) * (1 - s) / (1 + s) - 1

_bench = lambda prices, b, start, end: s1 / s0 - 1 if (s0 := price_at(prices.get(b) or [], start)) and (s1 := price_at(prices.get(b) or [], end)) else None  # noqa: E731
def _sd(xs: list[float], *, zero_mean: bool = False) -> float | None:
    if len(xs) < 2: return None
    m = 0.0 if zero_mean else sum(xs) / len(xs)
    return math.sqrt(v) if (v := sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) > 0 else None

def _metrics(ws: list[dict[str, Any]], h: int, benchmarks: tuple[str, ...] = BENCHMARKS) -> dict[str, Any]:
    if not ws: return {"n": 0}
    primary, r, ann = (PRIMARY if PRIMARY in benchmarks else (benchmarks[0] if benchmarks else None)), [w["port"] for w in ws], math.sqrt(365 / h)
    m, sd, down, eq, peak, mdd = sum(r) / len(r), _sd(r), _sd([min(x, 0.0) for x in r], zero_mean=True), 1.0, 1.0, 0.0
    for x in r: eq *= 1 + x; peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
    alpha = {b: round(sum(a) / len(a), 6) for b in benchmarks if (a := [w["alpha"][b] for w in ws if b in w["alpha"]])}
    wins = [int(w["alpha"].get(primary, w["port"]) > 0) for w in ws]
    return {"n": len(r), "mean_return": round(m, 6), "alpha_vs": alpha, "win_rate": round(sum(wins) / len(wins), 4), "sharpe": round(m / sd * ann, 4) if sd else None, "sortino": round(m / down * ann, 4) if down else None, "max_drawdown": round(mdd, 6)}

def _turnover(books: list[tuple[date, list[str]]]) -> float | None:
    steps = [len(set(b) - set(a)) / len(b) for (_, a), (_, b) in zip(books, books[1:]) if b]
    return round(sum(steps) / len(steps), 4) if steps else None

def _avg_ranks(vals: Sequence[float]) -> list[float]:
    ranks, i = [0.0] * len(vals), 0
    for _, grp in itertools.groupby(sorted(range(len(vals)), key=vals.__getitem__), key=vals.__getitem__):
        for k in (g := list(grp)): ranks[k] = i + (len(g) + 1) / 2.0  # ties share the average 1-based rank
        i += len(g)
    return ranks

def _spearman_ic(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 2 or len(xs) != len(ys): return None
    rx, ry = _avg_ranks(xs), _avg_ranks(ys); mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    dx, dy = [a - mx for a in rx], [b - my for b in ry]
    return sum(a * b for a, b in zip(dx, dy)) / den if (den := math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))) > 0 else None

def staggered_max_drawdown(windows: Sequence[Mapping[str, Any]], horizon_days: int, rebalance_step_days: int = 30, *, as_of: date | None = None) -> float | None:
    h, step, sleeves = max(1, int(horizon_days)), max(1, int(rebalance_step_days)), []
    for idx, w in enumerate(windows):
        if (ret := cp.finite_float(w.get("port"))) is None: continue
        rb = _d(w.get("rebalance")) or (date(2000, 1, 1) + timedelta(days=idx * step)); ex = _d(w.get("exit_day")) or (rb + timedelta(days=h))
        if (as_of is None or ex <= as_of) and ex > rb: sleeves.append((rb, ex, ret))
    if not sleeves: return None
    sleeves.sort(key=lambda t: (t[0], t[1])); pts, eq, peak, mdd = sorted({d for rb, ex, _ in sleeves for d in (rb, ex)}), 1.0, 1.0, 0.0
    for d0, d1 in zip(pts, pts[1:]):
        if (dt := (d1 - d0).days) <= 0: continue
        act = [(max(1.0 + r, 0.0) ** (dt / (dur := (ex - rb).days)) - 1.0) if 1.0 + r > 0 else (-dt / dur) for rb, ex, r in sleeves if rb <= d0 and d1 <= ex]
        if act: eq = max(0.0, eq * (1.0 + sum(act) / len(act))); peak = max(peak, eq); mdd = min(mdd, eq / peak - 1.0) if peak > 0 else mdd
    return round(max(-1.0, min(0.0, mdd)), 6)

def newey_west_sharpe(returns: Sequence[float], lag: int, ann_factor: float) -> dict[str, float | None]:
    xs = [float(x) for x in returns if cp.finite_float(x) is not None]; n = len(xs)
    if n < 2 or cp.pos_float(ann_factor) is None: return {"sharpe_hac": None, "se_hac": None, "se_iid": None, "n_eff": float(n)}
    L, mean = min(max(0, int(lag)), n - 1), sum(xs) / n; devs = [x - mean for x in xs]
    gamma = [sum(devs[t] * devs[t - l] for t in range(l, n)) / n for l in range(L + 1)]; g0 = gamma[0]
    se_iid = math.sqrt((sum(d * d for d in devs) / (n - 1)) / n)
    se_hac = max(se_iid, math.sqrt(max(g0 + 2.0 * sum((1.0 - l / (L + 1.0)) * gamma[l] for l in range(1, L + 1)), 1e-12) / n))
    if g0 <= 0: return {"sharpe_hac": None, "se_hac": round(se_hac, 6), "se_iid": round(se_iid, 6), "n_eff": float(n)}
    n_eff = min(float(n), n / (1.0 + 2.0 * sum((1.0 - l / (L + 1.0)) * max(0.0, gamma[l] / g0) for l in range(1, L + 1))))
    return {"sharpe_hac": round((mean / (se_hac * math.sqrt(n))) * float(ann_factor), 4), "se_hac": round(se_hac, 6), "se_iid": round(se_iid, 6), "n_eff": round(n_eff, 4)}

def deflated_sharpe_ratio(sharpe_hat: float, n_eff: float, skew: float, kurt: float, n_trials: int = 6) -> float:
    if any(cp.finite_float(v) is None for v in (sharpe_hat, n_eff, skew, kurt)) or n_eff < 2.0 or n_trials < 1: return 0.0
    sr, emc, nd = float(sharpe_hat), 0.5772156649015329, NormalDist()
    sr0 = 0.0 if n_trials <= 1 else ((1.0 - emc) * nd.inv_cdf(1.0 - 1.0 / n_trials) + emc * nd.inv_cdf(1.0 - 1.0 / (n_trials * math.e))) / math.sqrt(max(float(n_eff) - 1.0, 1.0))
    z = (sr - sr0) * math.sqrt(float(n_eff) - 1.0) / math.sqrt(max(1e-12, 1.0 - float(skew) * sr + ((float(kurt) - 1.0) / 4.0) * (sr * sr)))
    return round(max(0.0, min(1.0, 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))))), 6)

def top_bottom_decile_spread(signals: Iterable[dict[str, Any]], prices: dict[str, Any], rebalances: Iterable[Any], horizon_days: int, as_of: date | None = None, *, delistings: dict[str, Any] | None = None, actions: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, float | int | None]:
    sig_list, spreads, ics = list(signals), [], []
    for rb in sorted(d for d in map(_d, rebalances) if d and (as_of is None or d <= as_of)):
        exit_day = rb + timedelta(days=int(horizon_days))
        if as_of is not None and exit_day > as_of: continue
        items = [(sc_v, sym, ret) for sym, row in pit_visible(sig_list, rb)[0].items() if (ret := position_return(sym, rb, exit_day, prices, market=row.get("market"), delistings=delistings, actions=actions)) is not None and (sc_v := _score(row)) is not None]
        if len(items) < 2: continue
        items.sort(key=lambda t: (-t[0], t[1])); k = max(1, len(items) // 10)
        spreads.append(sum(r for _, _, r in items[:k]) / k - sum(r for _, _, r in items[-k:]) / k)
        if (ic := _spearman_ic([t[0] for t in items], [t[2] for t in items])) is not None: ics.append(ic)
    return {"spread_1_10": round(sum(spreads) / len(spreads), 6) if spreads else None, "rank_ic": round(sum(ics) / len(ics), 4) if ics else None, "n_rebalances": len(spreads)}

def calibrate_kelly_v5(raw_kelly: float, oos_stats: Mapping[str, Any] | None, regime: str = "POSITIVE_CASHFLOW", vetoes: Sequence[str] = ()) -> float:
    rk = cp.finite_float(raw_kelly)
    if regime not in ("POSITIVE_CASHFLOW", "IMPLIED_EXPECTATION_ONLY") or any(True for _ in (vetoes or ())) or rk is None or rk <= 0: return 0.0
    stats = oos_stats or {}; n_eff, dsr = cp.finite_float(stats.get("n_eff")) or 0.0, cp.finite_float(stats.get("dsr")) or 0.0
    if n_eff < 12 or dsr <= 0.50: return min(0.02, round(0.25 * rk * (0.50 if n_eff < 12 else 0.25), 4))
    return min(0.05 if regime == "IMPLIED_EXPECTATION_ONLY" else 0.15, round(0.25 * rk * min(1.0, dsr), 4))

def _moments(xs: Sequence[float]) -> tuple[float, float]:
    if (n := len(xs)) < 4: return 0.0, 3.0
    m = sum(xs) / n; m2 = sum((x - m) ** 2 for x in xs) / n
    return (sum((x - m) ** 3 for x in xs) / n / (m2 ** 1.5), sum((x - m) ** 4 for x in xs) / n / (m2 ** 2)) if m2 > 0 else (0.0, 3.0)

def _hac_calibration_for(h: int, ws: list[dict[str, Any]], signals: list[dict[str, Any]], prices: dict[str, Any], rbs_used: list[date], pending: int, as_of: date | None, delistings: dict[str, Any] | None, actions: dict[str, list[dict[str, Any]]] | None, n_trials: int = 6) -> dict[str, Any]:
    if not ws: return {"n": 0, "n_eff": 0.0, "sharpe_hac": None, "se_hac": None, "se_iid": None, "dsr": 0.0, "staggered_max_drawdown": None, "spread_1_10": None, "rank_ic": None, "calibration_status": "INSUFFICIENT_OOS_HISTORY", "pending_windows_withheld": pending}
    rb_days = sorted({_d(w["rebalance"]) for w in ws if _d(w.get("rebalance"))}); gaps = [(b - a).days for a, b in zip(rb_days, rb_days[1:]) if (b - a).days > 0]
    step, rets, ann = (sorted(gaps)[len(gaps) // 2] if gaps else 30), [w["port"] for w in ws], math.sqrt(365.0 / h)
    lag = max(0, math.ceil(h / max(1, step)) - 1); nw = newey_west_sharpe(rets, lag=lag, ann_factor=ann)
    skew, kurt = _moments(rets); n_eff = nw["n_eff"] or 0.0
    dsr = round(deflated_sharpe_ratio(nw["sharpe_hac"] / ann, n_eff, skew, kurt, n_trials=n_trials), 4) if nw["sharpe_hac"] is not None and n_eff >= 2 else 0.0
    dec = top_bottom_decile_spread(signals, prices, rbs_used, h, as_of=as_of, delistings=delistings, actions=actions)
    return {"n": len(ws), "lag": lag, "step_days": step, **nw, "dsr": dsr, "staggered_max_drawdown": staggered_max_drawdown(ws, h, step, as_of=as_of), "spread_1_10": dec["spread_1_10"], "rank_ic": dec["rank_ic"], "calibration_status": "INSUFFICIENT_OOS_HISTORY" if n_eff < 12 else ("DSR_UNCONFIRMED" if dsr <= 0.50 else "CALIBRATED"), "pending_windows_withheld": pending}

def run_pit_backtest(signals: list[dict[str, Any]], prices: dict[str, Any], rebalances: Iterable[Any], *, as_of: date | None = None, top_n: int = 20, horizons: tuple[int, ...] = HORIZONS, benchmarks: tuple[str, ...] = BENCHMARKS, delistings: dict[str, Any] | None = None, actions: dict[str, list[dict[str, Any]]] | None = None, n_trials: int = 6) -> dict[str, Any]:
    windows, books, pending_by_h, rbs_by_h, withheld, prices = [], [], {h: 0 for h in horizons}, {h: [] for h in horizons}, 0, _tupled(prices)
    for rb in sorted(d for d in map(_d, rebalances) if d and (as_of is None or d <= as_of)):
        vis, fut = pit_visible(signals, rb); withheld += fut
        picks = sorted(vis.values(), key=lambda s: (-(_score(s) or 0.0), str(s["symbol"])))[:top_n]
        if any(_d(p["filed_date"]) > rb for p in picks): raise ValueError("PIT_VIOLATION")
        books.append((rb, [str(p["symbol"]).upper() for p in picks]))
        for h in horizons:
            exit_day = rb + timedelta(days=h)
            if as_of and exit_day > as_of: pending_by_h[h] += 1; continue
            rbs_by_h[h].append(rb)
            if not (rets := [x for p in picks if (x := position_return(str(p["symbol"]).upper(), rb, exit_day, prices, market=p.get("market"), delistings=delistings, actions=actions)) is not None]): continue
            port, bench = sum(rets) / len(rets), {b: _bench(prices, b, rb, exit_day) for b in benchmarks}
            windows.append({"rebalance": rb.isoformat(), "horizon": h, "n": len(rets), "n_severe": sum(x < SEVERE_LOSS for x in rets), "port": round(port, 6), "bench": bench, "alpha": {b: round(port - v, 6) for b, v in bench.items() if v is not None}})
    scored_windows = [w for w in windows if as_of is None or (_d(w["rebalance"]) + timedelta(days=int(w["horizon"]))) <= as_of]
    horizons_out = {str(h): _metrics([w for w in scored_windows if w["horizon"] == h], h, tuple(benchmarks)) for h in horizons}
    hac_cal = {str(h): _hac_calibration_for(h, [w for w in scored_windows if w["horizon"] == h], signals, prices, rbs_by_h[h], pending_by_h[h], as_of, delistings, actions, n_trials) for h in horizons}
    return {**TRACK, "schema": "workbench-pit-backtest-v1", "pit_rule": "filed_date <= rebalance_date", "future_signals_withheld": withheld, "slippage_bps": dict(SLIPPAGE_BPS), "benchmarks": list(benchmarks), "turnover": _turnover(books), "horizons": horizons_out, "hac_calibration": hac_cal, "windows": scored_windows}

def run_ablation_study(variants: Mapping[str, Iterable[dict[str, Any]]], prices: dict[str, Any], *, rebalance_dates: Iterable[Any] | None = None, as_of: date | None = None, benchmarks: tuple[str, ...] = BENCHMARKS, actions: dict[str, list[dict[str, Any]]] | None = None, delistings: dict[str, Any] | None = None, top_n: int = 20, horizon: int = 90, n_trials: int | None = None) -> dict[str, Any]:
    """PIT factor/rule ablation: baseline ("baseline" key, else the first) vs every variant via run_pit_backtest on one shared schedule with identical benchmarks, slippage, delistings and actions; DSR deflates by n_trials >= len(variants)."""
    sigs, h, prices = {str(k): list(v) for k, v in variants.items()}, int(horizon), _tupled(prices)  # one tuple copy shared by every variant, so the price index stays hot
    if not sigs: raise ValueError("ABLATION_NO_VARIANTS")
    base, trials = ("baseline" if "baseline" in sigs else next(iter(sigs))), max(int(n_trials or 6), len(sigs))
    if rebalance_dates is None and (fd := [f for s in sigs.values() for x in s if (f := _d(x.get("filed_date")))]) and (ld := [ds[-1] for s in prices.values() if (ds := _index(s)[0])]): rebalance_dates = [min(fd) + timedelta(days=30 * k) for k in range(max(0, (max(ld) - min(fd)).days) // 30 + 1)]  # default: one 30-day grid from the first filing
    run = lambda rbs: {k: run_pit_backtest(s, prices, rbs, as_of=as_of, top_n=top_n, horizons=(h,), benchmarks=tuple(benchmarks), delistings=delistings, actions=actions, n_trials=trials) for k, s in sigs.items()}  # noqa: E731
    runs = run(sorted({d for d in map(_d, rebalance_dates or ()) if d}))
    common = sorted(set.intersection(*({w["rebalance"] for w in r["windows"]} for r in runs.values())))
    if any(len(r["windows"]) != len(common) for r in runs.values()): runs = run(common)  # strict alignment: score only rebalances every variant could price
    rows = {k: {"n": (m := r["horizons"][str(h)])["n"], "mean_return": m.get("mean_return"), "alpha_vs": m.get("alpha_vs", {}), **{f: r["hac_calibration"][str(h)].get(f) for f in ("rank_ic", "sharpe_hac", "dsr", "staggered_max_drawdown")}, "turnover": r["turnover"], "severe_loss_rate": round(sum(w["n_severe"] for w in r["windows"]) / sum(w["n"] for w in r["windows"]), 4) if r["windows"] else None, "future_signals_withheld": r["future_signals_withheld"]} for k, r in runs.items()}
    for v in rows.values(): v["delta_vs_baseline"] = {f: round(v[f] - rows[base][f], 6) if v[f] is not None and rows[base][f] is not None else None for f in ("rank_ic", "sharpe_hac", "staggered_max_drawdown", "severe_loss_rate")}
    return {**TRACK, "schema": "workbench-pit-ablation-v1", "pit_rule": "filed_date <= rebalance_date", "baseline": base, "horizon": h, "top_n": top_n, "n_trials": trials, "rebalances": common, "variants": rows}

def option_ledger_rows(rec: dict[str, Any], window: str) -> list[dict[str, Any]]:
    out, subject = [], (rec.get("source") or {}).get("underlying") or rec.get("symbol")
    for label, cyc in (rec.get("cycles") or {}).items():
        for rule in ("SELL_CALL", "SELL_PUT", "BUY_CALL", "BUY_PUT"):
            if (leg := cyc.get(rule) or {}).get("status") == "CANDIDATE":
                out.append({"kind": "opt", "id": f"{subject}|{rule}|{cyc.get('expiry')}|{leg['strike']}", "state": "OPEN", "rule": rule, "side": rule.split("_")[0], "type": "C" if rule.endswith("CALL") else "P", "strike": leg["strike"], "bid": leg["bid"], "ask": leg["ask"], "expiry": cyc.get("expiry"), "cycle": label, "window": window, "contracts": leg.get("contracts", 1), "subject": subject, "listing": rec.get("symbol")})
    return out

settle_rows = lambda rows, closes: [{**r, "state": "SETTLED", "settle_close": closes[f"{r['subject']}|{r['expiry']}"]} for r in rows if r.get("kind") == "opt" and r.get("state") == "OPEN" and f"{r['subject']}|{r['expiry']}" in closes]  # noqa: E731
