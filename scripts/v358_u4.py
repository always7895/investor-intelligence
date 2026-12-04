#!/usr/bin/env python3
"""v3.5.8 U4: seal-time labelled substitute helpers (read only, never raises per name)."""
from __future__ import annotations
import json, math, statistics
from datetime import date
from pathlib import Path
from typing import Any
from core_primitives import pos_float as _num

HV_DAYS, HV_WEEKS, WEEKLY_HORIZON, MONTHLY_HORIZON, STALE_MAX_DAYS = 21, 26, 7, 30, 900
RECEIVABLE_TAGS = (("us-gaap", ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsReceivableNet")), ("ifrs-full", ("CurrentTradeReceivables", "TradeAndOtherCurrentReceivables")))
EXTRA_COST_TAG = "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"
EXTRA_INTEREST = ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestExpenseOperating")
_d, _num_cell = date.fromisoformat, lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
hv_from_closes = lambda closes, per_year, n: None if len(xs := [_num(c) for c in closes[-(n + 1):]]) < n + 1 or any(x is None for x in xs) else round(statistics.stdev([math.log(b / a) for a, b in zip(xs, xs[1:])]) * math.sqrt(per_year) * 100, 1)

def daily_closes(root: Path, symbol: str, *, cache: dict[str, list[Any]] | None = None) -> list[float]:
    if cache is not None and (up := symbol.upper()) in cache: return [r[1] for r in cache[up] if isinstance(r, list) and len(r) >= 2]
    try:
        rows = json.loads((Path(root) / "data/cache/universe_prices/bars" / f"{symbol.upper()}.json").read_text(encoding="utf-8"))
        if cache is not None and isinstance(rows, list): cache[symbol.upper()] = rows
        return [r[1] for r in rows if isinstance(r, list) and len(r) >= 2]
    except (OSError, ValueError, TypeError): return []

def hv_blocks(root: Path, prices: dict[str, Any] | None, tickers: list[str], *, bars_cache: dict[str, list[Any]] | None = None) -> dict[str, dict[str, Any]]:
    out, syms = {}, (prices or {}).get("symbols") or {}
    for t in (x.upper() for x in tickers):
        try:
            row, daily = (syms.get(t) if isinstance(syms.get(t), dict) else {}), daily_closes(root, t, cache=bars_cache)
            hv, basis, spot = hv_from_closes(daily, 252, HV_DAYS), "D", _num(daily[-1]) if daily else None
            if hv is None and _num(row.get("hv30")): hv = round(float(row["hv30"]), 1)
            if hv is None: hv, basis = hv_from_closes([c for _, c in row.get("closes_w") or []], 52, HV_WEEKS), "W"
            if hv is None: continue
            if row.get("price_state") == "QUOTED" and _num(row.get("price")): spot = _num(row["price"])
            elif spot is None and row.get("closes_w"): spot = _num(row["closes_w"][-1][1])
            if spot is not None and len(ccy := str(row.get("currency") or "USD").upper()) == 3: out[t] = {"hv": hv, "b": basis, "p": float(f"{spot:.6g}"), "c": ccy}
        except Exception: continue
    return out

hv_cycle = lambda block, days: None if not block else ["hv", days, block["hv"], block["p"], block["c"], float(f"{block['p'] * math.exp(-(m := block['hv'] / 100 * math.sqrt(days / 365))):.5g}"), float(f"{block['p'] * math.exp(m):.5g}"), block["b"]]

def yoy_pick(fy: list[tuple[str, float]], q: list[tuple[str, float]], today: date) -> list[Any] | None:
    fy, q, found = sorted({(e, v) for e, v in fy if v > 0}), sorted({(e, v) for e, v in q if v > 0}), []
    if q and (prev := next((v for e, v in q if 350 <= (_d(q[-1][0]) - _d(e)).days <= 380), None)): found.append([round((q[-1][1] / prev - 1) * 100, 1), "Q", q[-1][0]])
    if len(fy) >= 2 and 350 <= (_d(fy[-1][0]) - _d(fy[-2][0])).days <= 380: found.append([round((fy[-1][1] / fy[-2][1] - 1) * 100, 1), "A", fy[-1][0]])
    if fy and len(last4 := q[-4:]) == 4 and all(75 <= (_d(b[0]) - _d(a[0])).days <= 110 for a, b in zip(last4, last4[1:])) and _d(last4[-1][0]) > _d(fy[-1][0]):
        found.append([round((sum(v for _, v in last4) / fy[-1][1] - 1) * 100, 1), "T", last4[-1][0]])
    return max(found, key=lambda g: (g[2], "TAQ".index(g[1]))) if found else None

def tw_yoy(rec: dict[str, Any] | None) -> list[Any] | None:
    try: return next(([round(float(rec[k]) * 100, 1), kind, str(rec["latest_month"])] for k, kind in (("monthly_yoy", "M"), ("ytd_yoy", "C")) if _num_cell(rec.get(k)) and abs(rec[k]) < 100_000), None)
    except (AttributeError, KeyError, TypeError): return None
def _rows(series: dict[str, Any], key: str) -> list[tuple[str, float]]:
    out = []
    for r in (series or {}).get(key) or []:
        try: out.append((str(r["asOfDate"]), float(r["reportedValue"]["raw"])))
        except (KeyError, TypeError, ValueError): continue
    return sorted(out)

def yahoo_u4(series: dict[str, Any], today: date) -> dict[str, Any]:
    out, q, a = {}, _rows(series, "quarterlyTotalRevenue"), _rows(series, "annualTotalRevenue")
    if got := yoy_pick(a, q, today): out["y"] = got
    ar, aa = _rows(series, "quarterlyAccountsReceivable"), _rows(series, "annualAccountsReceivable")
    if ar and q and (dict(q).get(ar[-1][0]) or 0) > 0: out["d"] = [round(ar[-1][1] / (dict(q)[ar[-1][0]] * 4) * 365, 1), "Q", ar[-1][0]]
    elif aa and a and (dict(a).get(aa[-1][0]) or 0) > 0: out["d"] = [round(aa[-1][1] / dict(a)[aa[-1][0]] * 365, 1), "A", aa[-1][0]]
    ocf, capex, ends = dict(_rows(series, "quarterlyOperatingCashFlow")), dict(_rows(series, "quarterlyCapitalExpenditure")), [e for e, _ in q[-4:]]
    if len(ends) == 4 and all(e in ocf and e in capex for e in ends) and sum(v for _, v in q[-4:]) > 0:
        out["f"] = [round(sum(ocf[e] + capex[e] for e in ends) / sum(v for _, v in q[-4:]) * 100, 1), "Q", ends[-1]]
    elif a and a[-1][0] in (fcf_a := dict(_rows(series, "annualFreeCashFlow"))) and a[-1][1] > 0: out["f"] = [round(fcf_a[a[-1][0]] / a[-1][1] * 100, 1), "Y", a[-1][0]]
    oi, eq, cash, debt = _rows(series, "quarterlyOperatingIncome"), dict(_rows(series, "quarterlyStockholdersEquity")), dict(_rows(series, "quarterlyCashAndCashEquivalents")), _rows(series, "quarterlyTotalDebt")
    if len(oi_e := [e for e, _ in oi[-4:]]) == 4 and oi_e[-1] in eq and oi_e[-1] in cash and debt and debt[-1][0] < oi_e[-1] and (_d(oi_e[-1]) - _d(debt[-1][0])).days <= 400 and (ic := debt[-1][1] + eq[oi_e[-1]] - cash[oi_e[-1]]) > 0:
        out["r"] = [round(sum(v for _, v in oi[-4:]) * 0.79 / ic * 100, 1), "D", oi_e[-1]]
    return out

def _tagged(facts: dict[str, Any], tags: tuple[tuple[str, tuple[str, ...]], ...], unit: str, duration: bool) -> list[list[dict[str, Any]]]:
    import v351_metrics as m; out = []
    for tax, names in tags:
        for tag in names:
            got: dict[tuple[str, str], dict[str, Any]] = {}
            for r in ((((facts.get("facts") or {}).get(tax) or {}).get(tag) or {}).get("units") or {}).get(unit) or []:
                if isinstance(r, dict) and r.get("form") in m.FORMS and r.get("end") and isinstance(r.get("val"), (int, float)) and ("start" in r) == duration:
                    if (k := (r.get("start", ""), r["end"])) not in got or str(r.get("filed")) >= str(got[k].get("filed")): got[k] = r
            if got: out.append(list(got.values()))
    return sorted(out, key=lambda rs: max(r["end"] for r in rs), reverse=True)

def sec_annual(facts: dict[str, Any] | None) -> dict[str, Any] | None:
    import v351_metrics as m; best = None
    for rs in (m._cands(facts, "rev", True) if facts else ()):
        if len(fy := sorted((r["end"], r["val"]) for r in rs if m._fy(r) and r["val"] > 0)) >= 2 and 350 <= (_d(fy[-1][0]) - _d(fy[-2][0])).days <= 380 and (best is None or fy[-1][0] > best["end"]):
            best = {"end": fy[-1][0], "revenue": fy[-1][1], "prior": fy[-2][1]}
    return {**best, "ccy": m.unit_of(facts)} if best and facts else None

def sec_yoy(facts: dict[str, Any] | None, today: date) -> list[Any] | None:
    import v351_metrics as m
    rows = (m._cands(facts, "rev", True) or [[]])[0] if facts else []
    y = yoy_pick([(r["end"], r["val"]) for r in rows if m._fy(r)], [(r["end"], r["val"]) for r in rows if 80 <= (_d(r["end"]) - _d(r["start"])).days <= 100], today) if rows else None
    return y if y and (today - _d(y[2])).days <= STALE_MAX_DAYS else None

yoy_alt = lambda facts, series, tw_rec, today: tw_yoy(tw_rec) or sec_yoy(facts, today) or (yahoo_u4(series, today).get("y") if series else None)

def sec_u4(facts: dict[str, Any] | None, mx: dict[str, Any] | None, today: date, *, unit: str | None = None) -> dict[str, Any]:
    import v351_metrics as m; out: dict[str, Any] = {}
    if not facts or not ((facts.get("facts") or {}).get("us-gaap") or (facts.get("facts") or {}).get("ifrs-full")): return out
    mx, unit = mx or {}, (unit if unit is not None else m.unit_of(facts))
    rev_c = m._cands(facts, "rev", True, unit=unit); rows = rev_c[0] if rev_c else []
    fy, qs = [(r["end"], r["val"]) for r in rows if m._fy(r)], [(r["end"], r["val"]) for r in rows if 80 <= (_d(r["end"]) - _d(r["start"])).days <= 100]
    if (y := yoy_pick(fy, qs, today)) and (today - _d(y[2])).days <= STALE_MAX_DAYS: out["y"] = y
    if (rev_t := next((t for rs in rev_c if (t := m._ttm(rs)) is not None), None)) and rev_t[0] > 0:
        end = rev_t[1]; near = lambda t: t is not None and abs((_d(t[1]) - _d(end)).days) <= m.TTM_SAME_PERIOD_DAYS
        if ni := next((t for rs in m._cands(facts, "ni", True, unit=unit) if near(t := m._ttm(rs))), None): out["n"] = [round(ni[0] / rev_t[0] * 100, 1), "T", end]
        else:
            fy_rev = {}
            for rs in rev_c:
                for r in rs:
                    if m._fy(r) and r["val"] > 0: fy_rev.setdefault(r["end"], r["val"])
            if fy_ni := {r["end"]: r["val"] for rs in m._cands(facts, "ni", True, unit=unit) for r in rs if m._fy(r) and r["end"] in fy_rev}:
                e = max(fy_ni); out["n"] = [round(fy_ni[e] / fy_rev[e] * 100, 1), "A", e]
        if not isinstance(mx.get("gm"), list):
            cost, oi, pre = next((t for rs in _tagged(facts, (("us-gaap", (EXTRA_COST_TAG,)),), unit, True) if near(t := m._ttm(rs))), None), next((t for rs in m._cands(facts, "oi", True, unit=unit) if near(t := m._ttm(rs))), None), next((t for rs in m._cands(facts, "pre", True, unit=unit) if near(t := m._ttm(rs))), None)
            if cost: out["g"] = [round((rev_t[0] - cost[0]) / rev_t[0] * 100, 1), "X", end]
            elif oi: out["g"] = [round(oi[0] / rev_t[0] * 100, 1), "O", end]
            elif pre: out["g"] = [round(pre[0] / rev_t[0] * 100, 1), "P", end]
        if not isinstance(mx.get("roic"), list) and (assets := next(iter(m._cands(facts, "assets", False, unit=unit)), None)):
            day = (top := max(assets, key=lambda r: r["end"]))["end"]
            at_u = lambda k: next((r["val"] for rs in m._cands(facts, k, False, unit=unit) for r in rs if r["end"] == day), None)
            ttm_u = lambda k: next((t for rs in m._cands(facts, k, True, unit=unit) if (t := m._ttm(rs)) is not None and abs((_d(t[1]) - _d(day)).days) <= m.TTM_ALIGN_DAYS), None)
            eq, cash, lt = at_u("eq"), at_u("cash") or 0.0, at_u("debt_lt"); debt = (at_u("debt_cur") or 0.0) + lt if lt is not None else (at_u("debt_tot") or 0.0)
            oi, pre, ic = ttm_u("oi"), ttm_u("pre"), None if eq is None else debt + eq - cash
            if oi is None and pre is not None and ic and ic > 0: out["r"] = [round(pre[0] * (1 - m.TAX_DEFAULT) / ic * 100, 1), "E", day]
            elif oi is not None and ic is not None and ic <= 0 and top["val"] > 0: out["r"] = [round(oi[0] * (1 - m.TAX_DEFAULT) / top["val"] * 100, 1), "S", day]
    if not isinstance(mx.get("fm"), list) and (cfo_fy := sorted((r for r in next(iter(m._cands(facts, "cfo", True, unit=unit)), []) if m._fy(r)), key=lambda r: r["end"])):
        if (cap := next((r for r in next(iter(m._cands(facts, "capex", True, unit=unit)), []) if m._fy(r) and r["end"] == cfo_fy[-1]["end"]), None)) and (rv := next((v for e, v in fy if e == cfo_fy[-1]["end"]), None)) and rv > 0 and (today - _d(cfo_fy[-1]["end"])).days <= STALE_MAX_DAYS:
            out["f"] = [round((cfo_fy[-1]["val"] - cap["val"]) / rv * 100, 1), "Y", cfo_fy[-1]["end"]]
    if not isinstance(mx.get("pc"), list) and (ar := _tagged(facts, RECEIVABLE_TAGS, unit, False)) and rev_t and rev_t[0] > 0:
        top = max(ar[0], key=lambda r: r["end"])
        if (rv := next((t for rs in rev_c if (t := m._ttm(rs, top["end"])) is not None), None)) and rv[0] > 0 and top["val"] >= 0 and abs((_d(rv[1]) - _d(top["end"])).days) <= 100: out["d"] = [round(top["val"] / rv[0] * 365, 1), "T", top["end"]]
    return out

def add_yahoo_caps(quotes: dict[str, dict[str, Any]] | None, prices: dict[str, Any] | None, fund: dict[str, Any] | None) -> dict[str, dict[str, Any]] | None:
    for t, v in (quotes or {}).items():
        q, series, row = (v.get("q") if isinstance(v, dict) else None), (fund or {}).get(t), ((prices or {}).get("symbols") or {}).get(t)
        if q and "mc" not in q and series and isinstance(row, dict) and (newest := max(((rs[-1][0], rs[-1][1]) for rs in (_rows(series, "quarterlyOrdinarySharesNumber"), _rows(series, "annualOrdinarySharesNumber")) if rs and rs[-1][1] > 0), default=None)) and (usd := _num(row.get("price_usd"))):
            q["mc"], q["ms"] = round(usd * newest[1]), "Y"
    return quotes

def adr_parents(root: Path) -> dict[str, str]:
    try: return {str(v["adr"]).upper(): str(k).upper() for k, v in json.loads((Path(root) / "config/option-adr-map-v1.json").read_text(encoding="utf-8"))["listings"].items() if str(k).upper().endswith((".TW", ".TWO"))}
    except (OSError, ValueError, KeyError, TypeError): return {}

def build(universe: list[dict[str, Any]], index: dict[str, tuple[str, Any]], mx_all: dict[str, dict[str, Any]] | None, fund: dict[str, Any] | None, tw: dict[str, Any] | None, today: date, load=None, parents: dict[str, str] | None = None, fx: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    import v351_metrics as m; out = {}
    for row in universe:
        sym = str(row["ticker"]).upper()
        try:
            mx = (mx_all or {}).get(sym) or {}; xs = mx.get("xs") if isinstance(mx.get("xs"), list) and len(mx["xs"]) == 7 else None; bound, facts = row.get("state") == "SEC_10K_TWO_YEAR_BOUND", None
            try: _cik, p = index.get(sym, (None, None)); facts = (load or (lambda fp: json.loads(fp.read_text(encoding="utf-8"))))(p) if p and p.is_file() else None
            except (OSError, ValueError): facts = None
            u = m.unit_of(facts) if facts else "USD"; got = sec_u4(facts, mx, today, unit=u) if facts else {}
            if (fund or {}).get(sym):
                for k, v in yahoo_u4(fund[sym], today).items(): got.setdefault(k, v)
            if (t := tw_yoy((tw or {}).get(sym) or (tw or {}).get((parents or {}).get(sym, "")))) is not None: got["y"] = t
            have = {"y": bound or (xs is not None and _num_cell(xs[5])), "n": (bound and row.get("net_income_margin") is not None) or (xs is not None and _num_cell(xs[6])), "g": isinstance(mx.get("gm"), list) or (xs is not None and _num_cell(xs[4])), "r": isinstance(mx.get("roic"), list) or (xs is not None and _num_cell(xs[0])), "f": isinstance(mx.get("fm"), list) or (xs is not None and _num_cell(xs[3])), "d": isinstance(mx.get("pc"), list)}
            u4 = {k: v for k, v in got.items() if not have.get(k)}
            if facts and isinstance(mx.get("fcf"), list) and u != "USD" and isinstance((rate := (fx or {}).get(u) or {}).get("usd_per_unit"), (int, float)) and rate.get("as_of"):
                u4["x"] = [u, rate["usd_per_unit"], str(rate["as_of"])[:10], str(rate.get("source") or "")[:40]]
            if u4: out[sym] = u4
        except Exception: continue
    return out
