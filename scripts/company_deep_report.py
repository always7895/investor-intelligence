#!/usr/bin/env python3
"""Compact company deep report reader/cache interface retained for v3.4.2+ consumers."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import sec_ticker_cache  # noqa: E402

OUTPUT_PATH = ROOT / "data" / "cache" / "company_deep_reports_latest.json"
TICKERS_URL = sec_ticker_cache.ORIGIN
TICKERS_CACHE = ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json"
Fetch = Callable[[str], bytes]

KPI_FIELDS = (
    ("營收年增", "revenue_yoy_pct", True, "quarter_frame"),
    ("毛利率", "gross_margin_pct", False, "quarter_frame"),
    ("營業利益率", "operating_margin_pct", False, "quarter_frame"),
    ("RPO 年增", "rpo_yoy_pct", True, "rpo_as_of"),
    ("稀釋後股數年增", "dilution_yoy_pct", True, "quarter_frame"),
    ("資本支出/營收", "capex_share_of_revenue_pct", False, "capex_fy_end"),
)


def compact_orders(orders: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Coverage and growth floor per horizon for the potential ranking card; None when not computable."""
    if not orders or orders.get("status") != "DISCLOSED":
        return None
    pick = lambda field: {key: (row or {}).get(field) for key, row in orders["horizons"].items()}
    return {
        "as_of": orders["rpo_as_of"],
        "form": orders["form"],
        "filed": orders["filed"],
        "coverage_pct": pick("coverage_pct"),
        "floor_growth_pct": pick("floor_growth_pct"),
    }


def kpis(metrics: Mapping[str, Any], orders: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    out = []
    for label, key, signed, period_key in KPI_FIELDS:
        value = metrics.get(key)
        row: dict[str, Any] = {
            "label": label,
            "value": round(float(value), 2) if isinstance(value, (int, float)) else None,
            "unit": "%",
            "signed": signed,
        }
        if metrics.get(period_key):
            row["period"] = str(metrics[period_key])[:20]
        out.append(row)
    one_year = ((orders or {}).get("horizons") or {}).get("m12") if (orders or {}).get("status") == "DISCLOSED" else None
    if one_year:
        out.append({
            "label": "1Y 已簽約覆蓋",
            "value": one_year["coverage_pct"],
            "unit": "%",
            "signed": False,
            "period": str(orders["rpo_as_of"])[:20],
        })
    return out


def ticker_ciks(fetch: Fetch, *, today: date, cache: Path = TICKERS_CACHE, max_age_days: int = 7) -> dict[str, str]:
    """SEC ticker -> CIK map; matching sidecar age is acquisition-based, else UNVERIFIED."""
    raw = None
    try:
        with cache.open("rb") as handle:
            cached = handle.read(sec_ticker_cache.MAX_BYTES + 1)
        body = cached
        acquired = sec_ticker_cache.acquired_at(body, cache)
        if acquired is not None:
            age = datetime.now(timezone.utc) - acquired
            usable = timedelta(0) <= age <= timedelta(days=max_age_days)
        else:
            modified = date.fromtimestamp(cache.stat().st_mtime)
            usable = today - timedelta(days=max_age_days) <= modified <= today
        if usable:
            raw = body
    except (OSError, ValueError, UnicodeError):
        pass
    if raw is None:
        raw = fetch(TICKERS_URL)
        acquisition = sec_ticker_cache.acquisition_bytes(raw, datetime.now(timezone.utc))
        cache.parent.mkdir(parents=True, exist_ok=True)
        sidecar = sec_ticker_cache.sidecar_path(cache)
        sidecar.unlink(missing_ok=True)
        cache.write_bytes(raw)
        sidecar.write_bytes(acquisition)
    exchange = json.loads(raw)
    fields = exchange["fields"]
    return {str(row[fields.index("ticker")]).upper(): str(row[fields.index("cik")]).zfill(10) for row in exchange["data"]}


def load_reports(
    path: Path = OUTPUT_PATH,
    *,
    tickers: Sequence[str],
    max_age_days: int = 7,
    today: date | None = None,
) -> dict[str, dict[str, Any]]:
    """Compact reports for sealing: only fields the Worker renders; stale or missing files give none."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if (today or date.today()) - date.fromisoformat(document["as_of"]) > timedelta(days=max_age_days):
            return {}
    except (OSError, ValueError, KeyError):
        return {}
    compact = {}
    for ticker in tickers:
        report = (document.get("reports") or {}).get(ticker)
        if not report:
            continue
        compact[ticker] = {
            "ticker": ticker,
            "name": report["name"],
            "as_of": report["as_of"],
            "boundary": report["boundary"],
            "phase": {"phase": report["phase"]["phase"], "next_review_at": report["phase"].get("next_review_at")},
            "sections": [{"title": s["title"], "text": s["text"].replace("\n", " ")[:700]} for s in report["sections"]],
            "source_references": report["source_references"][:20],
            "kpis": kpis(report.get("metrics") or {}, report.get("orders")),
            "orders": compact_orders(report.get("orders")),
        }
    return compact
