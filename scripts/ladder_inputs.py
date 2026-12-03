"""v3.4.6 (2c) inputs of scripts/estimate_ladders.py, built from data the seal slot already holds. No network, never raises per name.

Sources (each optional; a missing one falls down the ladder and the name keeps a named reason):
- SEC companyfacts of the off-slot `sec_companyfacts` cache: quarterly revenue series (US-GAAP, sec_core_b33 rules), IFRS annual rows,
  RPO and contract liability (USD only), diluted shares; the order-timing cache gives the RPO recognition shares;
- the sealed report: `revenue_trend_basis` quarters (win over facts for the same quarter) and the Top20 annual revenue pair;
- revenue_consensus_quarterly cache; the T05 price cache (fresh, rights-admitted) with its FX rates.
shortcut: no company guidance (L1) and no 12M order claims are wired (config/order-claims-v2.json holds multi-year signed values only);
upgrade when a reviewed 12M claim or guidance feed exists. Non-SEC names without a periodic source keep a named reason.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_t05_prices_fx as t05  # noqa: E402
import revenue_consensus_quarterly as consensus  # noqa: E402
import sec_core_b33 as b33  # noqa: E402
import v345_collect as offslot  # noqa: E402

NO_SOURCE = {".KS": "KR_DART_KEY_MISSING", ".KQ": "KR_DART_KEY_MISSING", ".T": "JP_EDINET_KEY_MISSING",
             ".TW": "TW_MONTHLY_HISTORY_INSUFFICIENT", ".TWO": "TW_MONTHLY_HISTORY_INSUFFICIENT"}


def facts_index(root: Path, now: datetime) -> dict[str, tuple[str, Path]]:
    """{TICKER: (cik, companyfacts file)} from the stamped collector cache; {} when it is absent or stale."""
    cache = offslot.load_fresh_cache(root, "sec_companyfacts", now, max_age_hours=30 * 24.0)
    base = offslot.companyfacts_cache_dir(root) / "ciks"
    out: dict[str, tuple[str, Path]] = {}
    for cik, meta in ((cache or {}).get("payload") or {}).get("ciks", {}).items():
        for t in meta.get("tickers") or []:
            out.setdefault(str(t).upper(), (cik, base / f"CIK{cik}.json"))
    return out


def collector_cache(root: Path, now: datetime) -> dict[str, Any]:
    """Payload of the off-slot `nonus_revenue` job (T04a: FPI 6-K quarters, TW monthly ledger), or {} when absent or older than 4 days."""
    doc = offslot.load_fresh_cache(root, "nonus_revenue", now, max_age_hours=96.0)
    return doc["payload"] if doc and isinstance(doc.get("payload"), dict) else {}


def collector_bases(root: Path, now: datetime) -> dict[str, Any]:
    return {str(s).upper(): b for s, b in (collector_cache(root, now).get("bases") or {}).items() if isinstance(b, dict)}


def _instants(facts: dict[str, Any], tag: str, unit: str = "USD", instant: bool = True, taxonomy: str = "us-gaap") -> list[dict[str, Any]]:
    rows = ((((facts.get("facts") or {}).get(taxonomy) or {}).get(tag) or {}).get("units") or {}).get(unit) or []
    best: dict[str, dict[str, Any]] = {}
    for r in rows:
        if isinstance(r, dict) and r.get("end") and ("start" not in r) == instant and isinstance(r.get("val"), (int, float)) and r["val"] > 0:
            if r["end"] not in best or str(r.get("filed")) >= str(best[r["end"]].get("filed")):
                best[r["end"]] = r
    return [best[k] for k in sorted(best)]


def _stock(facts: dict[str, Any], tag: str, unit: str = "USD", taxonomy: str = "us-gaap") -> dict[str, Any] | None:
    rows = _instants(facts, tag, unit, taxonomy=taxonomy)
    if not rows:
        return None
    return {"amount": rows[-1]["val"], "as_of": rows[-1]["end"], **({"prior": rows[-2]["val"]} if len(rows) > 1 else {})}


def inventory_yoy(facts: dict[str, Any], as_of: date, anchor: str | None = None) -> float | None:
    """v3.5.4: InventoryNet at the newest balance date over the same balance date a year earlier (+-15 days), minus 1; None when either is missing or the newest is older than the anchor limit."""
    rows = _instants(facts, "InventoryNet")
    if not rows or (as_of - date.fromisoformat(rows[-1]["end"])).days > 200:
        return None
    last = date.fromisoformat(rows[-1]["end"])
    if anchor and abs((last - date.fromisoformat(anchor)).days) > 15:   # the balance date must sit at the revenue TTM end it is compared with
        return None
    prior = next((r for r in rows if abs((last - date.fromisoformat(r["end"])).days - 365) <= 15), None)
    return None if prior is None else rows[-1]["val"] / prior["val"] - 1


def prepayments(facts: dict[str, Any], unit: str) -> dict[str, Any] | None:
    """v3.4.9 (11): contract liability plus customer deposits at ONE balance date (the newest one any part reports), never mixing dates.
    us-gaap: ContractWithCustomerLiability (else its current + noncurrent parts) + CustomerDepositsCurrent + CustomerDepositsNoncurrent;
    ifrs-full: ContractLiabilities, in the reporting unit. shortcut: a filer that reports the deposits inside the contract liability is
    counted once only when it uses the total tag; upgrade when a double-count case is found. The result is a floor, never an order book."""
    parts: dict[str, dict[str, Any]] = {}
    for tax, tags in (("us-gaap", ("ContractWithCustomerLiability", "ContractWithCustomerLiabilityCurrent", "ContractWithCustomerLiabilityNoncurrent",
                                   "CustomerDepositsCurrent", "CustomerDepositsNoncurrent", "DeferredRevenue", "DeferredRevenueCurrent", "DeferredRevenueNoncurrent")), ("ifrs-full", ("ContractLiabilities",))):
        for tag in tags:
            row = _stock(facts, tag, unit, tax)
            if row:
                parts[tag] = row
    if not parts:
        return None
    day = max(r["as_of"] for r in parts.values())
    at = {tag: r["amount"] for tag, r in parts.items() if r["as_of"] == day}
    total = at.get("ContractWithCustomerLiability") or at.get("ContractLiabilities")
    total = total or at.get("DeferredRevenue")   # v3.5.7 N5: the older tag of the same item (a filer that never moved to ContractWithCustomerLiability)
    if total is None:
        total = at.get("ContractWithCustomerLiabilityCurrent", 0) + at.get("ContractWithCustomerLiabilityNoncurrent", 0) or at.get("DeferredRevenueCurrent", 0) + at.get("DeferredRevenueNoncurrent", 0)
    deposits = at.get("CustomerDepositsCurrent", 0) + at.get("CustomerDepositsNoncurrent", 0)
    return {"amount": total + deposits, "as_of": day, "deposits": deposits} if total + deposits > 0 else None


def _timing(root: Path, cik: str) -> tuple[float | None, float | None]:
    """(12M share, 6M share) of the RPO from the cached filing text schedule, as fractions."""
    for name in (f"CIK{cik}.json", f"CIK{int(cik)}.json"):
        try:
            doc = json.loads((root / "data/cache/v21/order_timing" / name).read_text(encoding="utf-8"))
            s = doc["schedule"] if doc.get("status") == "DISCLOSED" else {}
            return (s["m12"] / 100 if s.get("m12") else None), (s["m6"] / 100 if s.get("m6") else None)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None, None


def _revenue(facts: dict[str, Any], sha: str, as_of: date) -> dict[str, Any]:
    """quarters (+ annual pair for IFRS filers) and the reason when there is none."""
    _, unit, series, _ = b33._extract_quarter_series_guarded(facts)
    if series:
        return {"quarters": [{"end": e, "revenue": r["val"]} for e, r in sorted(series.items()) if r.get("unit") == unit],
                "rev_ccy": unit, "quarters_kind": "FILING"}
    try:
        import nonus_revenue_t04a as t04a
        ifrs = t04a.extract_ifrs_companyfacts(facts, sha, report_day=as_of)
    except Exception:
        return {"why_no_data": "NO_SERIES_GAAP"}
    q = ifrs["direct_quarterly"]
    if q.get("status") == "OK":
        return {"quarters": q["revenue_trend_basis"]["revenue_quarters"], "rev_ccy": q["revenue_unit"], "quarters_kind": "FILING"}
    ccy = ifrs.get("primary_currency")
    rows = [r for r in ifrs["annual_rows"] if r["unit"] == ccy]
    prior = next((r for r in rows if (date.fromisoformat(rows[0]["end"]) - date.fromisoformat(r["end"])).days >= 330), None)  # a different year, not a second tag of the same one
    if prior:
        return {"annual": {"end": rows[0]["end"], "revenue": rows[0]["val"], "prior": prior["val"]}, "rev_ccy": ccy}
    return {"why_no_data": q.get("reason") or "NO_SERIES_IFRS"}


def _price(row: dict[str, Any] | None, fx: dict[str, Any]) -> dict[str, Any] | None:
    if not row or row.get("price_state") != "QUOTED" or not row.get("closes_w"):
        return None
    return {"last": row["price"], "ccy": row["currency"], "closes": row["closes_w"], "shares_common": row.get("shares"),
            "is_ads": bool(row.get("adr_ratio")), "fx": fx}


def _contiguous_quarters(quarters: Any) -> list[dict[str, Any]]:
    """The newest contiguous run of positive quarters (estimate_ladders._run), imported late: that module imports this one's siblings."""
    import estimate_ladders
    return estimate_ladders._run(quarters)


def build_inputs(report: dict[str, Any], root: Path, now: datetime, price_doc: dict[str, Any] | None = None, fund: dict[str, Any] | None = None, *,
                 index: dict[str, tuple[str, Path]] | None = None, tw: dict[str, Any] | None = None, load=None, parents: dict[str, str] | None = None,
                 bars_cache: dict[str, list[Any]] | None = None) -> dict[str, dict[str, Any]]:
    """{symbol: estimate_ladders input} for every ticker of the sealed report universe."""
    root, as_of = Path(root), now.date()
    import active_pool
    layers = {c["symbol"]: lay["id"] for lay in active_pool.layers_doc(root)["layers"] for c in lay["capturers"]}
    index = index if index is not None else facts_index(root, now)
    cached = collector_cache(root, now)
    bases = {**{str(s).upper(): b for s, b in (cached.get("bases") or {}).items() if isinstance(b, dict)}, **(report.get("revenue_trend_basis") or {})}   # the sealed (T03) basis wins over the T04a one
    cached_reasons = cached.get("reasons") or {}
    ranks = {r["ticker"]: r for r in report.get("ranks", [])}
    try:
        cons = consensus.load_cache(root / "data/cache/revenue_consensus_quarterly.json")
    except Exception:
        cons = {}
    try:  # a stale price cache is no input (the same age limit as the sealed price shards)
        age = now - datetime.strptime(price_doc["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        price_doc = price_doc if timedelta(minutes=-5) <= age <= t05.MAX_CACHE_AGE else None
    except (KeyError, TypeError, ValueError):
        price_doc = None
    fx = {c: v["usd_per_unit"] for c, v in ((price_doc or {}).get("fx") or {}).get("rates", {}).items()
          if isinstance(v, dict) and v.get("usd_per_unit")}
    if tw is None:
        try:   # v3.5.8 U4: the Taiwan monthly feed of the nonsec_fundamentals cache (YoY of the latest month)
            tw = {str(s).upper(): v for s, v in ((offslot.load_fresh_cache(root, "nonsec_fundamentals", now, max_age_hours=96.0) or {}).get("payload") or {}).get("tw", {}).items()}
        except Exception:
            tw = {}
    if parents is None:
        try:
            import v358_u4
            parents = v358_u4.adr_parents(root)
        except Exception:
            parents = {}
    out: dict[str, dict[str, Any]] = {}
    for row in report["universe"]:
        sym = str(row["ticker"]).upper()
        inp: dict[str, Any] = {"symbol": sym, "layer": layers.get(sym)}
        try:
            cik, path = index.get(sym, (None, None))
            facts = (load or (lambda p: json.loads(p.read_text(encoding="utf-8"))))(path) if path and path.is_file() else None
            if facts:
                inp.update(_revenue(facts, str(cik), as_of))
                st = _stock(facts, "RevenueRemainingPerformanceObligation") if inp.get("rev_ccy") == "USD" else None
                if st:
                    s12, s6 = _timing(root, cik)
                    inp["orders"] = {"kind": "RPO", "scope_kind": "COMPANY", **st, **({"share12": s12} if s12 else {}), **({"share6": s6} if s6 else {})}
                cl = prepayments(facts, inp["rev_ccy"]) if inp.get("rev_ccy") else None   # 11: same unit as the revenue it is compared with (USD or the IFRS currency)
                if cl:
                    inp["contract_liability"] = {"amount": cl["amount"], "as_of": cl["as_of"], **({"deposits": cl["deposits"]} if cl["deposits"] else {})}
                dil = _instants(facts, "WeightedAverageNumberOfDilutedSharesOutstanding", "shares", instant=False)
                dei = t05.extract_sec_dei_shares(facts)
                if dei and dil:
                    inp["shares"] = {"basic_now": dei["shares"], "diluted_latest": dil[-1]["val"]}
            basis = bases.get(sym)
            if basis:  # the sealed basis wins for its four quarters; facts keep the older history for the backtest
                have = {q["end"]: q for q in inp.get("quarters", [])}
                have.update({q["end"]: q for q in basis["revenue_quarters"]})
                inp.update(quarters=[have[k] for k in sorted(have)], quarters_kind="FILING", yoy=basis.get("yoy"), yoy_prev=basis.get("yoy_prev"),
                           rev_ccy=basis["operands"][0][0]["unit"])
                inp.pop("why_no_data", None)
            if not inp.get("quarters") and not inp.get("annual") and sym in ranks:
                r = ranks[sym]
                inp.update(annual={"end": r["period_end"], "revenue": r["annual_revenue_usd"], "prior": r["prior_annual_revenue_usd"]}, rev_ccy="USD")
                inp.pop("why_no_data", None)
            if facts and not inp.get("annual") and len(_contiguous_quarters(inp.get("quarters"))) < 4:   # v3.5.8 U12: no four contiguous quarters: the filer's own fiscal-year pair (APLD: the newest annual sits under another revenue tag than the core's first pick)
                import v358_u4
                got = v358_u4.sec_annual(facts)
                if got and re.fullmatch(r"[A-Z]{3}", got["ccy"]):
                    inp.update(annual={k: got[k] for k in ("end", "revenue", "prior")}, rev_ccy=got["ccy"])
                    inp.pop("why_no_data", None)
            if not inp.get("quarters") and not inp.get("annual") and (fund or {}).get(sym):   # v3.5.7: a non-SEC name's quarters from the S25 Yahoo fundamentals cache
                import nonsec_fundamentals as nsf
                qs, ccy = nsf.quarters(fund[sym]), nsf.currency(fund[sym])
                ann = nsf.annual(fund[sym], False)
                if ccy and (len(qs) >= 4 or ann):   # four quarters, and the annual figure as the base when Yahoo skipped a quarter (the contiguous run is then under four); annual-only names carry only that
                    inp.update(rev_ccy=ccy, **({"quarters": qs, "quarters_kind": "FILING"} if len(qs) >= 4 else {}), **({"annual": ann} if ann else {}))
                    inp.pop("why_no_data", None)
            try:   # v3.5.8 U4: a growth figure outside the SEC annual pair (yoy_pick kinds Q A T M C): fact_yoy falls back to it, so 成長潛力 and the reported-YoY fact exist for every name that has any revenue period pair
                import v358_u4
                alt = v358_u4.yoy_alt(facts, (fund or {}).get(sym), tw.get(sym) or tw.get(parents.get(sym, "")), as_of)
                if alt:
                    inp["yoy_alt"] = alt
            except Exception:
                pass
            if facts and (inv := inventory_yoy(facts, as_of, (inp.get("quarters") or [{}])[-1].get("end") or (inp.get("annual") or {}).get("end"))) is not None:   # R48 N1: anchored on the final revenue period, after the sealed basis and the ranked annual fallback
                inp["inv_yoy"] = inv
            if not inp.get("quarters") and not inp.get("annual"):
                inp["why_no_data"] = cached_reasons.get(sym) or inp.get("why_no_data") or next((v for k, v in NO_SOURCE.items() if sym.endswith(k)), "NO_PERIODIC_REVENUE_SOURCE")
            hist = cons.get(sym)
            if isinstance(hist, list) and hist:
                inp["consensus"] = hist[-1]
            px = _price(((price_doc or {}).get("symbols") or {}).get(sym), fx)
            if px is None and "." not in sym:   # v3.5.8 U2: a US name with no quoted T05 row still has local daily bars: single read via bars_cache
                try:
                    raw_bars = bars_cache.get(sym) if bars_cache is not None else None
                    if raw_bars is None:
                        raw_bars = json.loads((root / "data/cache/universe_prices/bars" / f"{sym}.json").read_text(encoding="utf-8"))
                        if bars_cache is not None and isinstance(raw_bars, list):
                            bars_cache[sym] = raw_bars
                except (OSError, ValueError, TypeError):
                    raw_bars = []
                if isinstance(raw_bars, list) and len(raw_bars) >= 130:
                    weekly = [[f"{r[0] // 10000:04d}-{r[0] // 100 % 100:02d}-{r[0] % 100:02d}", round(r[1], 4)] for r in raw_bars[::-1][:5 * 156:5][::-1] if isinstance(r, list) and len(r) >= 2]
                    if len(weekly) >= 26:
                        px = {"last": raw_bars[-1][1], "ccy": "USD", "closes": weekly, "shares_common": None, "is_ads": False, "fx": fx}
            if px:
                inp["price"] = px
        except Exception:
            inp.setdefault("why_no_data", "INPUT_ERROR")
        out[sym] = inp
    return out
