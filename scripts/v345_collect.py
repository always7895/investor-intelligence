#!/usr/bin/env python3
"""v3.4.5 (T02) off-slot hourly collector runner."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.request
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import core_primitives as cp  # noqa: E402
import v342_cadence as cadence  # noqa: E402
import v345_sec_lock as sec_lock  # noqa: E402

CACHE_SCHEMA = "V345_OFFSLOT_CACHE_V1"
MAX_SEC_RPS, DEFAULT_SEC_RPS, DEFAULT_SEC_BATCH_SIZE = 8.0, 6.5, 250
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_TICKERS_EXCHANGE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SEC_MAX_PAYLOAD_BYTES, SEC_CACHE_MAX_BYTES, SEC_CACHE_MAX_AGE_DAYS, SEC_LOCK_WAIT_SECONDS = 32 * 1024 * 1024, 4 * 1024 ** 3, 30.0, 60.0
ALLOWED_SEC_HOSTS, COMPANYFACTS_CACHE_DIRNAME = frozenset(("www.sec.gov", "data.sec.gov")), "Cache"
SUBPROCESS_COLLECTORS = ("macro_industry", "public_events", "zh_names", "identity_shards")
COLLECTOR_DEADLINE_SECONDS, DEGRADED_RETRY_HOURS = (cadence.COLLECTOR_TASK_LIMIT_MINUTES - 5) * 60.0, 24.0
NONUS_MAX_RPS, NONUS_MAX_REQUESTS, NONUS_6K_LOOKBACK_DAYS, NONUS_INDEX_FILES_PER_FILING = 2.0, 250, 800, 3
NONUS_COVER_MAX_BYTES, NONUS_QUARTERS_WANTED, NONUS_ISSUER_REQUESTS = 40_000, 8, 90
_TWSE, _TPEX = ("twse_openapi_public", "TW", "TWSE_OPENAPI"), ("tpex_openapi_public", "TW", "TPEX_OPENAPI")
GATE_CLAIMS: dict[str, tuple[tuple[str, str, str, str], ...]] = {
    "macro_industry": (("bls_public_data_ppi", "US", "BLS_PUBLIC_API", "macro_ppi_series"), (*_TWSE, "issuer_monthly_revenue"), (*_TPEX, "issuer_monthly_revenue")),
    "public_events": ((*_TWSE, "exchange_notice_metadata"), (*_TPEX, "exchange_notice_metadata")),
    "zh_names": (("wikidata_zh_labels", "GLOBAL", "WIKIDATA_SPARQL", "issuer_zh_names"),),
    "identity_shards": ((*_TWSE, "listing_directory"), (*_TPEX, "listing_directory")),
    "nonus_revenue": ((*_TWSE, "issuer_monthly_revenue"), (*_TPEX, "issuer_monthly_revenue")),
    "nonsec_fundamentals": (("yahoo_finance_fundamentals_timeseries", "GLOBAL", "YAHOO_FUNDAMENTALS_TIMESERIES", "issuer_fundamentals_timeseries"),),
}
COLLECTOR_SPECS: dict[str, dict[str, Any]] = {
    "macro_industry": {"refresh_hours": 20.0, "max_age_hours": 24.0, "timeout_seconds": 600},
    "public_events": {"refresh_hours": 6.0, "max_age_hours": 24.0, "timeout_seconds": 480},
    "zh_names": {"refresh_hours": 168.0, "max_age_hours": 192.0, "timeout_seconds": 600},
    "identity_shards": {"refresh_hours": 168.0, "max_age_hours": 192.0, "timeout_seconds": 480},
    "sec_companyfacts": {"refresh_hours": 1.0, "max_age_hours": 168.0, "timeout_seconds": 900},
    "nonus_revenue": {"refresh_hours": 20.0, "max_age_hours": 72.0, "timeout_seconds": 900},
    "nonsec_fundamentals": {"refresh_hours": 1.0, "max_age_hours": 96.0, "timeout_seconds": 600},
    "prices_fx": {"refresh_hours": 20.0, "max_age_hours": 96.0, "timeout_seconds": 900},
    "leopold_13f": {"refresh_hours": 20.0, "max_age_hours": 96.0, "timeout_seconds": 900},
    "sec_filings": {"refresh_hours": 20.0, "max_age_hours": 72.0, "timeout_seconds": 900},
    "sec_universe": {"refresh_hours": 1.0, "max_age_hours": 240.0, "timeout_seconds": 2700},
    "universe_prices": {"refresh_hours": 1.0, "max_age_hours": 72.0, "timeout_seconds": 900},
    "news_radar": {"refresh_hours": 0.75, "max_age_hours": 12.0, "timeout_seconds": 600},
}
COLLECTOR_ORDER = (
    "macro_industry", "public_events", "zh_names", "identity_shards", "sec_companyfacts",
    "nonus_revenue", "prices_fx", "nonsec_fundamentals", "leopold_13f", "sec_filings",
    "news_radar", "universe_prices", "sec_universe",
)
_NAME_RE, _CIK_FILE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$"), re.compile(r"^CIK(\d{10})\.json$")
STALL_FAILED_RUNS, PIT_FAIL_CAP, PIT_QUARANTINE_RUNS, PIT_QUARANTINE_DAYS, STALL_RECORDS_HOURS = 3, 200, 3, 7, 6.0
UNIVERSE_RECORD_MAX_AGE_DAYS, UNIVERSE_SAVE_EVERY, UNIVERSE_FAILURES_MAX, UNIVERSE_TEXT_DOCS = 7.0, 400, 3, ("10-K", "10-K405", "10-KT", "10-K/A")
UNIVERSE_PRICES_MAX_NAMES, UNIVERSE_PRICES_MAX_SECONDS, UNIVERSE_PRICES_MIN_INTERVAL = 400, 900.0, 0.6
UNIVERSE_PRICES_TERMINAL_PER_RUN, UNIVERSE_PRICES_UNIVERSE_DAYS, UNIVERSE_PRICES_SAVE_EVERY, UNIVERSE_PRICES_CANDIDATE_CAP = 150, 7, 100, 1000
NONSEC_FUND_MAX_RPS, NONSEC_MAX_STORED_SYMBOLS, GLOBAL_PRICES_BATCH_PER_RUN, NONSEC_FUND_BATCH_PER_RUN, PRICES_FX_MIN_SECONDS, COLLECTOR_SAFE_STOP_SECONDS = 1.0, 2000, 120, 75, 300.0, 1650.0
NONSEC_PIT_COMMIT_EVERY = 25
LEOPOLD_13F_MIN_SECONDS, LEOPOLD_13F_MAX_REQUESTS, LEOPOLD_13F_MAX_RPS, LEOPOLD_13F_RETRY_HOURS = 300.0, 400, 4.0, 6.0
SEC_FILINGS_MIN_SECONDS, SEC_FILINGS_MAX_REQUESTS, SEC_FILINGS_FAILURES_MAX = 120.0, 800, 3
_FPI_CURRENCY = {"TSM": "TWD", "ASX": "TWD", "CCJ": "CAD"}

def _utc_now() -> datetime: return cp.utc_now(floor_sec=True)
def _iso(dt: datetime) -> str: return cp.utc_iso(dt)
def _parse_utc(raw: Any) -> datetime | None: return cp.parse_utc_iso(raw, strict_z=True)
def _canon_bytes(value: Any) -> bytes: return cp.canon_bytes(value)
def _sha256_bytes(raw: bytes) -> str: return cp.sha256_hex(raw)
def _assert_inside(root: Path, target: Path) -> Path: return cp.assert_inside(root, target)
def atomic_write_bytes(path: Path, raw: bytes) -> None: cp.atomic_write_bytes(path, raw)
def atomic_write_json(path: Path, value: Any) -> None: atomic_write_bytes(path, _canon_bytes(value) + b"\n")
def companyfacts_cache_dir(root: Path) -> Path: return Path(root).resolve().parent / COMPANYFACTS_CACHE_DIRNAME / "sec_companyfacts"

def _sec_base_dir(runtime: Path, cache_dir: Path | None) -> Path:
    base_dir = Path(cache_dir).resolve() if cache_dir is not None else companyfacts_cache_dir(runtime)
    if base_dir == runtime or runtime in base_dir.parents: raise ValueError("SEC_CACHE_INSIDE_RUNTIME")
    return base_dir

def prune_companyfacts_cache(ciks_dir: Path, entries: dict[str, Any], now: datetime, *, max_bytes: int = SEC_CACHE_MAX_BYTES, max_age_days: float = SEC_CACHE_MAX_AGE_DAYS, keep: frozenset[str] = frozenset()) -> dict[str, int]:
    rows = sorted(((item.stat().st_mtime, item.stat().st_size, item, m.group(1)) for item in Path(ciks_dir).iterdir() if (m := _CIK_FILE_RE.fullmatch(item.name)) and item.is_file() and not item.is_symlink()), key=lambda r: r[0])
    now_ts, removed_age, removed_size, kept = now.timestamp(), 0, 0, []
    for row in rows:
        if now_ts - row[0] > max_age_days * 86400.0: row[2].unlink(); entries.pop(row[3], None); removed_age += 1
        else: kept.append(row)
    total = sum(row[1] for row in kept)
    for row in kept:
        if total <= max_bytes: break
        if row[3] in keep: continue
        row[2].unlink(); entries.pop(row[3], None); total -= row[1]; removed_size += 1
    return {"removed_age": removed_age, "removed_size": removed_size, "bytes": max(total, 0)}

def cache_path(root: Path, name: str) -> Path:
    if not _NAME_RE.fullmatch(name): raise ValueError("OFFSLOT_COLLECTOR_NAME_INVALID")
    return _assert_inside(root, Path(root) / "data" / "cache" / name / "latest.json")

def write_stamped_cache(root: Path, name: str, payload: Any, *, now: datetime | None = None, max_age_hours: float | None = None, source_meta: dict[str, Any] | None = None) -> Path:
    age_limit = float(max_age_hours if max_age_hours is not None else COLLECTOR_SPECS.get(name, {}).get("max_age_hours", 24.0))
    if age_limit <= 0: raise ValueError("OFFSLOT_MAX_AGE_INVALID")
    envelope: dict[str, Any] = {"schema": CACHE_SCHEMA, "collector": name, "collected_at": _iso(now or _utc_now()), "max_age_hours": age_limit, "payload_sha256": _sha256_bytes(_canon_bytes(payload)), "payload": payload}
    if source_meta is not None: envelope["meta"] = source_meta
    target = cache_path(root, name); atomic_write_json(target, envelope); return target

def load_fresh_cache(root: Path, name: str, now: datetime | None = None, *, max_age_hours: float | None = None, ignore_age: bool = False) -> dict[str, Any] | None:
    try:
        target = cache_path(root, name)
        if not target.is_file(): return None
        doc = json.loads(target.read_bytes().decode("utf-8"))
        if not isinstance(doc, dict) or doc.get("schema") != CACHE_SCHEMA or doc.get("collector") != name or "payload" not in doc: return None
        collected, declared_age = _parse_utc(doc.get("collected_at")), doc.get("max_age_hours")
        if collected is None or not isinstance(declared_age, (int, float)) or isinstance(declared_age, bool) or declared_age <= 0: return None
        effective = float(declared_age) if max_age_hours is None else min(float(declared_age), float(max_age_hours))
        age_sec = ((now or _utc_now()).astimezone(timezone.utc) - collected).total_seconds()
        if effective <= 0 or age_sec < -300 or (not ignore_age and age_sec > effective * 3600.0): return None
        return doc if isinstance(doc.get("payload_sha256"), str) and doc["payload_sha256"] == _sha256_bytes(_canon_bytes(doc["payload"])) else None
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        return None

def _doc_cache_path(root: Path, name: str) -> Path:
    return cache_path(root, "prices") if name == "prices_fx" else _assert_inside(root, Path(root) / "data" / "cache" / "leopold_13f_t10_latest.json")

def _near_seal_slot(ref_now: datetime, elapsed_sec: float = 0.0, lead_minutes: float = 15.0) -> bool:
    cur = cadence.utc(ref_now) + timedelta(seconds=max(0.0, elapsed_sec))
    base = cur.replace(hour=0, minute=0, second=0, microsecond=0)
    return any(0.0 < ((base + timedelta(days=d, hours=h)) - cur).total_seconds() < lead_minutes * 60.0 for d in (0, 1) for h in cadence.UTC_SLOTS)

def _safe_stop(started: list[float | None] | float, ref_now: datetime, clock_fn: Callable[[], float], deadline: float | None = None, *, cur: float | None = None) -> bool:
    cur = clock_fn() if cur is None else cur
    if isinstance(started, list):
        if started[0] is None: started[0] = cur
        base_t = started[0]
    else:
        base_t = started
    elapsed = cur - base_t
    return elapsed >= COLLECTOR_SAFE_STOP_SECONDS or (deadline is not None and cur >= deadline) or _near_seal_slot(ref_now, elapsed)

def _is_http_429(err: BaseException) -> bool:
    return (isinstance(err, urllib.error.HTTPError) and err.code == 429) or getattr(err, "code", None) == 429 or (isinstance(err, RuntimeError) and "429" in str(err))

def stall_next(prev: Any, now: datetime, failed: int, records: int, busy: bool) -> dict[str, Any]:
    prev = prev if isinstance(prev, dict) else {}
    streak = int(prev.get("failed_streak") or 0)
    since = prev.get("records_since") if prev.get("records") == records and _parse_utc(prev.get("records_since")) else _iso(now)
    return {"failed_streak": streak + 1 if failed > 0 else (streak if busy else 0), "records": records, "records_since": since}

def fail_reason(err: BaseException) -> tuple[str, bool]:
    if isinstance(err, urllib.error.HTTPError): return f"HTTP_{err.code}", not (400 <= err.code < 500 and err.code not in (403, 429))
    return type(err).__name__, isinstance(err, OSError)

def fail_record(fails: dict[str, Any], key: str, reason: str, retryable: bool, now: datetime) -> None:
    day, old = now.date().isoformat(), fails.get(key)
    if isinstance(old, dict) and old.get("reason") == reason: fails[key] = {"reason": reason, "first": old.get("first", day), "last": day, "count": int(old.get("count") or 0) + 1, "retry": retryable}
    else: fails[key] = {"reason": reason, "first": day, "last": day, "count": 1, "retry": retryable}
    for k in sorted(fails, key=lambda k: (not fails[k].get("retry", True), str(fails[k].get("last"))))[: max(0, len(fails) - PIT_FAIL_CAP)]: del fails[k]

def fail_quarantined(rec: Any) -> bool:
    return isinstance(rec, dict) and int(rec.get("count") or 0) >= PIT_QUARANTINE_RUNS and not rec.get("retry", True)

def stale_lines(root: Path, now: datetime) -> list[str]:
    payload = ((load_fresh_cache(root, "sec_companyfacts", now, ignore_age=True) or {}).get("payload")) or {}
    stall = payload.get("stall")
    if not isinstance(stall, dict): return []
    out = [f"STALE sec_companyfacts: failed > 0 for {stall['failed_streak']} consecutive runs"] if int(stall.get("failed_streak") or 0) >= STALL_FAILED_RUNS else []
    since = _parse_utc(stall.get("records_since"))
    if since and (now - since).total_seconds() >= STALL_RECORDS_HOURS * 3600.0 and int(stall.get("records") or 0) + int(payload.get("quarantined_uncovered") or 0) < int(payload.get("universe_count") or 0):
        out.append(f"STALE sec_companyfacts: PIT records unchanged at {stall.get('records')} of {payload.get('universe_count')} for {STALL_RECORDS_HOURS:g} h or more")
    return out

def _doc_fresh_within(target: Path, now: datetime, hours: float, *, allow_future: bool = False) -> bool:
    try: stamp = _parse_utc(json.loads(target.read_text(encoding="utf-8")).get("generated_at"))
    except (OSError, ValueError): return False
    lo = -300.0 if allow_future else 0.0
    return stamp is not None and lo <= (now - stamp).total_seconds() < hours * 3600.0

def offline_fresh(root: Path, name: str, now: datetime) -> bool:
    if name not in ("prices_fx", "leopold_13f"): return load_fresh_cache(root, name, now) is not None
    return _doc_fresh_within(_doc_cache_path(root, name), now, COLLECTOR_SPECS[name]["max_age_hours"], allow_future=True)

def _is_fresh_for_refresh(root: Path, name: str, now: datetime, refresh_hours: float) -> bool:
    return refresh_hours > 0 and load_fresh_cache(root, name, now, max_age_hours=refresh_hours) is not None

class SecRateLimiter:
    """Strict <= 8 req/s rate limiter for SEC EDGAR fair access (default 6.5 req/s)."""
    def __init__(self, max_rps: float = DEFAULT_SEC_RPS, *, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        if isinstance(max_rps, bool) or not isinstance(max_rps, (int, float)) or max_rps <= 0 or max_rps > MAX_SEC_RPS: raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
        self.max_rps, self.min_interval = float(max_rps), 1.0 / float(max_rps)
        self._clock, self._sleep, self._last_at, self.requests = clock_fn, sleep_fn, None, 0

    def acquire(self) -> float:
        now, waited = self._clock(), 0.0
        if self._last_at is not None and (gap := self.min_interval - (now - self._last_at)) > 0:
            self._sleep(gap); waited, now = gap, self._clock()
        self._last_at = now; self.requests += 1; return waited

def _collector_env() -> dict[str, str]:
    env = dict(os.environ) | {"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    for var in ("SEC_CONTACT_EMAIL", "SEC_CORE_USER_AGENT", "SEC_USER_AGENT"):
        if not env.get(var):
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key: val, _ = winreg.QueryValueEx(key, var)
                if isinstance(val, str) and val: env[var] = val
            except (ImportError, OSError, ValueError): pass
    return env

def _run_subprocess(cmd: list[str], cwd: Path, timeout: int, env: dict[str, str]) -> int:
    return subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=timeout, env=env).returncode

def _run_subproc_collector(root: Path, now: datetime, name: str, rel_native: str, script: str, prefix_args: tuple[str, ...], count_key: str | None, *, runner: Callable[[list[str], Path, int, dict[str, str]], int], force: bool) -> dict[str, Any]:
    spec = COLLECTOR_SPECS[name]
    if not force and _is_fresh_for_refresh(root, name, now, spec["refresh_hours"]): return {"collector": name, "status": "SKIPPED_FRESH"}
    native = _assert_inside(root, root / rel_native); native.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-B", str(root / "scripts" / script), *prefix_args, "--if-older-than-hours", "0" if force else str(spec["refresh_hours"]), "--output", str(native)]
    if (code := runner(cmd, root, int(spec["timeout_seconds"]), _collector_env())) != 0 or not native.is_file(): return {"collector": name, "status": "FAILED", "exit_code": code}
    payload = json.loads(native.read_bytes().decode("utf-8"))
    write_stamped_cache(root, name, payload, now=now, max_age_hours=spec["max_age_hours"], source_meta={"native_relative": rel_native})
    res: dict[str, Any] = {"collector": name, "status": "OK"}
    if count_key: res[count_key] = len(payload.get(count_key, {} if count_key == "names" else []))
    return res

def collect_macro_industry(root: Path, now: datetime, *, runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess, force: bool = False) -> dict[str, Any]:
    return _run_subproc_collector(root, now, "macro_industry", "data/v342-macro/industry_rotation_latest.json", "industry_rotation.py", ("--refresh",), None, runner=runner, force=force)

def collect_public_events(root: Path, now: datetime, *, runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess, force: bool = False) -> dict[str, Any]:
    return _run_subproc_collector(root, now, "public_events", "data/cache/public_event_research_latest.json", "public_event_research.py", ("--refresh-sec",), "events", runner=runner, force=force)

def collect_zh_names(root: Path, now: datetime, *, runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess, force: bool = False) -> dict[str, Any]:
    return _run_subproc_collector(root, now, "zh_names", "data/cache/zh_names_latest.json", "build_zh_names.py", (), "names", runner=runner, force=force)

def collect_identity_shards(root: Path, now: datetime, *, runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess, force: bool = False) -> dict[str, Any]:
    spec, cached = COLLECTOR_SPECS["identity_shards"], load_fresh_cache(root, "identity_shards", now)
    degraded_before = bool(cached and cached["payload"].get("degraded"))
    if not force and _is_fresh_for_refresh(root, "identity_shards", now, DEGRADED_RETRY_HOURS if degraded_before else spec["refresh_hours"]): return {"collector": "identity_shards", "status": "SKIPPED_FRESH"}
    native = _assert_inside(root, root / "data" / "cache" / "identity_shards_latest.json"); native.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-B", str(root / "scripts" / "build_identity_shards.py"), "--weekly", "--if-older-than-hours", str(spec["refresh_hours"]), "--output", str(native)]
    if (code := runner(cmd, root, int(spec["timeout_seconds"]), _collector_env())) not in (0, 2) or not native.is_file(): return {"collector": "identity_shards", "status": "FAILED", "exit_code": code}
    doc = json.loads(native.read_bytes().decode("utf-8"))
    meta = {"schema": doc.get("schema"), "generated_at": doc.get("generated_at"), "records": doc.get("records", 0), "symbol_shards": len(doc.get("symbol_shards", {})), "name_shards": len(doc.get("name_shards", {})),
            "token_shards": len(doc.get("token_shards", {})), "degraded": code == 2, "degraded_feeds": doc.get("degraded_feeds", []), "native_sha256": _sha256_bytes(native.read_bytes())}
    write_stamped_cache(root, "identity_shards", meta, now=now, max_age_hours=spec["max_age_hours"], source_meta={"native_relative": "data/cache/identity_shards_latest.json"})
    if code != 2: return {"collector": "identity_shards", "status": "OK"}
    if meta["degraded_feeds"]:
        both = any(feed.get("fallback_for") for feed in doc.get("feeds", []))
        return {"collector": "identity_shards", "status": "DEGRADED_US_FALLBACK+DEGRADED_FEEDS" if both else "DEGRADED_FEEDS", "reason": ",".join(meta["degraded_feeds"])}
    return {"collector": "identity_shards", "status": "DEGRADED_US_FALLBACK"}

def parse_sec_universe(raw: bytes) -> list[dict[str, Any]]:
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict): raise ValueError("SEC_UNIVERSE_SCHEMA_INVALID")
    if isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list) and not {"cik", "ticker", "name"}.issubset(doc["fields"]):
        raise ValueError("SEC_UNIVERSE_SCHEMA_INVALID")
    by_cik: dict[int, dict[str, Any]] = {}
    for cik, ticker, name, exchange in cp.iter_sec_tickers(doc):
        if cik <= 0 or not ticker: continue
        entry = by_cik.setdefault(cik, {"cik": cik, "tickers": [], "name": name, "exchange": exchange})
        if ticker not in entry["tickers"]: entry["tickers"].append(ticker)
    return [{**by_cik[c], "tickers": sorted(by_cik[c]["tickers"])} for c in sorted(by_cik)]

def sec_http_fetcher() -> Callable[[str], bytes]:
    from sec_contact_headers import sec_identity_headers
    headers = sec_identity_headers()
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl): raise ValueError("SEC_REDIRECT_REFUSED")
    opener = urllib.request.build_opener(NoRedirect)
    def fetch(url: str) -> bytes:
        p = urlparse(url)
        if p.scheme != "https" or p.hostname not in ALLOWED_SEC_HOSTS or p.port not in (None, 443) or p.username or p.password or p.fragment or p.query: raise ValueError("SEC_URL_REFUSED")
        with opener.open(urllib.request.Request(url, headers=headers), timeout=45) as resp: raw = resp.read(SEC_MAX_PAYLOAD_BYTES + 1)
        if len(raw) > SEC_MAX_PAYLOAD_BYTES: raise ValueError("SEC_PAYLOAD_TOO_LARGE")
        return raw
    return fetch

def _locked_sec_call(runtime: Path, rate: SecRateLimiter, fetch_fn: Callable[[str], bytes], wait_s: float) -> Callable[[str], bytes]:
    def locked_fetch(url: str) -> bytes:
        rate.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=wait_s): return fetch_fn(url)
    return locked_fetch

def _fresh_24h(path: Path, now: datetime) -> bool:
    return path.is_file() and 0 <= (now - datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)).total_seconds() < 24 * 3600

def collect_sec_companyfacts(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, batch_size: int = DEFAULT_SEC_BATCH_SIZE, max_rps: float = DEFAULT_SEC_RPS, item_ttl_hours: float = 168.0, cache_dir: Path | None = None, cache_max_bytes: int = SEC_CACHE_MAX_BYTES, cache_max_age_days: float = SEC_CACHE_MAX_AGE_DAYS, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    if batch_size <= 0 or batch_size > 2000: raise ValueError("SEC_BATCH_SIZE_INVALID")
    rate = limiter or SecRateLimiter(max_rps=max_rps)
    if rate.max_rps > MAX_SEC_RPS: raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
    runtime = Path(root).resolve()
    base_dir = _sec_base_dir(runtime, cache_dir)
    ciks_dir = _assert_inside(base_dir, base_dir / "ciks"); ciks_dir.mkdir(parents=True, exist_ok=True)
    tickers_file = _assert_inside(base_dir, base_dir / "company_tickers.json")
    locked_fetch = _locked_sec_call(runtime, rate, fetch or sec_http_fetcher(), lock_wait_seconds)
    if _fresh_24h(tickers_file, now): tickers_raw = tickers_file.read_bytes()
    else:
        try: tickers_raw = locked_fetch(SEC_TICKERS_URL)
        except sec_lock.SecLockBusy: return {"collector": "sec_companyfacts", "status": "SKIPPED_SEC_BUSY"}
        atomic_write_bytes(tickers_file, tickers_raw)
    universe = parse_sec_universe(tickers_raw)
    if not universe: raise ValueError("SEC_UNIVERSE_EMPTY")
    import active_pool, pit_store, sec_full_index, universe_pit as upit
    n_current, known = len(universe), {it["cik"] for it in universe}
    universe += [{"cik": c, "tickers": [], "name": h["name"], "exchange": ""} for c, h in sorted(sec_full_index.load_cached(cache_path(runtime, "universe_prices").parent / "fullindex", now.date()).items(), key=lambda kv: kv[1]["lf"], reverse=True) if c not in known]
    prev = load_fresh_cache(root, "sec_companyfacts", now, max_age_hours=30 * 24.0)
    ppay = prev.get("payload", {}) if prev and isinstance(prev.get("payload"), dict) else {}
    prev_entries = dict(ppay["ciks"]) if isinstance(ppay.get("ciks"), dict) else {}
    cursor = ppay["cursor"] % len(universe) if isinstance(ppay.get("cursor"), int) and ppay["cursor"] >= 0 else 0
    prev_stall, total, fetched = ppay.get("stall"), len(universe), 0
    try: cohort = set(active_pool.symbols(runtime))
    except (OSError, ValueError, KeyError, TypeError): cohort = set()
    queue = [n for n, e in enumerate(universe) if cohort.intersection(e["tickers"])]
    keep = frozenset(f"{universe[n]['cik']:010d}" for n in queue)
    pit_dir, have, pit_written, pit_failed, stale_ts = base_dir.parent / "sec_pit", {}, 0, 0, now.timestamp() - pit_store.REFRESH_DAYS * 86400.0
    try:
        have = pit_store.listing(pit_dir)
        try: listed = {x["cik"] for x in upit.parse_exchange_lines((base_dir / "company_tickers_exchange.json").read_bytes()) if x["exchange"].lower() in upit.US_EXCHANGES}
        except (OSError, ValueError): listed = None
        queued = set(queue)
        queue += sorted((n for n in range(total) if universe[n]["cik"] not in have and n not in queued), key=lambda n: (n >= n_current, listed is not None and universe[n]["cik"] not in listed, n if n >= n_current else universe[n]["cik"]))
        queue += sorted((n for n in range(total) if have.get(universe[n]["cik"], stale_ts) < stale_ts and n not in queued), key=lambda n: have[universe[n]["cik"]])
        pit_error = None
    except Exception as err: pit_error = type(err).__name__
    stale_day = (now - timedelta(days=pit_store.REFRESH_DAYS)).date().isoformat()
    empty = {k: v for k, v in (ppay.get("empty") or {}).items() if v >= stale_day}
    fails = {k: v for k, v in (ppay.get("fails") or {}).items() if isinstance(v, dict)}
    quarantine_from = (now - timedelta(days=PIT_QUARANTINE_DAYS)).date().isoformat()
    quarantined = {k for k, v in fails.items() if fail_quarantined(v) and str(v.get("last")) > quarantine_from}
    def pit_write(doc: dict[str, Any], cik: int, file: Path) -> bool:
        nonlocal pit_written, pit_failed
        try: pit_store.write(pit_dir, pit_store.record(doc, cik, now.date(), file.stat().st_mtime_ns)); have[cik] = now.timestamp(); pit_written += 1; return True
        except Exception: pit_failed += 1; return False
    skipped_fresh, failed, processed, busy, not_found, run_fails, ttl_seconds, started = 0, 0, 0, False, 0, {}, item_ttl_hours * 3600.0, [None]
    while (queue or processed < total) and fetched + not_found < batch_size and not _safe_stop(started, now, clock_fn, deadline):
        index, rotating = (queue.pop(0), False) if queue else (cursor, True)
        item = universe[index]; cik = item["cik"]; cik_key = f"{cik:010d}"; cik_file = _assert_inside(base_dir, ciks_dir / f"CIK{cik_key}.json")
        meta = prev_entries.get(cik_key)
        fresh = (isinstance(meta, dict) and cik_file.is_file() and (stamp := _parse_utc(meta.get("collected_at"))) is not None and 0 <= (now - stamp).total_seconds() < ttl_seconds) or (cik_key in empty or (not item["tickers"] and have.get(cik, 0.0) >= stale_ts)) or cik_key in quarantined or cik_key in run_fails
        if fresh:
            skipped_fresh += 1
            if cik not in have:
                try: pit_write(json.loads(cik_file.read_bytes().decode("utf-8")), cik, cik_file)
                except (OSError, ValueError, UnicodeError): pit_failed += 1
        else:
            try:
                raw = locked_fetch(SEC_COMPANYFACTS_URL.format(cik=cik)); parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict) or int(parsed.get("cik", -1)) != cik: raise ValueError("SEC_COMPANYFACTS_CIK_MISMATCH")
                atomic_write_bytes(cik_file, raw); recorded = pit_write(parsed, cik, cik_file)
                if item["tickers"]: prev_entries[cik_key] = {"cik": cik, "tickers": item["tickers"], "collected_at": _iso(now), "sha256": _sha256_bytes(raw), "bytes": len(raw)}
                elif recorded: cik_file.unlink(missing_ok=True)
                else: empty[cik_key] = now.date().isoformat()
                fetched += 1; fails.pop(cik_key, None); run_fails.pop(cik_key, None)
            except sec_lock.SecLockBusy: busy = True; break
            except urllib.error.HTTPError as err:
                if err.code != 404: run_fails[cik_key] = fail_reason(err)
                else:
                    fails.pop(cik_key, None); run_fails.pop(cik_key, None); not_found += 1; empty[cik_key] = now.date().isoformat()
                    try: pit_store.write(pit_dir, {"v": pit_store.VERSION, "cik": cik, "at": now.date().isoformat(), "m": None, "i": [], "r": {}, "c": None, "facts": {}}); have[cik] = now.timestamp()
                    except OSError: pit_failed += 1
            except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err: run_fails[cik_key] = fail_reason(err)
        if rotating: cursor = (cursor + 1) % total; processed += 1
    today = now.date().isoformat(); ok_day = today if fetched + not_found > 0 else str(ppay.get("ok_day") or "")
    if (n_new := len(run_fails)) >= 20 or (n_new >= 3 and n_new * 10 >= rate.requests): failed += n_new
    else:
        for key, (reason, retry) in run_fails.items():
            fail_record(fails, key, reason, retry or ok_day < (fails.get(key) or {}).get("first", today), now)
            if not fail_quarantined(fails.get(key)): failed += 1
    quar_keys = [k for k, v in fails.items() if fail_quarantined(v) and str(v.get("last")) > quarantine_from]
    pruned = prune_companyfacts_cache(ciks_dir, prev_entries, now, max_bytes=cache_max_bytes, max_age_days=cache_max_age_days, keep=keep)
    payload = {"universe_count": total, "cached_count": len(prev_entries), "cache_pruned": pruned, "pit": {"written": pit_written, "failed": pit_failed, "records": len(have)},
               "stall": stall_next(prev_stall, now, failed, len(have), busy), "empty": empty, "fails": fails, "ok_day": ok_day,
               "quarantined_uncovered": sum(1 for k in quar_keys if int(k) not in have), "quarantined": len(quar_keys), "cursor": cursor,
               "max_rps": rate.max_rps, "batch_size": batch_size, "last_run": {"fetched": fetched, "skipped_fresh": skipped_fresh, "failed": failed, "requests": rate.requests}, "ciks": prev_entries}
    write_stamped_cache(root, "sec_companyfacts", payload, now=now, max_age_hours=COLLECTOR_SPECS["sec_companyfacts"]["max_age_hours"], source_meta={"tickers_source": SEC_TICKERS_URL, "max_rps": rate.max_rps})
    return {"collector": "sec_companyfacts", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if failed == 0 else "PARTIAL"), "universe_count": total, "cached_count": len(prev_entries), "fetched": fetched,
            "skipped_fresh": skipped_fresh, "failed": failed, "quarantined": len(quar_keys), "pit_written": pit_written, "pit_failed": pit_failed, **({"pit_error": pit_error} if pit_error else {}), "max_rps": rate.max_rps}

def _universe_save(root: Path, now: datetime, state: dict[str, Any], base_dir: Path, universe_count: int, complete: bool) -> None:
    import sec_universe_t11a as t11
    summary = t11.summary(state["records"], universe_count)
    payload = {**state, "summary": summary, "complete": complete, "mapping_sha256": t11.mapping_sha256(), "gate": t11.gate(summary, (state.get("receipt") or {}).get("anchor_audit") or {})}
    write_stamped_cache(root, "sec_universe", payload, now=now, max_age_hours=COLLECTOR_SPECS["sec_universe"]["max_age_hours"], source_meta={"tickers_source": SEC_TICKERS_URL, "max_rps": DEFAULT_SEC_RPS})

def collect_sec_universe(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, max_rps: float = DEFAULT_SEC_RPS, cache_dir: Path | None = None, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, force: bool = False, max_items: int | None = None, macro: dict[str, Any] | None = None) -> dict[str, Any]:
    import sec_universe_t11a as t11
    rate = limiter or SecRateLimiter(max_rps=max_rps)
    if rate.max_rps > MAX_SEC_RPS: raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
    runtime = Path(root).resolve(); base_dir = _sec_base_dir(runtime, cache_dir); tickers_file = base_dir / "company_tickers.json"
    locked_fetch = _locked_sec_call(runtime, rate, fetch or sec_http_fetcher(), lock_wait_seconds)
    try:
        if not _fresh_24h(tickers_file, now): atomic_write_bytes(tickers_file, locked_fetch(SEC_TICKERS_URL))
    except sec_lock.SecLockBusy: return {"collector": "sec_universe", "status": "SKIPPED_SEC_BUSY"}
    except (OSError, ValueError):
        if not tickers_file.is_file(): raise
    universe = parse_sec_universe(tickers_file.read_bytes())
    prev = load_fresh_cache(root, "sec_universe", now, ignore_age=True)
    ppay = prev["payload"] if prev and isinstance(prev.get("payload"), dict) else {}
    state: dict[str, Any] = {"records": dict(ppay.get("records", {})), **({"rotation": ppay["rotation"]} if ppay.get("rotation") else {})}
    records: dict[str, dict[str, Any]] = state["records"]
    day, floor = now.date().isoformat(), (now - timedelta(days=UNIVERSE_RECORD_MAX_AGE_DAYS)).date().isoformat()
    todo = sorted((it for it in universe if force or not records.get(f"{it['cik']:010d}") or (records[f"{it['cik']:010d}"].get("u") or "") < floor), key=lambda it: ((records.get(f"{it['cik']:010d}") or {}).get("u") or "", it["cik"]))
    if not todo: return {"collector": "sec_universe", "status": "SKIPPED_FRESH", "universe": len(universe), "records": len(records)}
    mapping, ciks_dir, done, failed, texts, busy, started = t11.load_mapping(), base_dir / "ciks", 0, 0, 0, False, [None]
    for item in todo:
        if _safe_stop(started, now, clock_fn, deadline) or (max_items is not None and done >= max_items): break
        cik, key = item["cik"], f"{item['cik']:010d}"
        try:
            subs = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8"))
            if int(subs.get("cik", -1)) != cik: raise ValueError("SEC_SUBMISSIONS_CIK_MISMATCH")
        except sec_lock.SecLockBusy: busy = True; break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError):
            old = records.get(key) or {}; fails = int(old.get("f", 0)) + 1
            records[key] = {**old, "f": fails} if old.get("st") not in (None, "FETCH_FAILED", "NO_SUBMISSIONS") and fails < UNIVERSE_FAILURES_MAX else {"c": cik, "t": item["tickers"][0] if item["tickers"] else None, "n": item["name"][:40], "s": None, "l": None, "b": None, "h": 0, "sc": 0.0, "sb": "NO_REVENUE_BASIS", "q": None, "y": None, "stale": False, "st": "NO_SUBMISSIONS" if fails >= UNIVERSE_FAILURES_MAX else "FETCH_FAILED", "f": fails, "u": day if fails >= UNIVERSE_FAILURES_MAX else None}
            failed += 1; continue
        sic = str(subs.get("sic") or "") or None
        facts = cp.safe_read_json(ciks_dir / f"CIK{key}.json")
        metrics, text = t11.facts_metrics(facts if isinstance(facts, dict) else None, cik, now.date()), None
        if t11.needs_text(sic, metrics, mapping):
            recent = (subs.get("filings") or {}).get("recent") or {}
            for form, acc, doc in zip(recent.get("form", []), recent.get("accessionNumber", []), recent.get("primaryDocument", [])):
                if form in UNIVERSE_TEXT_DOCS and doc:
                    try: text = t11.item1_text(locked_fetch(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc.rsplit('/', 1)[-1]}")); texts += 1
                    except sec_lock.SecLockBusy: busy = True
                    except (OSError, ValueError, UnicodeError): text = None
                    break
            if busy: break
        records[key] = t11.build_record(cik, item["tickers"][0] if item["tickers"] else None, str(subs.get("name") or item["name"]), sic, metrics, text, mapping, day)
        done += 1
        if done % UNIVERSE_SAVE_EVERY == 0: _universe_save(root, now, state, base_dir, len(universe), False)
    complete = not busy and all((r := records.get(f"{i['cik']:010d}")) and (r.get("u") or "") >= floor and r.get("st") != "FETCH_FAILED" for i in universe)
    state["receipt"] = {"mapping_sha256": t11.mapping_sha256(), "anchor_audit": t11.anchor_audit(records, {t: i["cik"] for i in universe for t in i["tickers"]})}
    if complete:
        import rotation_t11b as t11b
        state["rotation"] = t11b.advance_from_records(records, ppay.get("rotation"), macro if macro is not None else _macro_payload(root, now), now)
    if state.get("rotation"):
        label = t11.gate(t11.summary(records, len(universe)), state["receipt"]["anchor_audit"])["label"]
        state["rotation"] = {k: ({**v, "label": label} if isinstance(v, dict) else v) for k, v in state["rotation"].items()}
    _universe_save(root, now, state, base_dir, len(universe), complete)
    if complete: write_stamped_cache(root, "sec_universe_shards", t11.lookup_shards(records), now=now, max_age_hours=COLLECTOR_SPECS["sec_universe"]["max_age_hours"])
    return {"collector": "sec_universe", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if complete and failed == 0 else "PARTIAL"), "universe": len(universe), "processed": done, "failed": failed, "texts": texts, "remaining": len(todo) - done - failed, "requests": rate.requests, "complete": complete, "max_rps": rate.max_rps}

def _collect_universe_prices(root: Path, now: datetime, *, fetch: Callable[[str], tuple[bytes, str]] | None = None, sec_fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, max_rps: float = DEFAULT_SEC_RPS, max_names: int = UNIVERSE_PRICES_MAX_NAMES, min_interval: float = UNIVERSE_PRICES_MIN_INTERVAL, max_seconds: float | None = UNIVERSE_PRICES_MAX_SECONDS, rebuild_seconds: float | None = None, candidate_cap: int = UNIVERSE_PRICES_CANDIDATE_CAP, universe_only: bool = False, cache_dir: Path | None = None, lines_dir: Path | None = None, pit_dir: Path | None = None, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    import build_t05_prices_fx as t05, universe_prices as up
    runtime = Path(root).resolve()
    if not universe_only and not t05.price_gate.price_provider_admitted(t05.PROVIDER_ID, runtime, today=now.date()): return {"collector": "universe_prices", "status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    rate, base_dir, sec = limiter or SecRateLimiter(max_rps=max_rps), _sec_base_dir(runtime, cache_dir), sec_fetch
    def locked_fetch(url: str) -> bytes:
        nonlocal sec; sec = sec or sec_http_fetcher(); rate.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=lock_wait_seconds): return sec(url)
    today, day = now.date(), now.date().isoformat()
    lines_file = (Path(lines_dir).resolve() if lines_dir is not None else base_dir) / "company_tickers_exchange.json"
    try:
        if not _fresh_24h(lines_file, now): atomic_write_bytes(lines_file, locked_fetch(SEC_TICKERS_EXCHANGE_URL))
    except sec_lock.SecLockBusy: return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY"}
    except (OSError, ValueError):
        if not lines_file.is_file(): raise
    prev = load_fresh_cache(runtime, "universe_prices", now, ignore_age=True)
    state: dict[str, Any] = dict(prev["payload"]) if prev and isinstance(prev.get("payload"), dict) else {}
    names, terms = state.setdefault("names", {}), state.setdefault("terms", {})
    uni, started = state.get("universe"), clock_fn()
    rebuilt = universe_only or not uni or (today - date.fromisoformat(uni["asof"])).days >= UNIVERSE_PRICES_UNIVERSE_DAYS
    def out_of_time() -> bool:
        cur = clock_fn()
        return _safe_stop(started, now, clock_fn, deadline, cur=cur) or (max_seconds is not None and cur - started >= max_seconds)
    def save() -> None:
        state["settle"] = {k: v for k, v in up.settle(state["universe"]["members"], names, today, terms).items() if k != "eligible_rows"}
        write_stamped_cache(runtime, "universe_prices", state, now=now, max_age_hours=COLLECTOR_SPECS["universe_prices"]["max_age_hours"], source_meta={"provider": t05.PROVIDER_ID, "min_interval": min_interval, "kv": False})
    if rebuilt:
        import active_pool, sec_full_index, sec_universe_t11a as t11
        records = ((load_fresh_cache(runtime, "sec_universe", now, ignore_age=True) or {}).get("payload", {}).get("records") or {})
        last_tickers = {int(k): v["tickers"][0] for k, v in ((load_fresh_cache(runtime, "sec_companyfacts", now, ignore_age=True) or {}).get("payload", {}).get("ciks") or {}).items() if v.get("tickers")}
        last_tickers.update({int(k): r["t"] for k, r in records.items() if r.get("t") and int(k) not in last_tickers})
        try: cohort = active_pool.symbols(runtime)
        except (OSError, ValueError, KeyError, TypeError): cohort = []
        fi_dir = cache_path(runtime, "universe_prices").parent / "fullindex"
        try: index_run = sec_full_index.refresh(fi_dir, today, now, locked_fetch)
        except sec_lock.SecLockBusy: index_run = {"fetched": 0, "failed": 0, "busy": True}
        cap_s = rebuild_seconds if rebuild_seconds is not None else up.REBUILD_MAX_SECONDS
        if deadline is not None: cap_s = min(cap_s, max(0.0, deadline - clock_fn()))
        if max_seconds is not None: cap_s = min(cap_s, max(0.0, max_seconds - (clock_fn() - started)))
        built = up.rebuild(lines_file.read_bytes(), base_dir / "ciks", (Path(pit_dir).resolve() if pit_dir is not None else base_dir.parent / "sec_pit"), today, historical=sec_full_index.load_cached(fi_dir, today),
                           sic={int(k): r.get("s") for k, r in records.items()}, last_tickers=last_tickers, names={int(k): r.get("n", "") for k, r in records.items()}, cohort_tickers=cohort,
                           top_ciks=[r["c"] for r in t11.ranked(records)[:up.TOP_N]], cap=candidate_cap, max_seconds=cap_s, clock_fn=clock_fn, listing={int(k): v.get("xd") or v.get("x301d") for k, v in terms.items() if "xd" in v})
        if built["complete"]:
            uni = state["universe"] = {k: built[k] for k in ("asof", "receipt", "members")} | {"rebuild_seconds": built["seconds"], "full_index": index_run}
            gone = up.prune_bars(cache_path(runtime, "universe_prices").parent / "bars", {t for m in uni["members"] for t in m["lines"]} | set(_global_price_targets(runtime, now)), now.timestamp())
            for t in gone: names.pop(t, None)
            uni["bars_pruned"] = len(gone)
        elif not uni: return {"collector": "universe_prices", "status": "PARTIAL_UNIVERSE_SCAN", "scanned": built["scanned"], "remaining": built["remaining"], "seconds": built["seconds"]}
        else: rebuilt = False
    if universe_only:
        if not rebuilt: return {"collector": "universe_prices", "status": "PARTIAL_UNIVERSE_SCAN", "scanned": built["scanned"], "remaining": built["remaining"], "seconds": built["seconds"]}
        save(); return {"collector": "universe_prices", "status": "UNIVERSE_OK", "seconds": built["seconds"], "scanned": built["scanned"], "receipt": uni["receipt"]}
    members = uni["members"]; tickers = sorted(t for m in members for t in m["lines"]); plan_todo = up.plan(members, names, today)
    try:
        import active_pool as ap_mod
        hot = ["NVDA", "MSFT", "AAPL", *(s for s in ap_mod.symbols(runtime) if "." not in s), *(s for s in ap_mod.evicted(runtime, today) if "." not in s)]
    except (OSError, ValueError, KeyError, TypeError):
        hot = ["NVDA", "MSFT", "AAPL"]
    plan_set, hot_ord = set(plan_todo), list(dict.fromkeys(hot))
    hot_todo = [t for t in hot_ord if t in plan_set]
    todo = [*hot_todo, *(t for t in plan_todo if t not in set(hot_todo))]
    global_todo = [s for s in _global_price_targets(runtime, now) if (names.get(s) or {}).get("u") != day]
    bars_dir = cache_path(runtime, "universe_prices").parent / "bars"
    ended_lookups = lambda: [m for m in members if up.needs_terminal(m, names, today, terms)]
    if not todo and not global_todo and not ended_lookups() and not rebuilt: return {"collector": "universe_prices", "status": "SKIPPED_FRESH", "lines": len(tickers)}
    yahoo, done, failed, lookups, global_done, busy, streak_429 = t05.RateLimiter(min_interval, sleep_fn=sleep_fn), 0, 0, 0, 0, False, 0
    raw_fetch = fetch or t05.default_http_fetch
    def _guarded_fetch(url: str) -> tuple[bytes, str]:
        nonlocal streak_429
        try: res = raw_fetch(url); streak_429 = 0; return res
        except Exception as exc:
            streak_429 = (streak_429 + 1) if _is_http_429(exc) else 0
            raise
    pit_conn, pit_px_rows, pit_px_syms = None, [], 0
    px_doc = (load_fresh_cache(runtime, "prices", now, ignore_age=True) or {}).get("payload") or {}
    px_ccys = {str(k).upper(): t05.normalize_quote_currency(v.get("currency"), "") for k, v in (px_doc.get("symbols") or {}).items() if isinstance(v, dict) and isinstance(v.get("currency"), str) and v.get("currency").strip()} if isinstance(px_doc, dict) else {}
    if global_todo:
        import global_pit_store as gps
        try: pit_conn = gps.connect(runtime / gps.DEFAULT_REL)
        except (ValueError, OSError, gps.sqlite3.Error): pit_conn = None
    try:
        for is_global, seq in ((False, todo), (True, global_todo)):
            for t in seq:
                if done >= max_names or streak_429 >= 3 or (is_global and global_done >= GLOBAL_PRICES_BATCH_PER_RUN) or out_of_time(): break
                names[t] = up.refresh(t, names.get(t), bars_dir, _guarded_fetch, yahoo, today, sleep_fn)
                failed += names[t]["s"] == "FETCH_FAILED"; done += 1; global_done += int(is_global)
                if is_global and pit_conn is not None and names[t].get("s") == "OK":
                    ccy = names[t].get("c") or px_ccys.get(t.upper()) or ("GBX" if t.endswith(".L") else t05.symbol_market_currency(t)[1])
                    for b in up.load_bars(bars_dir, t)[-260:]:
                        if isinstance(b, list) and len(b) >= 4:
                            ds = str(b[0]); pit_px_rows.append({"symbol": t, "trade_date": f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}", "close": b[1], "adj_close": b[2], "volume": b[3], "ccy": ccy})
                    pit_px_syms += 1
                    if pit_px_syms >= NONSEC_PIT_COMMIT_EVERY: gps.upsert_prices(pit_conn, pit_px_rows); pit_px_rows.clear(); pit_px_syms = 0
                if done % UNIVERSE_PRICES_SAVE_EVERY == 0: save()
    finally:
        if pit_conn is not None:
            if pit_px_rows: gps.upsert_prices(pit_conn, pit_px_rows)
            gps.close_safely(pit_conn)
    for m in ended_lookups():
        if lookups >= UNIVERSE_PRICES_TERMINAL_PER_RUN or out_of_time(): break
        line = next((t for t in m["lines"] if t in names), None)
        try:
            doc = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=m["cik"])).decode("utf-8"))
            anchor = (names.get(line) or {}).get("last") or m.get("lf"); recent = (doc.get("filings") or {}).get("recent") or {}
            reason = up.terminal_reason(recent, date.fromisoformat(anchor) if anchor else None, today, str(doc.get("sic") or "") or None)
            if m.get("bt"):
                live = m.get("own") and any(up.is_live(names[t]) for t in m["lines"] if t in names)
                terms[f"{m['cik']:010d}"] = {"term": up.LIVE_OTC if live else reason, "xd": up.delisting_day(recent), "x301d": up.item_day(recent, "3.01"), "x103d": up.item_day(recent, "1.03"), "tu": day}
            else: names[line].update(term=reason, x301d=up.item_day(recent, "3.01"), x103d=up.item_day(recent, "1.03"), tu=day)
        except sec_lock.SecLockBusy: busy = True; break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError): failed += 1
        lookups += 1
    save(); receipt = state["settle"]; complete = not busy and receipt["complete"] and done >= len(todo) and failed == 0
    return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if complete else "PARTIAL"), "lines": len(tickers), "processed": done, "failed": failed,
            "remaining": len(todo) - done, "terminal_lookups": lookups, "members": receipt["members"], "eligible": receipt["eligible"], "complete": complete, "universe_rebuilt": rebuilt}

def collect_universe_prices(*args: Any, **kwargs: Any) -> dict[str, Any]:
    try: return _collect_universe_prices(*args, **kwargs)
    except sec_lock.SecLockBusy: return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY"}
    except Exception as err: return {"collector": "universe_prices", "status": "FAILED_SOURCE", "error": type(err).__name__}

def collect_news_radar(*args: Any, **kwargs: Any) -> dict[str, Any]:
    try: import v352_news_radar as radar; return radar.collect(*args, **kwargs)
    except Exception as err: return {"collector": "news_radar", "status": "FAILED_SOURCE", "error": type(err).__name__}

def _macro_payload(root: Path, now: datetime) -> dict[str, Any] | None:
    cached = load_fresh_cache(root, "macro_industry", now, ignore_age=True)
    return cached["payload"] if cached and isinstance(cached.get("payload"), dict) else None

def rights_gate(root: Path, name: str, now: datetime) -> list[str]:
    if not (claims := GATE_CLAIMS.get(name)): return []
    import public_data_provider_gate as gate
    policy = gate.load_public_data_policy(Path(root), today=now.date())
    return sorted({c[0] for c in claims if gate.public_data_source_admission({"provider_id": c[0], "jurisdiction": c[1], "venue": c[2], "data_kind": c[3], "publication_scope": "public_line_display"}, policy) is not None})

def _sec_6k_observations(t04a: Any, ticker: str, cik: int, filing: dict[str, str], get: Callable[[str], bytes]) -> list[dict[str, Any]]:
    base, names, tried_index = f"https://www.sec.gov/Archives/edgar/data/{cik}/{filing['acc'].replace('-', '')}/", [filing["primary"]], False
    while names:
        url = base + names.pop(0); raw = get(url)
        if obs := t04a.parse_sec_6k_exhibit(raw, filed=filing["filed"], source_url=url, accession=filing["acc"], default_currency=_FPI_CURRENCY.get(ticker, "USD")): return obs
        if not tried_index:
            tried_index = True
            if len(raw) > NONUS_COVER_MAX_BYTES: return []
            items = json.loads(get(base + "index.json").decode("utf-8")).get("directory", {}).get("item", [])
            names = [i["name"] for i in items if str(i.get("name", "")).lower().endswith((".htm", ".html")) and "-index" not in i["name"] and i["name"] != filing["primary"]][:NONUS_INDEX_FILES_PER_FILING]
    return []

def collect_nonus_revenue(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, max_rps: float = NONUS_MAX_RPS) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["nonus_revenue"]
    if not force and _is_fresh_for_refresh(root, "nonus_revenue", now, spec["refresh_hours"]): return {"collector": "nonus_revenue", "status": "SKIPPED_FRESH"}
    import nonus_revenue_t04a as t04a
    limiter, raw, state, runtime = SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn), fetch or (lambda u: t04a.fetch_public_bytes(u)[0]), {"requests": 0, "failed": 0}, Path(root).resolve()
    def get(url: str) -> bytes:
        if state["requests"] >= NONUS_MAX_REQUESTS or (deadline is not None and clock_fn() >= deadline): raise TimeoutError("NONUS_BUDGET_EXHAUSTED")
        state["requests"] += 1; limiter.acquire()
        if (urlparse(url).hostname or "").endswith("sec.gov"):
            with sec_lock.sec_fair_access(runtime, wait_seconds=SEC_LOCK_WAIT_SECONDS): return raw(url)
        return raw(url)
    ledger = (load_fresh_cache(root, "nonus_revenue", now, ignore_age=True) or {}).get("payload", {})
    ledger = ledger if isinstance(ledger, dict) else {}
    sec6k = {t: dict(v) for t, v in (ledger.get("sec6k") or {}).items()}
    tw_months = {s: dict(v) for s, v in (ledger.get("tw_months") or {}).items()}
    bases, reasons, results, since, busy = {}, {}, {}, (now.date() - timedelta(days=NONUS_6K_LOOKBACK_DAYS)).isoformat(), False
    for ticker, cik in t04a.fpi_issuers(runtime).items():
        done = sec6k.setdefault(ticker, {})
        try:
            recent = json.loads(get(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8"))["filings"]["recent"]
            todo = [{"acc": a, "filed": f, "primary": p} for a, form, f, p in zip(recent["accessionNumber"], recent["form"], recent["filingDate"], recent["primaryDocument"]) if form in ("6-K", "6-K/A") and f >= since and p and (a not in done or 0 < done[a].get("failed", 0) < 3)]
            first = state["requests"]
            for filing in todo:
                if len({o["end"] for v in done.values() for o in v.get("obs", [])}) >= NONUS_QUARTERS_WANTED or state["requests"] - first >= NONUS_ISSUER_REQUESTS: break
                try: done[filing["acc"]] = {"filed": filing["filed"], "obs": _sec_6k_observations(t04a, ticker, cik, filing, get)}
                except (sec_lock.SecLockBusy, TimeoutError): raise
                except (OSError, ValueError, KeyError, TypeError, t04a.NonUsSourceError):
                    state["failed"] += 1; done[filing["acc"]] = {"filed": filing["filed"], "obs": [], "failed": done.get(filing["acc"], {}).get("failed", 0) + 1}
        except sec_lock.SecLockBusy: busy = True
        except TimeoutError: pass
        except (OSError, ValueError, KeyError, TypeError): state["failed"] += 1
        for acc in [a for a, v in done.items() if v.get("filed", "") < since]: del done[acc]
        results[ticker] = t04a.build_basis_from_quarters([o for v in done.values() for o in v.get("obs", [])], report_day=now.date(), source_label="SEC 6-K exhibits", source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=6-K")
    for source_id, url, suffix in (("TWSE", t04a.TWSE_MONTHLY_URL, ".TW"), ("TPEX", t04a.TPEX_MONTHLY_URL, ".TWO")):
        symbols = [s for s in t04a.tw_issuers(runtime) if s.endswith(suffix)]
        try: feed_raw = get(url); _cache_tw_raw_feed(runtime, source_id, feed_raw); fresh = t04a.parse_tw_monthly_feed(feed_raw, source_id=source_id, source_url=url, symbols=symbols)
        except (TimeoutError, OSError, ValueError, t04a.NonUsSourceError): state["failed"] += 1; fresh = {}
        for sym, rec in fresh.items(): tw_months[sym] = t04a.merge_monthly_history(tw_months.get(sym), rec["months"])
        for sym in symbols: results[sym] = t04a.aggregate_tw_monthly_to_trend_basis(sym, tw_months.get(sym, {}), report_day=now.date(), source_id=source_id, source_url=url)
    for sym, res in results.items():
        if res.get("status") == "OK" and res.get("revenue_trend_basis") is not None: bases[sym] = res["revenue_trend_basis"]
        else: reasons[sym] = str(res.get("reason") or "NO_DATA")
    write_stamped_cache(root, "nonus_revenue", {"bases": bases, "reasons": reasons, "sec6k": sec6k, "tw_months": tw_months, "requests": state["requests"], "coverage": t04a.summarize_t04a_coverage(results, results.keys())}, now=now, max_age_hours=spec["max_age_hours"], source_meta={"max_rps": limiter.max_rps})
    return {"collector": "nonus_revenue", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if state["failed"] == 0 else "PARTIAL"), "bases": len(bases), "targets": len(results), "requests": state["requests"], "failed": state["failed"]}

def _cache_tw_raw_feed(root: Path, source_id: str, raw_bytes: bytes) -> None:
    try:
        parsed = json.loads(raw_bytes.decode("utf-8-sig"))
        if isinstance(parsed, list) and parsed:
            atomic_write_bytes(_assert_inside(root, Path(root) / "data" / "cache" / "tw_monthly_feeds" / ("twse.json" if source_id == "TWSE" else "tpex.json")), raw_bytes)
    except (OSError, ValueError, UnicodeError): pass

def _global_price_targets(root: Path, now: datetime) -> list[str]:
    import yahoo_timeseries as yts
    out, seen = [], set()
    srcs: list[str] = []
    try:
        import active_pool; srcs.extend(active_pool.global_symbols(root))
    except (OSError, ValueError, KeyError, TypeError): pass
    srcs.extend(sorted((((load_fresh_cache(root, "nonsec_fundamentals", now, ignore_age=True) or {}).get("payload") or {}).get("symbols")) or ()))
    for s in srcs:
        if (up_s := str(s).upper()).endswith(yts.NON_SEC_SUFFIXES) and up_s not in seen: seen.add(up_s); out.append(up_s)
    return out

def _append_pit_obs(pit_rows: list[dict[str, Any]], sym: str, old_sym: dict[str, Any], parsed: dict[str, Any], now_stamp: str) -> None:
    import global_pit_store as gps
    for key, rows in parsed.items():
        old_by_end = {str(r.get("asOfDate")): float(r["reportedValue"]["raw"]) for r in (old_sym.get(key) or ()) if isinstance(r, dict) and r.get("asOfDate") and isinstance((r.get("reportedValue") or {}).get("raw"), (int, float))}
        lag = gps.NONSEC_LAG_DAYS["quarterly" if key.startswith("quarterly") else "annual"]
        for r in rows:
            end, val = r["asOfDate"], float(r["reportedValue"]["raw"])
            if end in old_by_end and abs(old_by_end[end] - val) <= 1e-12: continue
            filed = (date.fromisoformat(end) + timedelta(days=lag)).isoformat()
            if filed >= end:
                pit_rows.append({"symbol": sym, "metric": key, "period_end": end, "filed_date": filed, "observed_at_utc": now_stamp, "value": val, "ccy": r.get("currencyCode"), "tier": 2, "source_id": "nonsec-timeseries-lag"})


def collect_nonsec_fundamentals(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, max_rps: float = NONSEC_FUND_MAX_RPS) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["nonsec_fundamentals"]
    if denied := rights_gate(root, "nonsec_fundamentals", now): return {"collector": "nonsec_fundamentals", "status": "SKIPPED_RIGHTS_GATE", "providers": denied}
    if not force and _is_fresh_for_refresh(root, "nonsec_fundamentals", now, spec["refresh_hours"]): return {"collector": "nonsec_fundamentals", "status": "SKIPPED_FRESH"}
    import active_pool, build_t05_prices_fx as t05, dynamic_pool as dp, global_pit_store as gps, global_universe as gu, nonus_revenue_t04a as t04a, yahoo_timeseries as yts
    runtime, raw, limiter, started = Path(root).resolve(), fetch or (lambda u: t05.default_http_fetch(u)[0]), SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn), [None]
    old = ((load_fresh_cache(root, "nonsec_fundamentals", now, ignore_age=True) or {}).get("payload")) or {}
    old = old if isinstance(old, dict) else {}
    symbols = dict(old.get("symbols") or {})
    fetched_at = {str(k).upper(): str(v) for k, v in (old.get("fetched_at") or {}).items()} if isinstance(old.get("fetched_at"), dict) else {}
    tw, reasons, failed, streak_429, now_stamp, p2 = dict(old.get("tw") or {}), {}, 0, 0, now.strftime("%Y-%m-%dT%H:%M:%SZ"), int(now.timestamp())
    try: pool_cfg = dp.load_config(runtime / "config" / "dynamic-pool-v1.json") if (runtime / "config" / "dynamic-pool-v1.json").is_file() else dp.load_config()
    except (OSError, ValueError): pool_cfg = {}
    targets, next_cursor, total_global = gu.select_nonsec_batch(runtime, cursor=int(old.get("cursor") or 0) if isinstance(old.get("cursor"), int) else 0, batch_size=int((pool_cfg.get("candidates") or {}).get("global_fund_batch_per_run", NONSEC_FUND_BATCH_PER_RUN)), cfg=pool_cfg)
    try: pit_conn = gps.connect(runtime / gps.DEFAULT_REL)
    except (ValueError, OSError, gps.sqlite3.Error): pit_conn = None
    pit_rows, pit_syms = [], 0
    try:
        for sym in targets:
            if streak_429 >= 3 or _safe_stop(started, now, clock_fn, deadline):
                reasons[sym] = "HTTP_429_BREAKER" if streak_429 >= 3 else "FEED_BREAKER_OR_DEADLINE"
                continue
            limiter.acquire()
            try:
                parsed = yts.parse(raw(yts.url_for(sym, p2 - 4 * 365 * 86400, p2)))
                old_sym = symbols.get(sym) or {}
                symbols[sym] = yts.merge_series(old_sym, parsed)
                fetched_at[sym], streak_429 = now_stamp, 0
                if pit_conn is not None:
                    _append_pit_obs(pit_rows, sym, old_sym, parsed, now_stamp)
                    pit_syms += 1
                    if pit_syms >= NONSEC_PIT_COMMIT_EVERY: gps.upsert_fundamentals(pit_conn, pit_rows); pit_rows.clear(); pit_syms = 0
            except (OSError, ValueError, KeyError, TypeError) as err:
                failed += 1
                streak_429 = (streak_429 + 1) if _is_http_429(err) else 0
                reasons[sym] = fail_reason(err)[0] if isinstance(err, urllib.error.HTTPError) else type(err).__name__
    finally:
        if pit_conn is not None:
            if pit_rows: gps.upsert_fundamentals(pit_conn, pit_rows)
            gps.close_safely(pit_conn)
    if len(symbols) > NONSEC_MAX_STORED_SYMBOLS:
        try: pool_keep = {str(s).upper() for s in active_pool.global_symbols(runtime)}
        except (OSError, ValueError, KeyError, TypeError): pool_keep = set()
        keep_now = set(targets) | pool_keep
        for drop_k in sorted((k for k in symbols if k not in keep_now), key=lambda k: (fetched_at.get(k, ""), k))[: max(0, len(symbols) - NONSEC_MAX_STORED_SYMBOLS)]:
            symbols.pop(drop_k, None); fetched_at.pop(drop_k, None)
    try: parents = [str(v["listing"]).upper() for v in t05.load_adr_map(runtime / "config" / "option-adr-map-v1.json").values() if str(v.get("listing", "")).upper().endswith((".TW", ".TWO"))]
    except (OSError, ValueError, KeyError, TypeError): parents = []
    issuers = list(dict.fromkeys([*t04a.tw_issuers(runtime), *parents]))
    if not rights_gate(root, "nonus_revenue", now) and not _safe_stop(started, now, clock_fn, deadline):
        for source_id, url, suffix in (("TWSE", t04a.TWSE_MONTHLY_URL, ".TW"), ("TPEX", t04a.TPEX_MONTHLY_URL, ".TWO")):
            try:
                limiter.acquire(); feed_raw = raw(url); _cache_tw_raw_feed(runtime, source_id, feed_raw)
                for sym, rec in t04a.parse_tw_monthly_feed(feed_raw, source_id=source_id, source_url=url, symbols=[s for s in issuers if s.endswith(suffix)]).items():
                    tw[sym] = {k: rec[k] for k in ("latest_month", "monthly_revenue_twd", "monthly_yoy", "ytd_yoy", "currency", "source_url")}
            except (OSError, ValueError, t04a.NonUsSourceError): failed += 1
    write_stamped_cache(root, "nonsec_fundamentals", {"symbols": symbols, "fetched_at": fetched_at, "tw": tw, "reasons": reasons, "cursor": next_cursor, "global_nonus_total": total_global}, now=now, max_age_hours=spec["max_age_hours"], source_meta={"max_rps": max_rps})
    return {"collector": "nonsec_fundamentals", "status": "OK" if failed == 0 else "PARTIAL", "symbols": len(symbols), "tw": len(tw), "failed": failed, "global_nonus_total": total_global}

def collect_prices_fx_job(root: Path, now: datetime, *, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, collect: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["prices_fx"]
    import active_pool, build_t05_prices_fx as t05, ladder_inputs
    if deadline is not None and deadline - clock_fn() < PRICES_FX_MIN_SECONDS: return {"collector": "prices_fx", "status": "SKIPPED_DEADLINE"}
    target = _assert_inside(root, Path(root) / "data" / "cache" / "prices" / "latest.json")
    if not force and target.is_file():
        cached_prices = cp.safe_read_json(target)
        stamp = _parse_utc(cached_prices.get("generated_at")) if isinstance(cached_prices, dict) else None
        if stamp is not None and 0 <= (now - stamp).total_seconds() < spec["refresh_hours"] * 3600.0:
            try:
                cached_syms = cached_prices.get("symbols")
                has_missing = bool(active_pool.load(Path(root)) is not None and isinstance(cached_syms, dict) and (set(active_pool.symbols(Path(root))) - set(cached_syms)))
            except (OSError, ValueError, KeyError, TypeError): has_missing = False
            if not has_missing: return {"collector": "prices_fx", "status": "SKIPPED_FRESH"}
    shares: dict[str, Any] = {}
    try:
        index = ladder_inputs.facts_index(Path(root), now)
        for sym in active_pool.symbols(Path(root)):
            _, path = index.get(sym.upper(), (None, None))
            if (doc := cp.safe_read_json(path) if path else None) and (info := t05.extract_sec_dei_shares(doc)): shares[sym] = info
    except (OSError, ValueError, KeyError, TypeError): pass
    try: doc = (collect or t05.collect_prices_fx)(now=now, shares_map=shares, root=Path(root))
    except t05.price_gate.PublicPricesProviderError: return {"collector": "prices_fx", "status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    t05.write_cache_atomic(target, doc)
    if isinstance(doc.get("fx"), dict):
        import global_pit_store as gps
        try: t05.sync_fx_to_pit_store(doc, db_path=_assert_inside(Path(root).resolve(), Path(root).resolve() / gps.DEFAULT_REL))
        except (ValueError, OSError, gps.sqlite3.Error): pass
    return {"collector": "prices_fx", "status": "OK", "quoted": doc["summary"]["quoted"], "no_quote": doc["summary"]["no_quote"]}

def collect_leopold_13f(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, max_rps: float = LEOPOLD_13F_MAX_RPS) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["leopold_13f"]
    if deadline is not None and deadline - clock_fn() < LEOPOLD_13F_MIN_SECONDS: return {"collector": "leopold_13f", "status": "SKIPPED_DEADLINE"}
    target = _doc_cache_path(root, "leopold_13f")
    if not force and _doc_fresh_within(target, now, spec["refresh_hours"]): return {"collector": "leopold_13f", "status": "SKIPPED_FRESH"}
    attempt = target.with_name("leopold_13f_t10_attempt.json")
    if not force and _doc_fresh_within(attempt, now, LEOPOLD_13F_RETRY_HOURS): return {"collector": "leopold_13f", "status": "SKIPPED_BACKOFF"}
    import leopold_13f_t10 as t10
    limiter, runtime, state, raw = SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn), Path(root).resolve(), {"requests": 0}, fetch
    def get(url: str) -> bytes:
        if state["requests"] >= LEOPOLD_13F_MAX_REQUESTS or (deadline is not None and clock_fn() >= deadline): raise TimeoutError("LEOPOLD_13F_BUDGET_EXHAUSTED")
        state["requests"] += 1; limiter.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=SEC_LOCK_WAIT_SECONDS): return raw(url)
    def failed(res: dict[str, Any]) -> dict[str, Any]:
        atomic_write_bytes(attempt, json.dumps({"generated_at": _iso(now)}).encode("utf-8")); return res
    try:
        panel = t10.load_panel(); raw = raw or t10.sec_fetcher(tuple(f["cik"] for f in panel["filers"]), pace=0.0)
        submissions, index = get(t10.SUBMISSIONS), t10.ticker_index(runtime / "data" / "cache" / "v21" / "company_tickers_exchange.json")
        document = t10.build(lambda u: submissions if u == t10.SUBMISSIONS else get(u), index, now)
        t10.build_extras(get, document, json.loads(submissions.decode("utf-8")), index, now, panel=panel)
    except sec_lock.SecLockBusy: return {"collector": "leopold_13f", "status": "SKIPPED_SEC_BUSY", "requests": state["requests"]}
    except Exception as err: return failed({"collector": "leopold_13f", "status": "FAILED_SOURCE", "error": type(err).__name__, "requests": state["requests"]})
    if document.get("refresh_status") != "COMPLETE": return failed({"collector": "leopold_13f", "status": "PARTIAL_KEPT_PREVIOUS", "refresh_status": document.get("refresh_status"), "requests": state["requests"]})
    attempt.unlink(missing_ok=True); atomic_write_bytes(target, json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    return {"collector": "leopold_13f", "status": "OK", "period": document["filing"]["period"], "requests": state["requests"], "extras": document.get("extras_status")}

def collect_sec_filings(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, max_rps: float = DEFAULT_SEC_RPS, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, force: bool = False, cache_dir: Path | None = None) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["sec_filings"]
    if deadline is not None and deadline - clock_fn() < SEC_FILINGS_MIN_SECONDS: return {"collector": "sec_filings", "status": "SKIPPED_DEADLINE"}
    fresh = load_fresh_cache(root, "sec_filings", now, max_age_hours=spec["refresh_hours"]) if spec["refresh_hours"] > 0 else None
    import active_pool, corporate_actions as actions, sec_filings_t12 as t12
    runtime = Path(root).resolve()
    if not force and fresh is not None and (fresh.get("payload") or {}).get("complete"):
        try:
            rec_map = (fresh.get("payload") or {}).get("records") or {}
            if not any((s not in rec_map) or (not rec_map[s].get("u") and rec_map[s].get("st") != "NO_CIK") for s in active_pool.symbols(runtime) if "." not in s and actions.SYMBOL.fullmatch(s)):
                return {"collector": "sec_filings", "status": "SKIPPED_FRESH"}
        except (OSError, ValueError, KeyError, TypeError): return {"collector": "sec_filings", "status": "SKIPPED_FRESH"}
    rate = limiter or SecRateLimiter(max_rps=max_rps)
    if rate.max_rps > MAX_SEC_RPS: raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
    fetch, base_dir, state = fetch or sec_http_fetcher(), Path(cache_dir).resolve() if cache_dir is not None else companyfacts_cache_dir(runtime), {"busy": False}
    def locked_fetch(url: str) -> bytes:
        if rate.requests >= SEC_FILINGS_MAX_REQUESTS: raise TimeoutError("SEC_FILINGS_BUDGET_EXHAUSTED")
        rate.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=lock_wait_seconds): return fetch(url)
    try:
        cik_by = {t: e["cik"] for e in parse_sec_universe((base_dir / "company_tickers.json").read_bytes()) for t in e["tickers"]}
        symbols = sorted(s for s in active_pool.symbols(runtime) if "." not in s and actions.SYMBOL.fullmatch(s))
    except (OSError, ValueError, KeyError, TypeError): return {"collector": "sec_filings", "status": "FAILED_NO_COHORT"}
    prev = load_fresh_cache(root, "sec_filings", now, ignore_age=True)
    old = dict(prev["payload"].get("records", {})) if prev and isinstance(prev.get("payload"), dict) else {}
    records, day, failed, done = {}, now.date().isoformat(), 0, 0
    for sym in sorted(symbols, key=lambda s: str((old.get(s) or {}).get("u") or "")):
        if deadline is not None and clock_fn() >= deadline: records[sym] = old.get(sym) or {"st": "NOT_REACHED"}; continue
        if type(cik := cik_by.get(sym)) is not int: records[sym] = {"st": "NO_CIK"}; continue
        try:
            subs = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8"))
            if int(subs.get("cik", -1)) != cik: raise ValueError("SEC_SUBMISSIONS_CIK_MISMATCH")
            facts = cp.safe_read_json(base_dir / "ciks" / f"CIK{cik:010d}.json")
            records[sym] = {"u": day, "cik": cik, **t12.company_record((subs.get("filings") or {}).get("recent"), cik, now.date(), locked_fetch, facts if isinstance(facts, dict) else None, old.get(sym), str(subs.get("name") or ""))}
            done += 1
        except sec_lock.SecLockBusy: state["busy"] = True; records[sym] = old.get(sym) or {"st": "NOT_REACHED"}; break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err:
            if isinstance(err, TimeoutError) and str(err) == "SEC_FILINGS_BUDGET_EXHAUSTED": records[sym] = old.get(sym) or {"st": "NOT_REACHED"}; break
            prior = old.get(sym) or {}; fails = int(prior.get("f", 0)) + 1
            records[sym] = {**prior, "f": fails} if prior.get("u") and fails < SEC_FILINGS_FAILURES_MAX else {"st": "FETCH_FAILED", "f": fails}
            failed += 1
    for sym in symbols: records.setdefault(sym, old.get(sym) or {"st": "NOT_REACHED"})
    complete = not state["busy"] and all((r.get("u") or "") == day for r in records.values() if r.get("st") != "NO_CIK")
    write_stamped_cache(root, "sec_filings", {"as_of": day, "records": records, "complete": complete, "requests": rate.requests}, now=now, max_age_hours=spec["max_age_hours"])
    return {"collector": "sec_filings", "status": "SKIPPED_SEC_BUSY" if state["busy"] else ("OK" if complete else "PARTIAL"), "names": len(symbols), "processed": done, "failed": failed, "requests": rate.requests, "max_rps": rate.max_rps}

def run_all(root: Path, *, collectors: tuple[str, ...] = COLLECTOR_ORDER, now: datetime | None = None, sec_batch_size: int = DEFAULT_SEC_BATCH_SIZE, sec_max_rps: float = DEFAULT_SEC_RPS, force: bool = False, deadline_seconds: float = COLLECTOR_DEADLINE_SECONDS, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    started_val = clock_fn()
    started = [started_val]
    ref_now, results, deadline = now or _utc_now(), [], started_val + min(deadline_seconds, COLLECTOR_SAFE_STOP_SECONDS)
    bounded_runner = lambda cmd, cwd, timeout, env: _run_subprocess(cmd, cwd, max(1, min(timeout, int(deadline - clock_fn()))), env)
    if cadence.overlaps_slot(ref_now, cadence.COLLECTOR_TASK_LIMIT_MINUTES):
        return {"schema": "V345_OFFSLOT_RUN_V1", "ran_at": _iso(ref_now), "results": [], "failed": 0, "skipped": "SLOT_WINDOW_OVERLAP", "real_kv_puts": 0}
    subproc = {"macro_industry": collect_macro_industry, "public_events": collect_public_events, "zh_names": collect_zh_names, "identity_shards": collect_identity_shards}
    inproc = {
        "sec_companyfacts": lambda: collect_sec_companyfacts(root, ref_now, batch_size=sec_batch_size, max_rps=sec_max_rps, deadline=deadline, clock_fn=clock_fn),
        "nonus_revenue": lambda: collect_nonus_revenue(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn),
        "prices_fx": lambda: collect_prices_fx_job(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn),
        "nonsec_fundamentals": lambda: collect_nonsec_fundamentals(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn),
        "leopold_13f": lambda: collect_leopold_13f(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn),
        "sec_filings": lambda: collect_sec_filings(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps),
        "news_radar": lambda: collect_news_radar(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps),
        "universe_prices": lambda: collect_universe_prices(root, ref_now, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps),
        "sec_universe": lambda: collect_sec_universe(root, ref_now, force=False, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps),
    }
    for name in collectors:
        if name not in COLLECTOR_SPECS: raise ValueError(f"UNKNOWN_COLLECTOR:{name}")
        if _safe_stop(started, ref_now, clock_fn, deadline): results.append({"collector": name, "status": "SKIPPED_DEADLINE"}); continue
        if denied := rights_gate(root, name, ref_now): results.append({"collector": name, "status": "SKIPPED_RIGHTS_GATE", "providers": denied}); continue
        try:
            if name in SUBPROCESS_COLLECTORS:
                try:
                    with sec_lock.sec_fair_access(root, wait_seconds=SEC_LOCK_WAIT_SECONDS): res = subproc[name](root, ref_now, force=force, runner=bounded_runner)
                except sec_lock.SecLockBusy: res = {"collector": name, "status": "SKIPPED_SEC_BUSY"}
            elif name in inproc: res = inproc[name]()
            else: raise ValueError(f"UNKNOWN_COLLECTOR:{name}")
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as err: res = {"collector": name, "status": "FAILED", "error": type(err).__name__}
        results.append(res)
    return {"schema": "V345_OFFSLOT_RUN_V1", "ran_at": _iso(ref_now), "results": results, "failed": sum(1 for it in results if it.get("status") == "FAILED"), "real_kv_puts": 0}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", type=Path, default=ROOT); parser.add_argument("--collectors", default=",".join(COLLECTOR_ORDER))
    parser.add_argument("--sec-batch-size", type=int, default=DEFAULT_SEC_BATCH_SIZE); parser.add_argument("--sec-max-rps", type=float, default=DEFAULT_SEC_RPS)
    parser.add_argument("--force", action="store_true"); parser.add_argument("--offline-check", action="store_true")
    args = parser.parse_args(argv); root = args.runtime_root.resolve()
    if not (root / "scripts" / "v345_collect.py").is_file(): print("V345_COLLECT_ROOT_INVALID", file=sys.stderr); return 1
    if args.sec_max_rps <= 0 or args.sec_max_rps > MAX_SEC_RPS: print("V345_COLLECT_RATE_LIMIT_INVALID", file=sys.stderr); return 1
    selected = tuple(item.strip() for item in args.collectors.split(",") if item.strip())
    if not selected or any(item not in COLLECTOR_SPECS for item in selected): print("V345_COLLECT_SELECTOR_INVALID", file=sys.stderr); return 1
    if args.offline_check:
        now = _utc_now()
        print(json.dumps({"status": "V345_OFFSLOT_CHECK_OK", "fresh": {name: offline_fresh(root, name, now) for name in selected}, "max_rps": args.sec_max_rps, "stale": stale_lines(root, now)}, sort_keys=True))
        return 0
    summary = run_all(root, collectors=selected, sec_batch_size=args.sec_batch_size, sec_max_rps=args.sec_max_rps, force=args.force)
    if not summary.get("skipped"):
        import estimate_scorecard
        summary["scorecard"] = estimate_scorecard.run(root, _utc_now())
    summary["stale"] = stale_lines(root, _utc_now())
    print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
    return 0 if summary["failed"] == 0 else 1

if __name__ == "__main__": raise SystemExit(main())
