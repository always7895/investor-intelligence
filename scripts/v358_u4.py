#!/usr/bin/env python3
"""v3.5.8 U4 (owner rule: every displayed field is a number, or a labelled substitute number with its method; a reason text alone is a failure).

Seal-time helpers, read only (no network, never raise per name). Everything here is ADDITIVE: a card without these keys renders as before.
- hv_blocks: the HV30 of every ticker (daily closes of the local bars, else the T05 row's hv30, else 26 weekly closes) with its spot, for the option
  substitute (a 7-day and a 30-day +-1 sigma range, labelled 歷史波動推估、非期權報價).
- the revenue-YoY / margin / prepayment / valuation substitutes are in the sections below.
"""
from __future__ import annotations

import json
import math
import statistics
from datetime import date
from pathlib import Path
from typing import Any

HV_DAYS = 21          # 21 trading days = the 30 calendar days of an HV30
HV_WEEKS = 26         # fallback: 26 weekly log returns when no daily bars exist for the name
WEEKLY_HORIZON, MONTHLY_HORIZON = 7, 30   # calendar days of the 7-day and 30-day +-1 sigma ranges


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 else None


def hv_from_closes(closes: list[float], per_year: int, n: int) -> float | None:
    """Annualised sample standard deviation of the last n log returns, in percent (one decimal); None without n + 1 positive closes."""
    xs = [c for c in (_num(c) for c in closes[-(n + 1):])]
    if len(xs) < n + 1 or any(x is None for x in xs):
        return None
    r = [math.log(b / a) for a, b in zip(xs, xs[1:])]
    return round(statistics.stdev(r) * math.sqrt(per_year) * 100, 1)


def daily_closes(root: Path, symbol: str, *, cache: dict[str, list[Any]] | None = None) -> list[float]:
    """Adjusted daily closes of the local universe_prices bars (oldest first), [] when the name has no file. Row = [yyyymmdd, adjusted close, close, volume]."""
    up_s = symbol.upper()
    if cache is not None and up_s in cache:
        return [r[1] for r in cache[up_s] if isinstance(r, list) and len(r) >= 2]
    try:
        rows = json.loads((Path(root) / "data/cache/universe_prices/bars" / f"{up_s}.json").read_text(encoding="utf-8"))
        if cache is not None and isinstance(rows, list):
            cache[up_s] = rows
        return [r[1] for r in rows if isinstance(r, list) and len(r) >= 2]
    except (OSError, ValueError, TypeError):
        return []


def hv_blocks(root: Path, prices: dict[str, Any] | None, tickers: list[str], *, bars_cache: dict[str, list[Any]] | None = None) -> dict[str, dict[str, Any]]:
    """{TICKER: {"hv": percent, "b": "D" | "W", "p": spot, "c": currency}}: HV30 and the last close the 1-sigma ranges rest on.
    b "D" = 21 daily log returns (bars file, else the T05 row's hv30), "W" = 26 weekly log returns of the sealed weekly closes (a name with no daily source). A name with no usable close is absent."""
    out: dict[str, dict[str, Any]] = {}
    syms = (prices or {}).get("symbols") or {}
    for t in (x.upper() for x in tickers):
        try:
            row = syms.get(t) if isinstance(syms.get(t), dict) else {}
            daily = daily_closes(root, t, cache=bars_cache)
            hv = hv_from_closes(daily, 252, HV_DAYS)
            basis = "D"
            spot = _num(daily[-1]) if daily else None
            if hv is None and _num(row.get("hv30")):
                hv = round(float(row["hv30"]), 1)
            if hv is None:
                hv = hv_from_closes([c for _, c in row.get("closes_w") or []], 52, HV_WEEKS)
                basis = "W"
            if hv is None:
                continue
            if row.get("price_state") == "QUOTED" and _num(row.get("price")):
                spot = _num(row["price"])
            elif spot is None and row.get("closes_w"):
                spot = _num(row["closes_w"][-1][1])
            ccy = str(row.get("currency") or "USD").upper()
            if spot is not None and len(ccy) == 3:
                out[t] = {"hv": hv, "b": basis, "p": float(f"{spot:.6g}"), "c": ccy}
        except Exception:
            continue
    return out


def hv_cycle(block: dict[str, Any] | None, days: int) -> list[Any] | None:
    """["hv", days, HV30 %, spot, currency, low, high, basis]: spot x exp(-/+ HV x sqrt(days / 365)), the +-1 sigma range of that horizon. None without a block."""
    if not block:
        return None
    move = block["hv"] / 100 * math.sqrt(days / 365)
    p = block["p"]
    return ["hv", days, block["hv"], p, block["c"], float(f"{p * math.exp(-move):.5g}"), float(f"{p * math.exp(move):.5g}"), block["b"]]


# ----------------------------------------------------------------------------------------------------------------- revenue YoY and margins
# Every substitute is [value in percent (days for the DSO), kind, period end]. The kind names the method, the Worker words it (cloud/src/v213/v358-u4.ts).
STALE_MAX_DAYS = 900   # a figure older than this is not shown even as 「截至」


def _d(text: str) -> date:
    return date.fromisoformat(text)


def yoy_pick(fy: list[tuple[str, float]], q: list[tuple[str, float]], today: date) -> list[Any] | None:
    """[percent, kind, period end] of the revenue growth whose period ends last (a tie goes Q, then A, then T):
    Q = latest quarter against the same quarter a year earlier (350-380 days), A = latest fiscal year against the one before (350-380 days apart),
    T = the latest four consecutive quarters against the latest fiscal year (a different window: the Worker says so). None when none of them exists."""
    fy, q = sorted({(e, v) for e, v in fy if v > 0}), sorted({(e, v) for e, v in q if v > 0})
    found: list[list[Any]] = []
    if q:
        last_e, last_v = q[-1]
        prev = next((v for e, v in q if 350 <= (_d(last_e) - _d(e)).days <= 380), None)
        if prev:
            found.append([round((last_v / prev - 1) * 100, 1), "Q", last_e])
    if len(fy) >= 2 and 350 <= (_d(fy[-1][0]) - _d(fy[-2][0])).days <= 380:
        found.append([round((fy[-1][1] / fy[-2][1] - 1) * 100, 1), "A", fy[-1][0]])
    last4 = q[-4:]
    if fy and len(last4) == 4 and all(75 <= (_d(b[0]) - _d(a[0])).days <= 110 for a, b in zip(last4, last4[1:])) and _d(last4[-1][0]) > _d(fy[-1][0]):
        found.append([round((sum(v for _, v in last4) / fy[-1][1] - 1) * 100, 1), "T", last4[-1][0]])
    return max(found, key=lambda g: (g[2], "TAQ".index(g[1]))) if found else None


def tw_yoy(rec: dict[str, Any] | None) -> list[Any] | None:
    """[percent, "M" monthly | "C" cumulative since January, "YYYY-MM"] from the TWSE/TPEx monthly feed cached by the nonsec_fundamentals collector."""
    try:
        month = str(rec["latest_month"])
        for key, kind in (("monthly_yoy", "M"), ("ytd_yoy", "C")):
            if isinstance(rec.get(key), (int, float)) and not isinstance(rec.get(key), bool) and abs(rec[key]) < 100_000:
                return [round(float(rec[key]) * 100, 1), kind, month]   # the feed parser stores the rate as a fraction (0.597 = +59.7 %)
    except (KeyError, TypeError):
        pass
    return None


def _rows(series: dict[str, Any], key: str) -> list[tuple[str, float]]:
    out = []
    for r in (series or {}).get(key) or []:
        try:
            out.append((str(r["asOfDate"]), float(r["reportedValue"]["raw"])))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(out)


def yahoo_u4(series: dict[str, Any], today: date) -> dict[str, Any]:
    """Substitutes of a Yahoo fundamentals-timeseries name: y = revenue growth, d = DSO (receivables over the latest quarter annualised, else over the annual revenue), f = FCF rate from operating cash flow plus capital expenditure."""
    out: dict[str, Any] = {}
    q, a = _rows(series, "quarterlyTotalRevenue"), _rows(series, "annualTotalRevenue")
    got = yoy_pick(a, q, today)
    if got:
        out["y"] = got
    ar = _rows(series, "quarterlyAccountsReceivable")
    if ar and q and (dict(q).get(ar[-1][0]) or 0) > 0:
        out["d"] = [round(ar[-1][1] / (dict(q)[ar[-1][0]] * 4) * 365, 1), "Q", ar[-1][0]]
    elif _rows(series, "annualAccountsReceivable") and a and (dict(a).get(_rows(series, "annualAccountsReceivable")[-1][0]) or 0) > 0:
        end, v = _rows(series, "annualAccountsReceivable")[-1]
        out["d"] = [round(v / dict(a)[end] * 365, 1), "A", end]
    ocf, capex = dict(_rows(series, "quarterlyOperatingCashFlow")), dict(_rows(series, "quarterlyCapitalExpenditure"))
    ends = [e for e, _ in q[-4:]]
    if len(ends) == 4 and all(e in ocf and e in capex for e in ends) and sum(v for e, v in q[-4:]) > 0:
        out["f"] = [round((sum(ocf[e] + capex[e] for e in ends)) / sum(v for _, v in q[-4:]) * 100, 1), "Q", ends[-1]]   # Yahoo carries capital expenditure as a negative number
    if "f" not in out:   # no quarterly cash-flow rows (3110.T, 6976.T): the latest fiscal year's free cash flow over its revenue
        fcf_a = dict(_rows(series, "annualFreeCashFlow"))
        if a and a[-1][0] in fcf_a and a[-1][1] > 0:
            out["f"] = [round(fcf_a[a[-1][0]] / a[-1][1] * 100, 1), "Y", a[-1][0]]
    oi, eq, cash, debt = _rows(series, "quarterlyOperatingIncome"), dict(_rows(series, "quarterlyStockholdersEquity")), dict(_rows(series, "quarterlyCashAndCashEquivalents")), _rows(series, "quarterlyTotalDebt")
    oi_ends = [e for e, _ in oi[-4:]]
    if len(oi_ends) == 4 and oi_ends[-1] in eq and oi_ends[-1] in cash and debt and debt[-1][0] < oi_ends[-1] and (_d(oi_ends[-1]) - _d(debt[-1][0])).days <= 400:   # ROIC with the debt of the newest earlier date (LPK.DE: Yahoo has no debt row for the latest quarter)
        ic = debt[-1][1] + eq[oi_ends[-1]] - cash[oi_ends[-1]]
        if ic > 0:
            out["r"] = [round(sum(v for _, v in oi[-4:]) * (1 - 0.21) / ic * 100, 1), "D", oi_ends[-1]]
    return out


RECEIVABLE_TAGS = (("us-gaap", ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsReceivableNet")), ("ifrs-full", ("CurrentTradeReceivables", "TradeAndOtherCurrentReceivables")))
EXTRA_COST_TAG = "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"   # MP Materials: cost of goods before depreciation, the closest cost line of a filer with no CostOfRevenue
EXTRA_INTEREST = ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestExpenseOperating")


def _tagged(facts: dict[str, Any], tags: tuple[tuple[str, tuple[str, ...]], ...], unit: str, duration: bool) -> list[list[dict[str, Any]]]:
    """Rows of the named extra tags in the shape v351_metrics._cands returns (deduped per period on the newest filing, the tag with the newest period first)."""
    import v351_metrics as m
    out = []
    for tax, names in tags:
        for tag in names:
            got: dict[tuple[str, str], dict[str, Any]] = {}
            for r in ((((facts.get("facts") or {}).get(tax) or {}).get(tag) or {}).get("units") or {}).get(unit) or []:
                if isinstance(r, dict) and r.get("form") in m.FORMS and r.get("end") and isinstance(r.get("val"), (int, float)) and ("start" in r) == duration:
                    k = (r.get("start", ""), r["end"])
                    if k not in got or str(r.get("filed")) >= str(got[k].get("filed")):
                        got[k] = r
            if got:
                out.append(list(got.values()))
    return sorted(out, key=lambda rows: max(r["end"] for r in rows), reverse=True)


def sec_annual(facts: dict[str, Any] | None) -> dict[str, Any] | None:
    """{end, revenue, prior, ccy} of the two newest fiscal years of a filer's revenue rows (350-380 days apart, any taxonomy and unit of v351_metrics), or None. The ladder base of a name no other source gives one (APLD, TSEM)."""
    import v351_metrics as m
    if not facts:
        return None
    best = None
    for rows in m._cands(facts, "rev", True):
        fy = sorted((r["end"], r["val"]) for r in rows if m._fy(r) and r["val"] > 0)
        if len(fy) >= 2 and 350 <= (_d(fy[-1][0]) - _d(fy[-2][0])).days <= 380 and (best is None or fy[-1][0] > best["end"]):
            best = {"end": fy[-1][0], "revenue": fy[-1][1], "prior": fy[-2][1]}
    return {**best, "ccy": m.unit_of(facts)} if best else None


def sec_yoy(facts: dict[str, Any] | None, today: date) -> list[Any] | None:
    """The y substitute of a SEC name alone (yoy_pick over its revenue rows), or None."""
    import v351_metrics as m
    if not facts:
        return None
    rev_c = m._cands(facts, "rev", True)
    rows = rev_c[0] if rev_c else []
    y = yoy_pick([(r["end"], r["val"]) for r in rows if m._fy(r)], [(r["end"], r["val"]) for r in rows if 80 <= (_d(r["end"]) - _d(r["start"])).days <= 100], today)
    return y if y and (today - _d(y[2])).days <= STALE_MAX_DAYS else None


def yoy_alt(facts: dict[str, Any] | None, series: dict[str, Any] | None, tw_rec: dict[str, Any] | None, today: date) -> list[Any] | None:
    """[percent, kind, period end] of the best revenue growth a name has outside the SEC annual pair: the Taiwan monthly feed, else its SEC rows, else its Yahoo series. Feeds the ladder pool (成長潛力) and the reported-YoY fact."""
    return tw_yoy(tw_rec) or sec_yoy(facts, today) or (yahoo_u4(series, today).get("y") if series else None)


def sec_u4(facts: dict[str, Any] | None, mx: dict[str, Any] | None, today: date, *, unit: str | None = None) -> dict[str, Any]:
    """Substitutes of a SEC name from its companyfacts (us-gaap and ifrs-full): y = revenue growth (yoy_pick), n = net margin, g = gross-margin substitute (X cost before depreciation,
    O operating margin, P pretax margin: each only when the real gross margin cell is a reason), r = ROIC substitute (E the pretax profit as EBIT, S operating profit over total assets when the invested capital is not positive),
    f = FCF rate on the latest fiscal year (Y) when no four-quarter capital expenditure exists, d = DSO in days. `mx` = the card's metric cells (v351_metrics.compute): only a missing cell gets a substitute."""
    import v351_metrics as m
    out: dict[str, Any] = {}
    if not facts or not ((facts.get("facts") or {}).get("us-gaap") or (facts.get("facts") or {}).get("ifrs-full")):
        return out
    mx = mx or {}
    unit = unit if unit is not None else m.unit_of(facts)
    rev_c = m._cands(facts, "rev", True, unit=unit)
    rows = rev_c[0] if rev_c else []
    fy = [(r["end"], r["val"]) for r in rows if m._fy(r)]
    qs = [(r["end"], r["val"]) for r in rows if 80 <= (_d(r["end"]) - _d(r["start"])).days <= 100]
    y = yoy_pick(fy, qs, today)
    if y and (today - _d(y[2])).days <= STALE_MAX_DAYS:
        out["y"] = y
    rev_t = next((t for rs in rev_c if (t := m._ttm(rs)) is not None), None)
    if rev_t and rev_t[0] > 0:
        end = rev_t[1]
        near = lambda t: t is not None and abs((_d(t[1]) - _d(end)).days) <= m.TTM_SAME_PERIOD_DAYS   # noqa: E731
        ni = next((t for rs in m._cands(facts, "ni", True, unit=unit) if near(t := m._ttm(rs))), None)
        if ni:
            out["n"] = [round(ni[0] / rev_t[0] * 100, 1), "T", end]
        if "n" not in out:   # no four-quarter net income (APLD: the 10-K carries ProfitLoss, the quarter after it does not): the latest fiscal year's net income over that year's revenue
            fy_rev: dict[str, float] = {}
            for rs in rev_c:
                for r in rs:
                    if m._fy(r) and r["val"] > 0:
                        fy_rev.setdefault(r["end"], r["val"])
            fy_ni = {r["end"]: r["val"] for rs in m._cands(facts, "ni", True, unit=unit) for r in rs if m._fy(r) and r["end"] in fy_rev}
            if fy_ni:
                end = max(fy_ni)
                out["n"] = [round(fy_ni[end] / fy_rev[end] * 100, 1), "A", end]
        gp_ok = isinstance(mx.get("gm"), list)
        if not gp_ok:
            cost = next((t for rs in _tagged(facts, (("us-gaap", (EXTRA_COST_TAG,)),), unit, True) if near(t := m._ttm(rs))), None)
            oi = next((t for rs in m._cands(facts, "oi", True, unit=unit) if near(t := m._ttm(rs))), None)
            pre = next((t for rs in m._cands(facts, "pre", True, unit=unit) if near(t := m._ttm(rs))), None)
            if cost:
                out["g"] = [round((rev_t[0] - cost[0]) / rev_t[0] * 100, 1), "X", end]
            elif oi:
                out["g"] = [round(oi[0] / rev_t[0] * 100, 1), "O", end]
            elif pre:
                out["g"] = [round(pre[0] / rev_t[0] * 100, 1), "P", end]
        if not isinstance(mx.get("roic"), list):
            assets = next(iter(m._cands(facts, "assets", False, unit=unit)), None)
            top = max(assets, key=lambda r: r["end"]) if assets else None
            if top:
                day = top["end"]
                at_u = lambda k: next((r["val"] for rs in m._cands(facts, k, False, unit=unit) for r in rs if r["end"] == day), None)  # noqa: E731
                ttm_u = lambda k: next((t for rs in m._cands(facts, k, True, unit=unit) if (t := m._ttm(rs)) is not None and abs((_d(t[1]) - _d(day)).days) <= m.TTM_ALIGN_DAYS), None)  # noqa: E731
                eq, cash = at_u("eq"), at_u("cash") or 0.0
                lt = at_u("debt_lt")
                debt = (at_u("debt_cur") or 0.0) + lt if lt is not None else (at_u("debt_tot") or 0.0)
                oi = ttm_u("oi")
                pre = ttm_u("pre")
                ic = None if eq is None else debt + eq - cash
                if oi is None and pre is not None and ic and ic > 0:
                    out["r"] = [round(pre[0] * (1 - m.TAX_DEFAULT) / ic * 100, 1), "E", day]   # pretax profit as the EBIT proxy, the default 21 % tax
                elif oi is not None and ic is not None and ic <= 0 and top["val"] > 0:
                    out["r"] = [round(oi[0] * (1 - m.TAX_DEFAULT) / top["val"] * 100, 1), "S", day]
    if not isinstance(mx.get("fm"), list):
        cfo = next(iter(m._cands(facts, "cfo", True, unit=unit)), [])
        capex = next(iter(m._cands(facts, "capex", True, unit=unit)), [])
        cfo_fy = sorted((r for r in cfo if m._fy(r)), key=lambda r: r["end"])
        if cfo_fy:
            cap = next((r for r in capex if m._fy(r) and r["end"] == cfo_fy[-1]["end"]), None)
            rv = next((v for e, v in fy if e == cfo_fy[-1]["end"]), None)
            if cap and rv and rv > 0 and (today - _d(cfo_fy[-1]["end"])).days <= STALE_MAX_DAYS:
                out["f"] = [round((cfo_fy[-1]["val"] - cap["val"]) / rv * 100, 1), "Y", cfo_fy[-1]["end"]]
    if not isinstance(mx.get("pc"), list):
        ar = _tagged(facts, RECEIVABLE_TAGS, unit, False)
        if ar and rev_t and rev_t[0] > 0:
            top = max(ar[0], key=lambda r: r["end"])
            rv = next((t for rs in rev_c if (t := m._ttm(rs, top["end"])) is not None), None)
            if rv and rv[0] > 0 and top["val"] >= 0 and abs((_d(rv[1]) - _d(top["end"])).days) <= 100:
                out["d"] = [round(top["val"] / rv[0] * 365, 1), "T", top["end"]]
    return out


def _num_cell(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def add_yahoo_caps(quotes: dict[str, dict[str, Any]] | None, prices: dict[str, Any] | None, fund: dict[str, Any] | None) -> dict[str, dict[str, Any]] | None:
    """A quoted name with no market cap (no SEC share count: the non-US names) gets price in USD x the newest Yahoo OrdinarySharesNumber, flagged ms = "Y" (the Worker says 依 Yahoo 股數). Edits and returns `quotes`."""
    for t, v in (quotes or {}).items():
        q = v.get("q") if isinstance(v, dict) else None
        series = (fund or {}).get(t)
        row = ((prices or {}).get("symbols") or {}).get(t)
        if not q or "mc" in q or not series or not isinstance(row, dict):
            continue
        newest = max(((rows[-1][0], rows[-1][1]) for rows in (_rows(series, "quarterlyOrdinarySharesNumber"), _rows(series, "annualOrdinarySharesNumber")) if rows and rows[-1][1] > 0), default=None)   # the newest asOfDate wins, quarter or year
        shares = newest[1] if newest else None
        usd = _num(row.get("price_usd"))
        if shares and usd:
            q["mc"], q["ms"] = round(usd * shares), "Y"
    return quotes


def adr_parents(root: Path) -> dict[str, str]:
    """{ADR symbol: its Taiwan listing} of config/option-adr-map-v1.json (TSM to 2330.TW, ASX to 3711.TW): the parent's monthly revenue feed answers for the ADR."""
    try:
        return {str(v["adr"]).upper(): str(k).upper() for k, v in json.loads((Path(root) / "config/option-adr-map-v1.json").read_text(encoding="utf-8"))["listings"].items() if str(k).upper().endswith((".TW", ".TWO"))}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def build(universe: list[dict[str, Any]], index: dict[str, tuple[str, Any]], mx_all: dict[str, dict[str, Any]] | None, fund: dict[str, Any] | None,
          tw: dict[str, Any] | None, today: date, load=None, parents: dict[str, str] | None = None, fx: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """{TICKER: u4} for the report universe (rows of report["universe"]): only the substitutes whose real figure the card does not have. Never raises per name.
    y revenue growth, n net margin, g gross margin, r ROIC, f FCF rate, d DSO (see sec_u4 and yahoo_u4); a Taiwan name takes its TWSE/TPEx monthly growth first (the newest period)."""
    out: dict[str, dict[str, Any]] = {}
    for row in universe:
        sym = str(row["ticker"]).upper()
        try:
            mx = (mx_all or {}).get(sym) or {}
            xs = mx.get("xs") if isinstance(mx.get("xs"), list) and len(mx["xs"]) == 7 else None   # [roic, nde, fcf, fm, gm, yoy, nim] of a name the Yahoo cache covers
            bound = row.get("state") == "SEC_10K_TWO_YEAR_BOUND"
            facts = None
            try:
                _cik, path = index.get(sym, (None, None))
                facts = (load or (lambda p: json.loads(p.read_text(encoding="utf-8"))))(path) if path and path.is_file() else None
            except (OSError, ValueError):
                facts = None
            import v351_metrics as m
            row_unit = m.unit_of(facts) if facts else "USD"
            got = sec_u4(facts, mx, today, unit=row_unit) if facts else {}
            if (fund or {}).get(sym):
                for k, v in yahoo_u4(fund[sym], today).items():
                    got.setdefault(k, v)
            if (t := tw_yoy((tw or {}).get(sym) or (tw or {}).get((parents or {}).get(sym, "")))) is not None:
                got["y"] = t
            have = {"y": bound or (xs is not None and _num_cell(xs[5])), "n": (bound and row.get("net_income_margin") is not None) or (xs is not None and _num_cell(xs[6])),
                    "g": isinstance(mx.get("gm"), list) or (xs is not None and _num_cell(xs[4])), "r": isinstance(mx.get("roic"), list) or (xs is not None and _num_cell(xs[0])),
                    "f": isinstance(mx.get("fm"), list) or (xs is not None and _num_cell(xs[3])), "d": isinstance(mx.get("pc"), list)}
            u4 = {k: v for k, v in got.items() if not have.get(k)}
            if facts and isinstance(mx.get("fcf"), list):   # Neon R2 F5: a free cash flow converted to USD carries the rate it was converted with: [currency, USD per unit, rate day, source]
                rate = ((fx or {}).get(row_unit) or {})
                if row_unit != "USD" and isinstance(rate.get("usd_per_unit"), (int, float)) and rate.get("as_of"):
                    u4["x"] = [row_unit, rate["usd_per_unit"], str(rate["as_of"])[:10], str(rate.get("source") or "")[:40]]
            if u4:
                out[sym] = u4
        except Exception:
            continue
    return out
