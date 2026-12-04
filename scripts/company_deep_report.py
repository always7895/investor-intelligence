#!/usr/bin/env python3
from __future__ import annotations
import json, sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
SCRIPT_DIR = Path(__file__).resolve().parent; ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import core_primitives as cp, sec_ticker_cache  # noqa: E402
OUTPUT_PATH, TICKERS_URL, TICKERS_CACHE, Fetch = ROOT / "data" / "cache" / "company_deep_reports_latest.json", sec_ticker_cache.ORIGIN, ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json", Callable[[str], bytes]; KPI_FIELDS = (("營收年增", "revenue_yoy_pct", True, "quarter_frame"), ("毛利率", "gross_margin_pct", False, "quarter_frame"), ("營業利益率", "operating_margin_pct", False, "quarter_frame"), ("RPO 年增", "rpo_yoy_pct", True, "rpo_as_of"), ("稀釋後股數年增", "dilution_yoy_pct", True, "quarter_frame"), ("資本支出/營收", "capex_share_of_revenue_pct", False, "capex_fy_end"))
def compact_orders(orders: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not orders or orders.get("status") != "DISCLOSED": return None
    pick = lambda f: {k: (r or {}).get(f) for k, r in orders["horizons"].items()}; return {"as_of": orders["rpo_as_of"], "form": orders["form"], "filed": orders["filed"], "coverage_pct": pick("coverage_pct"), "floor_growth_pct": pick("floor_growth_pct")}
def kpis(metrics: Mapping[str, Any], orders: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    out = [{"label": lb, "value": round(float(v), 2) if isinstance(v := metrics.get(key), (int, float)) else None, "unit": "%", "signed": sg, **({"period": str(metrics[pk])[:20]} if metrics.get(pk) else {})} for lb, key, sg, pk in KPI_FIELDS]
    if one_y := (((orders or {}).get("horizons") or {}).get("m12") if (orders or {}).get("status") == "DISCLOSED" else None): out.append({"label": "1Y 已簽約覆蓋", "value": one_y["coverage_pct"], "unit": "%", "signed": False, "period": str(orders["rpo_as_of"])[:20]})
    return out
def ticker_ciks(fetch: Fetch, *, today: date, cache: Path = TICKERS_CACHE, max_age_days: int = 7) -> dict[str, str]:
    raw = None
    try:
        with cache.open("rb") as fh: body = fh.read(sec_ticker_cache.MAX_BYTES + 1)
        acq = sec_ticker_cache.acquired_at(body, cache)
        if (timedelta(0) <= cp.utc_now() - acq <= timedelta(days=max_age_days)) if acq is not None else (today - timedelta(days=max_age_days) <= date.fromtimestamp(cache.stat().st_mtime) <= today): raw = body
    except (OSError, ValueError, UnicodeError): pass
    if raw is None: raw = fetch(TICKERS_URL); acq_b = sec_ticker_cache.acquisition_bytes(raw, cp.utc_now()); cache.parent.mkdir(parents=True, exist_ok=True); sec_ticker_cache.sidecar_path(cache).unlink(missing_ok=True); cache.write_bytes(raw); sec_ticker_cache.sidecar_path(cache).write_bytes(acq_b)
    ex = json.loads(raw); fields = ex["fields"]; return {str(r[fields.index("ticker")]).upper(): str(r[fields.index("cik")]).zfill(10) for r in ex["data"]}
def load_reports(path: Path = OUTPUT_PATH, *, tickers: Sequence[str], max_age_days: int = 7, today: date | None = None) -> dict[str, dict[str, Any]]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if (today or date.today()) - date.fromisoformat(doc["as_of"]) > timedelta(days=max_age_days): return {}
    except (OSError, ValueError, KeyError): return {}
    return {t: {"ticker": t, "name": r["name"], "as_of": r["as_of"], "boundary": r["boundary"], "phase": {"phase": r["phase"]["phase"], "next_review_at": r["phase"].get("next_review_at")}, "sections": [{"title": s["title"], "text": s["text"].replace("\n", " ")[:700]} for s in r["sections"]], "source_references": r["source_references"][:20], "kpis": kpis(r.get("metrics") or {}, r.get("orders")), "orders": compact_orders(r.get("orders"))} for t in tickers if (r := (doc.get("reports") or {}).get(t))}
