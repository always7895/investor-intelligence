#!/usr/bin/env python3
from __future__ import annotations; import hashlib, json, operator, os, re; from collections import Counter; from datetime import date, timedelta; from pathlib import Path; from typing import Any, Iterable
import core_primitives as cp
ROOT = Path(__file__).resolve().parents[1]; CONFIG = ROOT / "config" / "serenity-rules-r4-v1.json"; RPO_MAX_STALE_DAYS, OPS = 200, {">=": operator.ge, "<=": operator.le, ">": operator.gt}; FACT_TAXONOMIES = {("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"), ("ifrs-full", "Revenue"), ("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit"), ("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"), ("ifrs-full", "CostOfSales"), ("us-gaap", "RevenueRemainingPerformanceObligation"), ("dei", "EntityCommonStockSharesOutstanding"), ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding")}; load_config, config_sha256 = (lambda path=CONFIG: json.loads(path.read_text(encoding="utf-8"))), (lambda path=CONFIG: hashlib.sha256(path.read_bytes()).hexdigest())
ANNUAL_QUARTERLY, FPI_FORMS = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "20-F", "40-F")), frozenset(("20-F", "40-F")); US_EXCHANGES, SPAC_SIC, FUND_SIC, TRUST_SIC = frozenset(("nasdaq", "nyse", "nyse american", "nyse arca", "cboe", "bats")), frozenset(("6770",)), frozenset(("6722", "6726", "6221")), frozenset(("6792",)); SPAC_NAME, FUND_NAME, TRUST_NAME, DERIVATIVE_SUFFIX = re.compile(r"\b(acquisition|merger)\s+(corp(oration)?|co|company|ltd|limited|inc|holdings|partners|[ivx]{1,4}|\d)\b|\bcapital\s+acquisition\b|\bspac\b|\bblank[ \-]check\b", re.I), re.compile(r"\b(etf|etn|fund)\b", re.I), re.compile(r"\b(royalty|grantor|liquidating|bitcoin|ether(eum)?|gold|silver)\s+trust\b", re.I), re.compile(r"[-.](P[A-Z]?|WS[A-Z]?|W[A-Z]?|U|R|RT)$"); WINDOW_DAYS, _DAY, CIK_FILE = 1096, re.compile(r"\d{4}-\d{2}-\d{2}"), re.compile(r"CIK\d{10}\.json"); LEGACY_BUCKETS = ("SPAC_SHELL", "FUND", "TRUST", "NO_LISTING_IN_WINDOW", "OUTSIDE_WINDOW"); BUCKETS = ("NOT_US_LISTED", "OTC_EXCLUDED", "NO_COMMON_LINE", "SPAC_SHELL", "FUND", "TRUST", "NO_COMPANYFACTS", "NOT_YET_FILED_AT_ASOF"); base_form = lambda form: form[:-2] if form.endswith("/A") else form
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
def load_filing_index(path: Path) -> list[tuple[str, str]] | None:
    try: return filing_index(json.loads(path.read_bytes().decode("utf-8")))
    except (OSError, ValueError, UnicodeError, AttributeError): return None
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
evaluate, run, output_sha256 = (lambda feats, cfg=None: (lambda c: {"rules": {r["id"]: "UNKNOWN" if (v := None if feats is None else feats.get(r["input"])) is None else ("PASS" if OPS[r["op"]](v, r["threshold"]) else "FAIL") for r in c["rules"] if r["status"] == "COMPUTABLE_SEC"}, "capture_score": None if feats is None else feats["capture_score"], "killers": [] if feats is None or not feats.get("late_notices_12m") else ["LATE_FILING_NOTICE"]})(cfg or load_config())), (lambda sec_inputs, cfg=None: (lambda c: [{"cik": row["cik"], "asof": row["asof"], **evaluate(row["features"], c)} for row in sec_inputs])(cfg or load_config())), (lambda result: hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()); VERSION, WINDOW_DAYS_STORE, WINDOW_YEARS, REFRESH_DAYS = 2, 1096, 6, 7; SCAN_RULES, RECORD_FILE, CONCEPTS = ("R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R04_RPO_GROWTH_20"), re.compile(r"CIK(\d{10})\.json\.gz"), cp.PIT_CONCEPTS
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
path = lambda store_dir, cik: store_dir / f"CIK{cik:010d}.json.gz"; write, read = (lambda store_dir, rec: (t := path(store_dir, rec["cik"]), cp.atomic_write_gzip_json(t, rec), t.stat().st_size)[2]), (lambda store_dir, cik, *, min_version=1: rec if isinstance(rec := cp.safe_read_gzip_json(path(store_dir, cik)), dict) and isinstance(v := rec.get("v"), int) and not isinstance(v, bool) and min_version <= v <= VERSION else None)
def listing(store_dir: Path) -> dict[int, float]:
    try: return {int(m.group(1)): e.stat().st_mtime for e in os.scandir(store_dir) if e.is_file() and (m := RECORD_FILE.fullmatch(e.name))}
    except OSError: return {}
scan_all = lambda store_dir: {f"{cik:010d}": {"v": rec["v"], "i": rec["i"], "r": rec["r"], "c": rec["c"], "at": rec["at"]} for cik in listing(store_dir) if (rec := read(store_dir, cik))}
