#!/usr/bin/env python3
"""v5.2 streaming SEC bulk companyfacts.zip download, zip-bomb validation, canonical FPI lock, and resumable ingest."""
from __future__ import annotations
import hashlib, json, os, re, sqlite3, time, urllib.error, urllib.request, zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping
from urllib.parse import urlparse
import core_primitives as cp, global_pit_store as gps, pit_store, ranking_write_policy as policy, sec_contact_headers as sch, v345_sec_lock as sec_lock, v351_metrics as m351
SEC_BULK_URL, ALLOWED_HOSTS = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip", frozenset(("www.sec.gov", "data.sec.gov"))
BULK_LOCK_REL, MANIFEST_NAME, ZIP_NAME = "data/v342-publication/sec-bulk-download.lock", "manifest.v1.json", "companyfacts.zip"
MAX_ZIP_BYTES, MAX_MEMBERS, MAX_MEMBER_BYTES, MAX_RATIO, MAX_TOTAL_UNCOMPRESSED = 2_500_000_000, 30_000, 256 * 1024 * 1024, 300.0, 40 * 1024 ** 3
CHUNK_BYTES, WAL_BATCH, CURSOR_CHECKPOINT_EVERY = 1024 * 1024, 5_000, 500
CIK_MEMBER_RE, CCY_RE, FPI_CURRENCY = re.compile(r"^CIK(\d{10})\.json$"), re.compile(r"^[A-Z]{3}$"), {"TSM": "TWD", "ASX": "TWD", "CCJ": "CAD"}
_bad_https = lambda u: (p := urlparse(u)).scheme != "https" or p.hostname not in ALLOWED_HOSTS or p.port not in (None, 443) or bool(p.username or p.password)
class _SecBulkRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _bad_https(newurl): raise ValueError("SEC_BULK_REDIRECT_REFUSED")
        return super().redirect_request(req, fp, code, msg, headers, newurl)
@contextmanager
def sec_bulk_lock(lock_file: Path, *, wait_seconds: float = 0.0, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> Iterator[None]:
    """Acquire dedicated non-blocking bulk lock separate from sec-fair-access.lock."""
    lp = Path(lock_file); policy._safe_path(lp); lp.parent.mkdir(parents=True, exist_ok=True); deadline = clock_fn() + max(0.0, float(wait_seconds))
    while True:
        holder = policy._locked(lp)
        try: holder.__enter__(); break
        except OSError:
            if clock_fn() >= deadline: raise sec_lock.SecLockBusy("SEC_BULK_LOCK_BUSY") from None
            sleep_fn(0.05)
    try: yield
    finally: holder.__exit__(None, None, None)
def download_companyfacts_zip(dest_dir: Path, *, url: str = SEC_BULK_URL, opener: Any = None, force: bool = False, lock_path: Path | None = None, wait_seconds: float = 0.0, headers: dict[str, str] | None = None) -> dict[str, Any]:
    """Conditionally stream SEC companyfacts.zip into dest_dir using 1 MiB chunks and atomic rename."""
    dest = Path(os.path.abspath(dest_dir)); cp.assert_no_reparse(dest, check_file=False, err="SEC_BULK_UNSAFE_PATH")
    if _bad_https(url) or urlparse(url).fragment: raise ValueError("SEC_BULK_URL_REFUSED")
    dest.mkdir(parents=True, exist_ok=True); zpath, mpath, part = dest / ZIP_NAME, dest / MANIFEST_NAME, dest / (ZIP_NAME + ".part")
    manifest = m if isinstance(m := cp.safe_read_json(mpath, {}), dict) else {}
    with sec_bulk_lock(lock_path or dest / "sec-bulk-download.lock", wait_seconds=wait_seconds):
        req_headers = dict(headers if headers is not None else sch.sec_identity_headers())
        if zpath.is_file() and not force:
            if manifest.get("etag"): req_headers["If-None-Match"] = str(manifest["etag"])
            if manifest.get("last_modified"): req_headers["If-Modified-Since"] = str(manifest["last_modified"])
        op, req = opener or urllib.request.build_opener(_SecBulkRedirect()), urllib.request.Request(url, headers=req_headers)
        try: resp = op.open(req, timeout=60)
        except urllib.error.HTTPError as err:
            if err.code == 304: return {"status": "NOT_MODIFIED", "zip_path": str(zpath), "manifest": manifest}
            raise
        if getattr(resp, "status", None) == 304: return {"status": "NOT_MODIFIED", "zip_path": str(zpath), "manifest": manifest}
        hasher, size = hashlib.sha256(), 0
        try:
            with part.open("wb") as fh:
                while chunk := resp.read(CHUNK_BYTES):
                    if (size := size + len(chunk)) > MAX_ZIP_BYTES: raise ValueError("SEC_BULK_ZIP_TOO_LARGE")
                    hasher.update(chunk); fh.write(chunk)
            digest, r_hdrs = hasher.hexdigest(), getattr(resp, "headers", {}) or {}; os.replace(part, zpath)
        except Exception: part.unlink(missing_ok=True); raise
        finally:
            if hasattr(resp, "close"): resp.close()
        same_zip = manifest.get("sha256") == digest
        new_m = {"schema": "SEC_BULK_MANIFEST_V1", "etag": r_hdrs.get("ETag") or r_hdrs.get("etag"), "last_modified": r_hdrs.get("Last-Modified") or r_hdrs.get("last-modified"), "sha256": digest, "size_bytes": size, "downloaded_at": cp.utc_iso(), "cursor_cik": int(manifest.get("cursor_cik") or 0) if same_zip else 0, "ingested": int(manifest.get("ingested") or 0) if same_zip else 0, "completed": bool(manifest.get("completed")) if same_zip else False}
        cp.atomic_write_json(mpath, new_m, fsync_dir=False); return {"status": "DOWNLOADED", "size_bytes": size, "sha256": digest, "zip_path": str(zpath), "manifest": new_m}
def validate_zip_member(info: zipfile.ZipInfo) -> int:
    """Enforce filename allowlist, anti-traversal, anti-symlink, and compression-ratio bounds on ZipInfo."""
    name = info.filename
    if not name or name.startswith(("/", "\\")) or "\\" in name or ":" in name or ".." in name.split("/"): raise ValueError(f"ZIP_PATH_TRAVERSAL:{name[:60]}")
    if (info.external_attr >> 16) & 0o170000 == 0o120000: raise ValueError(f"ZIP_SYMLINK_FORBIDDEN:{name[:60]}")
    if not (m := CIK_MEMBER_RE.fullmatch(name)): raise ValueError(f"ZIP_MEMBER_NAME_INVALID:{name[:60]}")
    if info.file_size < 0 or info.file_size > MAX_MEMBER_BYTES: raise ValueError(f"ZIP_MEMBER_TOO_LARGE:{name}")
    if info.compress_size < 0 or (info.compress_size == 0 and info.file_size > 0) or (info.compress_size > 0 and info.file_size / info.compress_size > MAX_RATIO): raise ValueError(f"ZIP_BOMB_RATIO_EXCEEDED:{name}")
    return int(m.group(1))
def canonical_fpi_currency(facts: dict[str, Any], ticker: str | None = None) -> tuple[str, list[str]]:
    """Select primary reporting currency without mixing convenience USD translation into non-USD FPI series."""
    froot, by_end, units_seen = ((facts or {}).get("facts") or {}), {}, set()
    for tax, tags in (("us-gaap", m351.TAGS["rev"]), ("ifrs-full", m351.IFRS_TAGS["rev"])):
        for tag in tags:
            for unit, rows in ((froot.get(tax) or {}).get(tag) or {}).get("units", {}).items():
                if isinstance(unit, str) and CCY_RE.fullmatch(unit) and isinstance(rows, list):
                    for r in rows:
                        if isinstance(r, dict) and r.get("form") in m351.FORMS and r.get("end") and "start" in r and cp.finite_float(r.get("val")) is not None:
                            units_seen.add(unit); by_end.setdefault(str(r["end"]), set()).add(unit)
    pinned, mixed = FPI_CURRENCY.get(str(ticker or "").strip().upper()), any(len(cs) > 1 for cs in by_end.values())
    return (pinned if (pinned and (pinned in units_seen or not units_seen)) else (m351.unit_of(facts) if facts else "USD")), (["CURRENCY_MIX_QUARANTINE"] if mixed else [])
def _extract_pit_rows(facts: dict[str, Any], sym: str, ccy: str, floor_iso: str, obs_utc: str) -> list[dict[str, Any]]:
    rows_out, froot = [], (facts or {}).get("facts") or {}
    for kind, g_tags, i_tags in (("TotalRevenue", m351.TAGS["rev"], m351.IFRS_TAGS["rev"]), ("GrossProfit", m351.TAGS["gp"], m351.IFRS_TAGS["gp"])):
        for tax, tags in (("us-gaap", g_tags), ("ifrs-full", i_tags)):
            for tag in tags:
                for r in (((froot.get(tax) or {}).get(tag) or {}).get("units") or {}).get(ccy) or []:
                    if not (isinstance(r, dict) and r.get("form") in m351.FORMS and cp.canonical_day(end := r.get("end")) and cp.canonical_day(filed := r.get("filed")) and end >= floor_iso and filed >= end and cp.canonical_day(st := r.get("start")) and (val := cp.finite_float(r.get("val"))) is not None): continue
                    days = (date.fromisoformat(end) - date.fromisoformat(st)).days
                    if metric := (f"quarterly{kind}" if 75 <= days <= 115 else (f"annual{kind}" if 330 <= days <= 385 else None)):
                        rows_out.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "observed_at_utc": obs_utc, "value": val, "ccy": ccy, "tier": 1, "source_id": "sec-edgar-bulk"})
    return rows_out
def _read_member_bounded(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    buf, total = bytearray(), 0
    with zf.open(info, "r") as stream:
        while chunk := stream.read(CHUNK_BYTES):
            if (total := total + len(chunk)) > MAX_MEMBER_BYTES: raise ValueError(f"ZIP_MEMBER_ACTUAL_SIZE_EXCEEDED:{info.filename}")
            if (info.compress_size == 0 and total > 0) or (info.compress_size > 0 and total / info.compress_size > MAX_RATIO): raise ValueError(f"ZIP_BOMB_RATIO_EXCEEDED:{info.filename}")
            buf.extend(chunk)
    return bytes(buf)
def stream_ingest_zip(zip_path: Path, pit_dir: Path, *, pit_conn: sqlite3.Connection | None = None, manifest_path: Path | None = None, cik_symbols: Mapping[int, str] | None = None, today: date | None = None, max_members: int | None = None, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, force: bool = False) -> dict[str, Any]:
    """Stream companyfacts.zip member-by-member into sec_pit and batched global_pit.sqlite with resume cursor."""
    zpath = Path(os.path.abspath(zip_path)); cp.assert_no_reparse(zpath, err="SEC_BULK_UNSAFE_PATH")
    day, obs_utc = (today or datetime.now(timezone.utc).date()), cp.utc_iso()
    mdoc = m if isinstance(m := (cp.safe_read_json(manifest_path, {}) if manifest_path else {}), dict) else {}
    fresh_run = force or mdoc.get("completed") is True; cursor_cik, base_ingested = (0, 0) if fresh_run else (int(mdoc.get("cursor_cik") or 0), int(mdoc.get("ingested") or 0))
    processed, written, failed, quarantined, batch, floor_iso = 0, 0, 0, 0, [], (day - timedelta(days=int(365.25 * pit_store.WINDOW_YEARS))).isoformat()
    with zipfile.ZipFile(zpath, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS: raise ValueError("ZIP_MEMBER_COUNT_EXCEEDED")
        pairs = sorted((validate_zip_member(i), i) for i in infos)
        if sum(i.file_size for _, i in pairs) > MAX_TOTAL_UNCOMPRESSED: raise ValueError("ZIP_TOTAL_SIZE_EXCEEDED")
        mtime_ns, total_members, hit_limit = zpath.stat().st_mtime_ns, len(pairs), False
        for cik, info in pairs:
            if cik <= cursor_cik: continue
            if (max_members is not None and processed >= max_members) or (deadline is not None and clock_fn() >= deadline): hit_limit = True; break
            raw = _read_member_bounded(zf, info)
            try:
                doc = json.loads(raw.decode("utf-8"))
                if not isinstance(doc, dict) or (doc.get("cik") is not None and int(doc["cik"]) != cik): raise ValueError("SEC_COMPANYFACTS_CIK_MISMATCH")
                pit_store.write(pit_dir, pit_store.record(doc, cik, day, mtime_ns)); written += 1
                sym = (cik_symbols.get(cik) if cik_symbols else None) or doc.get("ticker") or f"CIK{cik:010d}"
                ccy, qflags = canonical_fpi_currency(doc, str(sym)); quarantined += int(bool(qflags))
                if pit_conn is not None:
                    batch.extend(_extract_pit_rows(doc, str(sym).upper(), ccy, floor_iso, obs_utc))
                    if len(batch) >= WAL_BATCH: gps.upsert_fundamentals(pit_conn, batch); batch.clear()
            except (ValueError, UnicodeError, TypeError, KeyError): failed += 1
            processed += 1; cursor_cik = cik
            if manifest_path and processed % CURSOR_CHECKPOINT_EVERY == 0: cp.atomic_write_json(manifest_path, {**mdoc, "cursor_cik": cursor_cik, "ingested": base_ingested + processed, "completed": False}, fsync_dir=False)
        if pit_conn is not None and batch: gps.upsert_fundamentals(pit_conn, batch); batch.clear()
    completed = not hit_limit
    if manifest_path: cp.atomic_write_json(manifest_path, {**mdoc, "cursor_cik": cursor_cik, "ingested": base_ingested + processed, "completed": completed, "last_ingest_at": obs_utc}, fsync_dir=False)
    return {"status": "OK" if completed else "PARTIAL", "total_members": total_members, "processed": processed, "written": written, "failed": failed, "currency_quarantined": quarantined, "cursor_cik": cursor_cik, "completed": completed}