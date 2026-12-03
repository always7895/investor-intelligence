#!/usr/bin/env python3
"""v3.5.1-r F6: every CIK that filed a 10-K, 10-Q, 20-F or 40-F in the last 12 quarters, from the EDGAR quarterly full-index (form.gz, one request per quarter).

The current SEC ticker list holds only today's tickers, so names that merged, failed or delisted inside the window are missing from it. This index names them; the ones without
a current ticker become backtest-only members of the PIT universe (scripts/universe_prices.py) and get their companyfacts through the same path as everyone else (v345_collect
`sec_companyfacts`, after the current-ticker pass). Past quarters never change, so each is fetched once and cached; the running quarter is refreshed daily.

shortcut: the index has no ticker, so a historical member's price lookup uses the last ticker the SEC list or the caches ever held for that CIK; with none it is PRICE_MISSING.
"""
from __future__ import annotations

import gzip
import json
import tempfile
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

FORMS = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "20-F", "40-F"))
QUARTERS = 12
URL = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/form.gz"
REFRESH_HOURS = 20.0       # a quarter not yet fetched after it closed is fetched again after this


def quarters(today: date, n: int = QUARTERS) -> list[tuple[int, int]]:
    """The running quarter and the n - 1 before it, newest first."""
    year, q = today.year, (today.month - 1) // 3 + 1
    out = []
    for _ in range(n):
        out.append((year, q))
        year, q = (year - 1, 4) if q == 1 else (year, q - 1)
    return out


def quarter_end(year: int, q: int) -> date:
    return date(year, 3 * q, 1).replace(day=[31, 30, 30, 31][q - 1])


def parse(raw: bytes) -> dict[int, list[Any]]:
    """form.gz (or the plain form.idx) -> {cik: [last filed, form, name]} over the 10-K/10-Q/20-F/40-F rows. A row is `form  name  cik  date  file`; the name may hold spaces."""
    text = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("latin-1")
    out: dict[int, list[Any]] = {}
    for line in text.splitlines():
        parts = line.rstrip().rsplit(None, 3)
        if len(parts) != 4 or not parts[3].startswith("edgar/"):
            continue
        head = parts[0].split(None, 1)
        if not head or head[0] not in FORMS or not parts[1].isdigit() or len(parts[2]) != 10 or parts[2][4] != "-":
            continue
        cik, filed = int(parts[1]), parts[2]
        if cik not in out or filed > out[cik][0]:
            out[cik] = [filed, head[0], head[1].strip() if len(head) > 1 else ""]
    return out


def _atomic_json(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(doc, stream, separators=(",", ":"), ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def _fetched_at(path: Path) -> datetime:
    try:
        return datetime.strptime(json.loads(path.read_text(encoding="utf-8"))["fetched"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (OSError, ValueError, KeyError):
        return datetime.min.replace(tzinfo=timezone.utc)


def coverage_start(cache_dir: Path, today: date, n: int = QUARTERS) -> date | None:
    """First day of the oldest quarter of the unbroken run of cached quarter files that ends at the running quarter (None when even that one is missing): from this day on, every filer of
    a periodic report is in the index. A gap in the middle cuts the coverage there."""
    start = None
    for year, q in quarters(today, n):
        try:
            json.loads((cache_dir / f"{year}Q{q}.json").read_text(encoding="utf-8"))["filers"]
        except (OSError, ValueError, KeyError, TypeError):
            break
        start = date(year, 3 * q - 2, 1)
    return start


def load_cached(cache_dir: Path, today: date, n: int = QUARTERS) -> dict[int, dict[str, str]]:
    """{cik: {"lf", "form", "name"}} from the quarter files on disk (no request), latest filing of each CIK over the `n` quarters (12 for the collector, more for the research run)."""
    out: dict[int, dict[str, str]] = {}
    for year, q in reversed(quarters(today, n)):   # oldest first, so a later quarter overwrites
        try:
            doc = json.loads((cache_dir / f"{year}Q{q}.json").read_text(encoding="utf-8"))
            filers = [(int(cik), {"lf": lf, "form": form, "name": name}) for cik, (lf, form, name) in doc["filers"].items()]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue   # an unreadable or older-schema quarter file counts as missing
        out.update(filers)
    return out


def refresh(cache_dir: Path, today: date, now: datetime, fetch: Callable[[str], bytes], n: int = QUARTERS) -> dict[str, Any]:
    """Fetch the quarters that are missing (and the running one once a day); a failed quarter is skipped, the others still count. Returns {"fetched", "failed", "cached"}.
    `fetch` is the caller's rate-limited, SEC-locked GET; sec_lock.SecLockBusy is not caught here."""
    fetched = failed = 0
    for year, q in quarters(today, n):
        target = cache_dir / f"{year}Q{q}.json"
        if target.is_file():
            at = _fetched_at(target)
            if at.date() > quarter_end(year, q) + timedelta(days=1):   # fetched after the quarter closed: complete, never changes. One fetched mid-quarter is fetched again.
                continue
            if 0 <= (now - at).total_seconds() < REFRESH_HOURS * 3600:
                continue
        try:
            filers = parse(fetch(URL.format(year=year, q=q)))
        except (OSError, ValueError, EOFError):
            failed += 1
            continue
        _atomic_json(target, {"fetched": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "filers": {str(c): v for c, v in sorted(filers.items())}})
        fetched += 1
    return {"fetched": fetched, "failed": failed, "cached": sum((cache_dir / f"{y}Q{q}.json").is_file() for y, q in quarters(today, n))}
