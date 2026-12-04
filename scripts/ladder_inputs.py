"""v3.4.6 (2c) inputs of scripts/estimate_ladders.py, built from data the seal slot already holds."""
from __future__ import annotations
import json, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_t05_prices_fx as t05, core_primitives as cp, revenue_consensus_quarterly as consensus, sec_core_b33 as b33, v345_collect as offslot  # noqa: E402

NO_SOURCE = {".KS": "KR_DART_KEY_MISSING", ".KQ": "KR_DART_KEY_MISSING", ".T": "JP_EDINET_KEY_MISSING", ".TW": "TW_MONTHLY_HISTORY_INSUFFICIENT", ".TWO": "TW_MONTHLY_HISTORY_INSUFFICIENT"}

def _try(fn, default):
    try: return fn()
    except Exception: return default
def facts_index(root: Path, now: datetime) -> dict[str, tuple[str, Path]]:
    cache, base, out = offslot.load_fresh_cache(root, "sec_companyfacts", now, max_age_hours=30 * 24.0), offslot.companyfacts_cache_dir(root) / "ciks", {}
    for cik, meta in ((cache or {}).get("payload") or {}).get("ciks", {}).items():
        for t in meta.get("tickers") or []: out.setdefault(str(t).upper(), (cik, base / f"CIK{cik}.json"))
    return out
def collector_cache(root: Path, now: datetime) -> dict[str, Any]:
    doc = offslot.load_fresh_cache(root, "nonus_revenue", now, max_age_hours=96.0)
    return doc["payload"] if doc and isinstance(doc.get("payload"), dict) else {}
collector_bases = lambda root, now: {str(s).upper(): b for s, b in (collector_cache(root, now).get("bases") or {}).items() if isinstance(b, dict)}

def _instants(facts: dict[str, Any], tag: str, unit: str = "USD", instant: bool = True, taxonomy: str = "us-gaap") -> list[dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    for r in ((((facts.get("facts") or {}).get(taxonomy) or {}).get(tag) or {}).get("units") or {}).get(unit) or []:
        if isinstance(r, dict) and r.get("end") and ("start" not in r) == instant and cp.pos_float(r.get("val")) is not None:
            if r["end"] not in best or str(r.get("filed")) >= str(best[r["end"]].get("filed")): best[r["end"]] = r
    return [best[k] for k in sorted(best)]

def _stock(facts: dict[str, Any], tag: str, unit: str = "USD", taxonomy: str = "us-gaap") -> dict[str, Any] | None:
    if not (rows := _instants(facts, tag, unit, taxonomy=taxonomy)): return None
    return {"amount": rows[-1]["val"], "as_of": rows[-1]["end"], **({"prior": rows[-2]["val"]} if len(rows) > 1 else {})}

def inventory_yoy(facts: dict[str, Any], as_of: date, anchor: str | None = None) -> float | None:
    rows = _instants(facts, "InventoryNet")
    if not rows or (as_of - (last := date.fromisoformat(rows[-1]["end"]))).days > 200 or (anchor and abs((last - date.fromisoformat(anchor)).days) > 15): return None
    prior = next((r for r in rows if abs((last - date.fromisoformat(r["end"])).days - 365) <= 15), None)
    return None if prior is None else rows[-1]["val"] / prior["val"] - 1

def prepayments(facts: dict[str, Any], unit: str) -> dict[str, Any] | None:
    parts = {tag: row for tax, tags in (("us-gaap", ("ContractWithCustomerLiability", "ContractWithCustomerLiabilityCurrent", "ContractWithCustomerLiabilityNoncurrent",
                                                    "CustomerDepositsCurrent", "CustomerDepositsNoncurrent", "DeferredRevenue", "DeferredRevenueCurrent", "DeferredRevenueNoncurrent")), ("ifrs-full", ("ContractLiabilities",)))
             for tag in tags if (row := _stock(facts, tag, unit, tax))}
    if not parts: return None
    day = max(r["as_of"] for r in parts.values()); at = {tag: r["amount"] for tag, r in parts.items() if r["as_of"] == day}
    total = at.get("ContractWithCustomerLiability") or at.get("ContractLiabilities") or at.get("DeferredRevenue")
    if total is None: total = (at.get("ContractWithCustomerLiabilityCurrent", 0) + at.get("ContractWithCustomerLiabilityNoncurrent", 0) or at.get("DeferredRevenueCurrent", 0) + at.get("DeferredRevenueNoncurrent", 0))
    deposits = at.get("CustomerDepositsCurrent", 0) + at.get("CustomerDepositsNoncurrent", 0)
    return {"amount": total + deposits, "as_of": day, "deposits": deposits} if total + deposits > 0 else None
def _timing(root: Path, cik: str) -> tuple[float | None, float | None]:
    for name in (f"CIK{cik}.json", f"CIK{int(cik)}.json"):
        if isinstance(doc := cp.safe_read_json(root / "data/cache/v21/order_timing" / name), dict):
            s = doc.get("schedule") if doc.get("status") == "DISCLOSED" and isinstance(doc.get("schedule"), dict) else {}
            return (s["m12"] / 100 if s.get("m12") else None), (s["m6"] / 100 if s.get("m6") else None)
    return None, None
def _revenue(facts: dict[str, Any], sha: str, as_of: date) -> dict[str, Any]:
    _, unit, series, _ = b33._extract_quarter_series_guarded(facts)
    if series: return {"quarters": [{"end": e, "revenue": r["val"]} for e, r in sorted(series.items()) if r.get("unit") == unit], "rev_ccy": unit, "quarters_kind": "FILING"}
    try: import nonus_revenue_t04a as t04a; ifrs = t04a.extract_ifrs_companyfacts(facts, sha, report_day=as_of)
    except Exception: return {"why_no_data": "NO_SERIES_GAAP"}
    if (q := ifrs["direct_quarterly"]).get("status") == "OK": return {"quarters": q["revenue_trend_basis"]["revenue_quarters"], "rev_ccy": q["revenue_unit"], "quarters_kind": "FILING"}
    ccy = ifrs.get("primary_currency"); rows = [r for r in ifrs["annual_rows"] if r["unit"] == ccy]
    if prior := next((r for r in rows if (date.fromisoformat(rows[0]["end"]) - date.fromisoformat(r["end"])).days >= 330), None):
        return {"annual": {"end": rows[0]["end"], "revenue": rows[0]["val"], "prior": prior["val"]}, "rev_ccy": ccy}
    return {"why_no_data": q.get("reason") or "NO_SERIES_IFRS"}

def _price(row: dict[str, Any] | None, fx: dict[str, Any]) -> dict[str, Any] | None:
    if not row or row.get("price_state") != "QUOTED" or not row.get("closes_w"): return None
    return {"last": row["price"], "ccy": row["currency"], "closes": row["closes_w"], "shares_common": row.get("shares"), "is_ads": bool(row.get("adr_ratio")), "fx": fx}
def _contiguous_quarters(quarters: Any) -> list[dict[str, Any]]: import estimate_ladders; return estimate_ladders._run(quarters)
def _bars_px(root: Path, sym: str, fx: dict[str, Any], bars_cache: dict[str, list[Any]] | None) -> dict[str, Any] | None:
    raw = bars_cache.get(sym) if bars_cache is not None else None
    if raw is None:
        raw = cp.safe_read_json(root / "data/cache/universe_prices/bars" / f"{sym}.json", [])
        if bars_cache is not None and isinstance(raw, list): bars_cache[sym] = raw
    if not isinstance(raw, list) or len(raw) < 130: return None
    weekly = [[f"{r[0] // 10000:04d}-{r[0] // 100 % 100:02d}-{r[0] % 100:02d}", round(r[1], 4)] for r in raw[::-1][:5 * 156:5][::-1] if isinstance(r, list) and len(r) >= 2]
    return {"last": raw[-1][1], "ccy": "USD", "closes": weekly, "shares_common": None, "is_ads": False, "fx": fx} if len(weekly) >= 26 else None
def build_inputs(report: dict[str, Any], root: Path, now: datetime, price_doc: dict[str, Any] | None = None, fund: dict[str, Any] | None = None, *,
                 index: dict[str, tuple[str, Path]] | None = None, tw: dict[str, Any] | None = None, load=None, parents: dict[str, str] | None = None,
                 bars_cache: dict[str, list[Any]] | None = None) -> dict[str, dict[str, Any]]:
    import active_pool, v358_u4; root, as_of = Path(root), now.date()
    layers = {c["symbol"]: lay["id"] for lay in active_pool.layers_doc(root)["layers"] for c in lay["capturers"]}
    index = index if index is not None else facts_index(root, now); cached = collector_cache(root, now)
    bases = {**{str(s).upper(): b for s, b in (cached.get("bases") or {}).items() if isinstance(b, dict)}, **(report.get("revenue_trend_basis") or {})}
    cached_reasons, ranks = cached.get("reasons") or {}, {r["ticker"]: r for r in report.get("ranks", [])}
    cons = _try(lambda: consensus.load_cache(root / "data/cache/revenue_consensus_quarterly.json"), {})
    gen_at = cp.parse_utc_iso((price_doc or {}).get("generated_at"), strict_z=True) if isinstance(price_doc, dict) else None
    price_doc = price_doc if gen_at is not None and timedelta(minutes=-5) <= now - gen_at <= t05.MAX_CACHE_AGE else None
    fx = {c: v["usd_per_unit"] for c, v in ((price_doc or {}).get("fx") or {}).get("rates", {}).items() if isinstance(v, dict) and v.get("usd_per_unit")}
    tw = tw if tw is not None else _try(lambda: {str(s).upper(): v for s, v in ((offslot.load_fresh_cache(root, "nonsec_fundamentals", now, max_age_hours=96.0) or {}).get("payload") or {}).get("tw", {}).items()}, {})
    parents = parents if parents is not None else _try(lambda: v358_u4.adr_parents(root), {})
    out: dict[str, dict[str, Any]] = {}
    for row in report["universe"]:
        sym = str(row["ticker"]).upper(); inp: dict[str, Any] = {"symbol": sym, "layer": layers.get(sym)}
        try:
            cik, path = index.get(sym, (None, None))
            if facts := (load or (lambda p: json.loads(p.read_text(encoding="utf-8"))))(path) if path and path.is_file() else None:
                inp.update(_revenue(facts, str(cik), as_of))
                if inp.get("rev_ccy") == "USD" and (st := _stock(facts, "RevenueRemainingPerformanceObligation")):
                    s12, s6 = _timing(root, cik)
                    inp["orders"] = {"kind": "RPO", "scope_kind": "COMPANY", **st, **({"share12": s12} if s12 else {}), **({"share6": s6} if s6 else {})}
                if inp.get("rev_ccy") and (cl := prepayments(facts, inp["rev_ccy"])):
                    inp["contract_liability"] = {"amount": cl["amount"], "as_of": cl["as_of"], **({"deposits": cl["deposits"]} if cl["deposits"] else {})}
                if (dei := t05.extract_sec_dei_shares(facts)) and (dil := _instants(facts, "WeightedAverageNumberOfDilutedSharesOutstanding", "shares", instant=False)):
                    inp["shares"] = {"basic_now": dei["shares"], "diluted_latest": dil[-1]["val"]}
            if basis := bases.get(sym):
                have = {q["end"]: q for q in inp.get("quarters", [])}; have.update({q["end"]: q for q in basis["revenue_quarters"]})
                inp.update(quarters=[have[k] for k in sorted(have)], quarters_kind="FILING", yoy=basis.get("yoy"), yoy_prev=basis.get("yoy_prev"), rev_ccy=basis["operands"][0][0]["unit"]); inp.pop("why_no_data", None)
            if not inp.get("quarters") and not inp.get("annual") and sym in ranks:
                r = ranks[sym]; inp.update(annual={"end": r["period_end"], "revenue": r["annual_revenue_usd"], "prior": r["prior_annual_revenue_usd"]}, rev_ccy="USD"); inp.pop("why_no_data", None)
            if facts and not inp.get("annual") and len(_contiguous_quarters(inp.get("quarters"))) < 4:
                if (got := v358_u4.sec_annual(facts)) and re.fullmatch(r"[A-Z]{3}", got["ccy"]): inp.update(annual={k: got[k] for k in ("end", "revenue", "prior")}, rev_ccy=got["ccy"]); inp.pop("why_no_data", None)
            if not inp.get("quarters") and not inp.get("annual") and (fund or {}).get(sym):
                import nonsec_fundamentals as nsf; qs, ccy, ann = nsf.quarters(fund[sym]), nsf.currency(fund[sym]), nsf.annual(fund[sym], False)
                if ccy and (len(qs) >= 4 or ann): inp.update(rev_ccy=ccy, **({"quarters": qs, "quarters_kind": "FILING"} if len(qs) >= 4 else {}), **({"annual": ann} if ann else {})); inp.pop("why_no_data", None)
            if alt := _try(lambda: v358_u4.yoy_alt(facts, (fund or {}).get(sym), tw.get(sym) or tw.get(parents.get(sym, "")), as_of), None): inp["yoy_alt"] = alt
            if facts and (inv := inventory_yoy(facts, as_of, (inp.get("quarters") or [{}])[-1].get("end") or (inp.get("annual") or {}).get("end"))) is not None: inp["inv_yoy"] = inv
            if not inp.get("quarters") and not inp.get("annual"):
                inp["why_no_data"] = cached_reasons.get(sym) or inp.get("why_no_data") or next((v for k, v in NO_SOURCE.items() if sym.endswith(k)), "NO_PERIODIC_REVENUE_SOURCE")
            if isinstance(hist := cons.get(sym), list) and hist: inp["consensus"] = hist[-1]
            if px := _price(((price_doc or {}).get("symbols") or {}).get(sym), fx) or (_bars_px(root, sym, fx, bars_cache) if "." not in sym else None): inp["price"] = px
        except Exception: inp.setdefault("why_no_data", "INPUT_ERROR")
        out[sym] = inp
    return out
