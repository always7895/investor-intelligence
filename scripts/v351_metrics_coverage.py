#!/usr/bin/env python3
"""v3.5.1 (M1): read-only coverage of scripts/v351_metrics.py over a companyfacts cache: per metric, n with a value, n with a named reason, N.
usage: v351_metrics_coverage.py FACTS_DIR TICKERS_JSON [PRICES_JSON [UNIVERSE_TICKER ...]]  (FACTS_DIR holds ciks/CIK<10 digits>.json; nothing is written)"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v351_metrics as m  # noqa: E402


def coverage(facts_dir: Path, tickers_json: Path, prices_json: Path | None, only: list[str], today: date) -> dict:
    ciks: dict[str, str] = {}
    for row in json.loads(tickers_json.read_text(encoding="utf-8")).values():
        ciks.setdefault(str(row["ticker"]).upper(), f"CIK{int(row['cik_str']):010d}.json")
    prices = json.loads(prices_json.read_text(encoding="utf-8")) if prices_json else None
    index = {t: (f[3:13], facts_dir / "ciks" / f) for t, f in ciks.items() if (facts_dir / "ciks" / f).is_file()}
    names = [t.upper() for t in only] or sorted(index)
    got = m.build(names, index, prices, today)
    out = {"N": len(names), "metrics": {}}
    for key in m.KEYS:
        values = sum(isinstance(r[key], list) for r in got.values())
        reasons = sum(isinstance(r[key], str) for r in got.values())
        out["metrics"][key] = {"value": values, "reason": reasons, "value_or_reason": values + reasons}
    out["reasons"] = {k: sorted({r[k] for r in got.values() if isinstance(r[k], str)}) for k in m.KEYS}
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    print(json.dumps(coverage(Path(a[0]), Path(a[1]), Path(a[2]) if len(a) > 2 else None, a[3:], date.today()), ensure_ascii=False, indent=1))
