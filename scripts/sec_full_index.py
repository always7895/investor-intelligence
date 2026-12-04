#!/usr/bin/env python3
"""v3.5.1-r F6: every CIK that filed a 10-K, 10-Q, 20-F or 40-F in the last 12 quarters."""
from __future__ import annotations
import gzip, json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
import core_primitives as cp

FORMS, QUARTERS, REFRESH_HOURS = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "20-F", "40-F")), 12, 20.0
URL = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/form.gz"

def quarters(today: date, n: int = QUARTERS) -> list[tuple[int, int]]:
    year, q, out = today.year, (today.month - 1) // 3 + 1, []
    for _ in range(n): out.append((year, q)); year, q = (year - 1, 4) if q == 1 else (year, q - 1)
    return out

quarter_end = lambda year, q: date(year, 3 * q, 1).replace(day=[31, 30, 30, 31][q - 1])

def parse(raw: bytes) -> dict[int, list[Any]]:
    text, out = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("latin-1"), {}
    for line in text.splitlines():
        if len(parts := line.rstrip().rsplit(None, 3)) != 4 or not parts[3].startswith("edgar/"): continue
        head = parts[0].split(None, 1)
        if not head or head[0] not in FORMS or not parts[1].isdigit() or len(parts[2]) != 10 or parts[2][4] != "-": continue
        cik, filed = int(parts[1]), parts[2]
        if cik not in out or filed > out[cik][0]: out[cik] = [filed, head[0], head[1].strip() if len(head) > 1 else ""]
    return out

def _fetched_at(path: Path) -> datetime:
    doc = cp.safe_read_json(path)
    return (cp.parse_utc_iso(doc.get("fetched"), strict_z=True) if isinstance(doc, dict) else None) or datetime.min.replace(tzinfo=timezone.utc)

def coverage_start(cache_dir: Path, today: date, n: int = QUARTERS) -> date | None:
    start = None
    for year, q in quarters(today, n):
        if not isinstance(doc := cp.safe_read_json(cache_dir / f"{year}Q{q}.json"), dict) or "filers" not in doc: break
        start = date(year, 3 * q - 2, 1)
    return start

def load_cached(cache_dir: Path, today: date, n: int = QUARTERS) -> dict[int, dict[str, str]]:
    out: dict[int, dict[str, str]] = {}
    for year, q in reversed(quarters(today, n)):
        if not isinstance(doc := cp.safe_read_json(cache_dir / f"{year}Q{q}.json"), dict) or not isinstance(doc.get("filers"), dict): continue
        try: out.update((int(cik), {"lf": lf, "form": fm, "name": nm}) for cik, (lf, fm, nm) in doc["filers"].items())
        except (ValueError, TypeError): continue
    return out

def refresh(cache_dir: Path, today: date, now: datetime, fetch: Callable[[str], bytes], n: int = QUARTERS) -> dict[str, Any]:
    fetched = failed = 0
    for year, q in quarters(today, n):
        target = cache_dir / f"{year}Q{q}.json"
        if target.is_file():
            at = _fetched_at(target)
            if at.date() > quarter_end(year, q) + timedelta(days=1) or 0 <= (now - at).total_seconds() < REFRESH_HOURS * 3600: continue
        try: filers = parse(fetch(URL.format(year=year, q=q)))
        except (OSError, ValueError, EOFError): failed += 1; continue
        cp.atomic_write_bytes(target, json.dumps({"fetched": cp.utc_iso(now), "filers": {str(c): v for c, v in sorted(filers.items())}}, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), fsync_dir=False)
        fetched += 1
    return {"fetched": fetched, "failed": failed, "cached": sum((cache_dir / f"{y}Q{q}.json").is_file() for y, q in quarters(today, n))}
