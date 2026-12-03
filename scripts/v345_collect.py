#!/usr/bin/env python3
"""v3.4.5 (T02) off-slot hourly collector runner.

Decouples slow public-data collectors from the 01/09/17Z publication slots so
slots stay fast (assemble + seal + PUT). Each collector writes atomically to
``data/cache/<name>/latest.json`` with an explicit UTC age stamp and payload
SHA-256; failures keep the previous valid cache intact and never touch KV,
LINE, credentials or production state.

Collectors:
  - macro_industry  : scripts/industry_rotation.py (BLS PPI + SEC XBRL + TWSE/TPEx)
  - public_events   : scripts/public_event_research.py (SEC 8-K/425/S-4 + TWSE/TPEx + DART RSS)
  - zh_names        : scripts/build_zh_names.py (Wikidata + zhwiki + official config)
  - identity_shards : scripts/build_identity_shards.py (--weekly, <= 1/week for blob reuse)
  - sec_companyfacts: full SEC-listed universe companyfacts cache (<= 8 req/s)
  - nonus_revenue   : v3.4.6 T04a 6-K quarterly revenue (FPI issuers) and the TWSE/TPEx monthly ledger -> revenue_trend_basis (daily)
  - prices_fx       : v3.4.6 T05 Yahoo daily closes + ECB FX -> data/cache/prices/latest.json (daily; the seal reads it)
  - nonsec_fundamentals: v3.5.7 non-SEC pool names' quarterly/annual revenue, margins, cash flow, debt, equity (Yahoo fundamentals-timeseries, no key) and the
                      TW monthly revenue YoY (TWSE/TPEx) -> data/cache/nonsec_fundamentals (local only, never KV; scripts/yahoo_timeseries.py)
  - leopold_13f     : v3.4.7 T10 Leopold 13F history, QoQ, panel and 13D/G reconciliation -> data/cache/leopold_13f_t10_latest.json (daily; the seal's l13f block reads it)
  - sec_universe    : v3.4.7 T11a every SEC-listed filer classified into a layer and scored (submissions over the network at <= 8 req/s,
                      companyfacts from the local cache, 10-K Item 1 only for layer candidates); incremental, resumable, weekly record refresh;
                      T11b quarterly rotation state is advanced at the end of a complete cycle
  - news_radar      : v3.5.2 T2 free news heat: SEC 8-K/Form 4/SC 13D feeds + public RSS (Google News, wires, CNBC, MarketWatch, Nasdaq/Yahoo per symbol) + Serenity
                      archive cashtags -> CIK -> rolling 7-day heat list in data/cache/news_radar (local only, never KV; scripts/v352_news_radar.py)
  - universe_prices : v3.5.1-r T1 3y daily close+volume of the PIT SEC universe (Yahoo, admitted provider) -> data/cache/universe_prices (local only, never KV);
                      N lines per run until complete, then each line once a day; terminal reason of ended series from SEC forms

Every run stops at an overall deadline, never sleeps while holding the SEC fair-access lock, and checks the public-data rights gate
before each source (a source the gate does not admit is skipped with a named reason).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import v342_cadence as cadence  # noqa: E402
import v345_sec_lock as sec_lock  # noqa: E402

CACHE_SCHEMA = "V345_OFFSLOT_CACHE_V1"
MAX_SEC_RPS = 8.0
DEFAULT_SEC_RPS = 6.5
DEFAULT_SEC_BATCH_SIZE = 250
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_TICKERS_EXCHANGE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SEC_MAX_PAYLOAD_BYTES = 32 * 1024 * 1024
ALLOWED_SEC_HOSTS = frozenset(("www.sec.gov", "data.sec.gov"))
# R1-F5: the full-universe companyfacts cache (multi-GB) lives OUTSIDE the runtime root, in <install base>/Cache (sibling of
# V213Runtime and V342State, created by the installer wrapper), so install backup, rollback copy and tree hashing never see it.
COMPANYFACTS_CACHE_DIRNAME = "Cache"
SEC_CACHE_MAX_BYTES = 4 * 1024 ** 3
SEC_CACHE_MAX_AGE_DAYS = 30.0
SEC_LOCK_WAIT_SECONDS = 60.0
SUBPROCESS_COLLECTORS = ("macro_industry", "public_events", "zh_names", "identity_shards")
COLLECTOR_DEADLINE_SECONDS = (cadence.COLLECTOR_TASK_LIMIT_MINUTES - 5) * 60.0   # 40 min inside the 45 min task limit
DEGRADED_RETRY_HOURS = 24.0
NONUS_MAX_RPS = 2.0
NONUS_MAX_REQUESTS = 250
NONUS_6K_LOOKBACK_DAYS = 800
NONUS_INDEX_FILES_PER_FILING = 3
NONUS_COVER_MAX_BYTES = 40_000      # a primary document above this is the release itself (no exhibit lookup when it parsed to nothing)
NONUS_QUARTERS_WANTED = 8           # newest-first: stop an issuer once 8 distinct quarters are held (basis needs 5, the backtest more)
NONUS_ISSUER_REQUESTS = 90
# Rights gate (config/public-data-provider-rights-v1.json) claims each collector needs: (provider_id, jurisdiction, venue, data_kind).
# SEC EDGAR is not a catalog provider (it is covered by config/nonus-revenue-rights-v1.json); a collector with only SEC/price sources has no claim here.
_TWSE = ("twse_openapi_public", "TW", "TWSE_OPENAPI")
_TPEX = ("tpex_openapi_public", "TW", "TPEX_OPENAPI")
GATE_CLAIMS: dict[str, tuple[tuple[str, str, str, str], ...]] = {
    "macro_industry": (("bls_public_data_ppi", "US", "BLS_PUBLIC_API", "macro_ppi_series"), (*_TWSE, "issuer_monthly_revenue"), (*_TPEX, "issuer_monthly_revenue")),
    "public_events": ((*_TWSE, "exchange_notice_metadata"), (*_TPEX, "exchange_notice_metadata")),
    "zh_names": (("wikidata_zh_labels", "GLOBAL", "WIKIDATA_SPARQL", "issuer_zh_names"),),
    "identity_shards": ((*_TWSE, "listing_directory"), (*_TPEX, "listing_directory")),
    "nonus_revenue": ((*_TWSE, "issuer_monthly_revenue"), (*_TPEX, "issuer_monthly_revenue")),
    # D3: the Yahoo fundamentals-timeseries feed (scripts/yahoo_timeseries.py) is an operator-accepted unlicensed source, admitted through the same gate
    "nonsec_fundamentals": (("yahoo_finance_fundamentals_timeseries", "GLOBAL", "YAHOO_FUNDAMENTALS_TIMESERIES", "issuer_fundamentals_timeseries"),),
}

COLLECTOR_SPECS: dict[str, dict[str, Any]] = {
    "macro_industry": {
        "refresh_hours": 20.0,
        "max_age_hours": 24.0,
        "timeout_seconds": 600,
    },
    "public_events": {
        "refresh_hours": 6.0,
        "max_age_hours": 24.0,
        "timeout_seconds": 480,
    },
    "zh_names": {
        "refresh_hours": 168.0,
        "max_age_hours": 192.0,
        "timeout_seconds": 600,
    },
    "identity_shards": {
        "refresh_hours": 168.0,
        "max_age_hours": 192.0,
        "timeout_seconds": 480,
    },
    "sec_companyfacts": {
        "refresh_hours": 1.0,
        "max_age_hours": 168.0,
        "timeout_seconds": 900,
    },
    "nonus_revenue": {
        "refresh_hours": 20.0,
        "max_age_hours": 72.0,
        "timeout_seconds": 900,
    },
    "nonsec_fundamentals": {
        "refresh_hours": 20.0,
        "max_age_hours": 96.0,
        "timeout_seconds": 600,
    },
    "prices_fx": {
        "refresh_hours": 20.0,
        "max_age_hours": 96.0,
        "timeout_seconds": 900,
    },
    "leopold_13f": {
        "refresh_hours": 20.0,
        "max_age_hours": 96.0,
        "timeout_seconds": 900,
    },
    "sec_filings": {
        "refresh_hours": 20.0,
        "max_age_hours": 72.0,
        "timeout_seconds": 900,
    },
    "sec_universe": {
        "refresh_hours": 1.0,        # the job itself refreshes a record only after 7 days; an hourly call resumes an unfinished cycle
        "max_age_hours": 240.0,
        "timeout_seconds": 2700,
    },
    "universe_prices": {
        "refresh_hours": 1.0,        # the job itself fetches a line once a day; an hourly call resumes the backfill
        "max_age_hours": 72.0,
        "timeout_seconds": 900,
    },
    "news_radar": {
        "refresh_hours": 0.75,       # config/news-radar-v1.json refresh_hours wins inside the job; each feed has its own TTL cache
        "max_age_hours": 12.0,
        "timeout_seconds": 600,
    },
}
COLLECTOR_ORDER = (
    "macro_industry",
    "public_events",
    "zh_names",
    "identity_shards",
    "sec_companyfacts",
    "nonus_revenue",
    "prices_fx",
    "nonsec_fundamentals",
    "leopold_13f",
    "sec_filings",
    "news_radar",        # bounded (<= 5 min, about 35 requests), before the resumable jobs that take whatever deadline is left
    "universe_prices",   # before sec_universe: that job is resumable and takes whatever deadline is left
    "sec_universe",
)
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not _UTC_RE.fullmatch(raw):
        return None
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return parsed if _iso(parsed) == raw else None
    except ValueError:
        return None


def _canon_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _assert_inside(root: Path, target: Path) -> Path:
    resolved_root = Path(root).resolve()
    resolved_target = Path(target).resolve()
    if resolved_target != resolved_root and resolved_root not in resolved_target.parents:
        raise ValueError("OFFSLOT_PATH_OUTSIDE_ROOT")
    return resolved_target


def atomic_write_bytes(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(path.parent),
            prefix=f"{path.name}.{os.getpid()}.{threading.get_ident()}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp = stream.name
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, str(path))
        temp = None
    finally:
        if temp is not None:
            try:
                os.unlink(temp)
            except FileNotFoundError:
                pass


def atomic_write_json(path: Path, value: Any) -> None:
    atomic_write_bytes(path, _canon_bytes(value) + b"\n")


def companyfacts_cache_dir(root: Path) -> Path:
    return Path(root).resolve().parent / COMPANYFACTS_CACHE_DIRNAME / "sec_companyfacts"


_CIK_FILE_RE = re.compile(r"^CIK(\d{10})\.json$")


def prune_companyfacts_cache(
    ciks_dir: Path,
    entries: dict[str, Any],
    now: datetime,
    *,
    max_bytes: int = SEC_CACHE_MAX_BYTES,
    max_age_days: float = SEC_CACHE_MAX_AGE_DAYS,
    keep: frozenset[str] = frozenset(),
) -> dict[str, int]:
    """Age pruning, then oldest-first size pruning of CIK files; drops the pruned CIKs from `entries` (in place).
    `keep` (10-digit CIK keys, the screened cohort) is exempt from size pruning; its bytes still count toward the cap."""
    rows: list[tuple[float, int, Path, str]] = []
    for item in Path(ciks_dir).iterdir():
        match = _CIK_FILE_RE.fullmatch(item.name)
        if match is None or not item.is_file() or item.is_symlink():
            continue
        meta = item.stat()
        rows.append((meta.st_mtime, meta.st_size, item, match.group(1)))
    rows.sort(key=lambda row: row[0])
    now_ts = now.timestamp()
    removed_age = removed_size = 0
    kept: list[tuple[float, int, Path, str]] = []
    for row in rows:
        if now_ts - row[0] > max_age_days * 86400.0:
            row[2].unlink()
            entries.pop(row[3], None)
            removed_age += 1
        else:
            kept.append(row)
    total = sum(row[1] for row in kept)
    for row in kept:
        if total <= max_bytes:
            break
        if row[3] in keep:
            continue
        row[2].unlink()
        entries.pop(row[3], None)
        total -= row[1]
        removed_size += 1
    return {"removed_age": removed_age, "removed_size": removed_size, "bytes": max(total, 0)}


def cache_path(root: Path, name: str) -> Path:
    if not _NAME_RE.fullmatch(name):
        raise ValueError("OFFSLOT_COLLECTOR_NAME_INVALID")
    return _assert_inside(root, Path(root) / "data" / "cache" / name / "latest.json")


def write_stamped_cache(
    root: Path,
    name: str,
    payload: Any,
    *,
    now: datetime | None = None,
    max_age_hours: float | None = None,
    source_meta: dict[str, Any] | None = None,
) -> Path:
    """Write ``data/cache/<name>/latest.json`` atomically with UTC age stamp and payload SHA-256."""
    spec = COLLECTOR_SPECS.get(name, {})
    age_limit = float(max_age_hours if max_age_hours is not None else spec.get("max_age_hours", 24.0))
    if age_limit <= 0:
        raise ValueError("OFFSLOT_MAX_AGE_INVALID")
    stamp = _iso(now or _utc_now())
    payload_sha = _sha256_bytes(_canon_bytes(payload))
    envelope: dict[str, Any] = {
        "schema": CACHE_SCHEMA,
        "collector": name,
        "collected_at": stamp,
        "max_age_hours": age_limit,
        "payload_sha256": payload_sha,
        "payload": payload,
    }
    if source_meta is not None:
        envelope["meta"] = source_meta
    target = cache_path(root, name)
    atomic_write_json(target, envelope)
    return target


def load_fresh_cache(
    root: Path,
    name: str,
    now: datetime | None = None,
    *,
    max_age_hours: float | None = None,
    ignore_age: bool = False,
) -> dict[str, Any] | None:
    """Return the validated stamped cache envelope if present and within max age, else None. ignore_age: schema + sha only (accumulated ledgers)."""
    try:
        target = cache_path(root, name)
        if not target.is_file():
            return None
        doc = json.loads(target.read_bytes().decode("utf-8"))
        if not isinstance(doc, dict) or doc.get("schema") != CACHE_SCHEMA or doc.get("collector") != name:
            return None
        collected = _parse_utc(doc.get("collected_at"))
        if collected is None or "payload" not in doc:
            return None
        declared_age = doc.get("max_age_hours")
        if not isinstance(declared_age, (int, float)) or isinstance(declared_age, bool) or declared_age <= 0:
            return None
        effective_hours = float(declared_age) if max_age_hours is None else min(float(declared_age), float(max_age_hours))
        if effective_hours <= 0:
            return None
        ref_now = (now or _utc_now()).astimezone(timezone.utc)
        age_seconds = (ref_now - collected).total_seconds()
        if age_seconds < -300 or (not ignore_age and age_seconds > effective_hours * 3600.0):
            return None
        expected_sha = doc.get("payload_sha256")
        if not isinstance(expected_sha, str) or expected_sha != _sha256_bytes(_canon_bytes(doc["payload"])):
            return None
        return doc
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        return None


def _doc_cache_path(root: Path, name: str) -> Path:
    """The two jobs whose cache is the consumer's own file (not a stamped envelope): the seal reads it as written."""
    return cache_path(root, "prices") if name == "prices_fx" else _assert_inside(root, Path(root) / "data" / "cache" / "leopold_13f_t10_latest.json")


STALL_FAILED_RUNS = 3      # consecutive runs with failed > 0
PIT_FAIL_CAP = 200         # per-CIK failure records kept in the payload
PIT_QUARANTINE_RUNS = 3    # consecutive runs with the same non-retryable reason
PIT_QUARANTINE_DAYS = 7    # a quarantined CIK is retried once per this many days
STALL_RECORDS_HOURS = 6.0  # PIT record count unchanged this long while the universe is not covered


def stall_next(prev: Any, now: datetime, failed: int, records: int, busy: bool) -> dict[str, Any]:
    """Stall counters carried in the sec_companyfacts payload: failed_streak (a busy run keeps it) and the time the PIT record count last changed."""
    prev = prev if isinstance(prev, dict) else {}
    streak = int(prev.get("failed_streak") or 0)
    since = prev.get("records_since") if prev.get("records") == records and _parse_utc(prev.get("records_since")) else _iso(now)
    return {"failed_streak": streak + 1 if failed > 0 else (streak if busy else 0), "records": records, "records_since": since}


def fail_reason(err: BaseException) -> tuple[str, bool]:
    """(reason, retryable). 403/429/5xx, timeouts and network errors stay retryable (a real SEC block must alert); other 4xx and parse/size/shape errors are not."""
    if isinstance(err, urllib.error.HTTPError):
        return f"HTTP_{err.code}", not (400 <= err.code < 500 and err.code not in (403, 429))
    return type(err).__name__, isinstance(err, OSError)


def fail_record(fails: dict[str, Any], key: str, reason: str, retryable: bool, now: datetime) -> None:
    """Update the bounded per-CIK failure record (once per run per CIK; the caller dedupes). Eviction drops retryable records first, then the oldest."""
    day = now.date().isoformat()
    old = fails.get(key)
    if isinstance(old, dict) and old.get("reason") == reason:
        fails[key] = {"reason": reason, "first": old.get("first", day), "last": day, "count": int(old.get("count") or 0) + 1, "retry": retryable}
    else:
        fails[key] = {"reason": reason, "first": day, "last": day, "count": 1, "retry": retryable}
    for k in sorted(fails, key=lambda k: (not fails[k].get("retry", True), str(fails[k].get("last"))))[: max(0, len(fails) - PIT_FAIL_CAP)]:
        del fails[k]


def fail_quarantined(rec: Any) -> bool:
    return isinstance(rec, dict) and int(rec.get("count") or 0) >= PIT_QUARANTINE_RUNS and not rec.get("retry", True)


def stale_lines(root: Path, now: datetime) -> list[str]:
    """STALE lines for the status output (read only, no network, no push): the SEC fill failed for 3 runs in a row or stopped growing for 6 h before the universe is covered."""
    doc = load_fresh_cache(root, "sec_companyfacts", now, ignore_age=True)
    payload = (doc or {}).get("payload") or {}
    stall = payload.get("stall")
    if not isinstance(stall, dict):
        return []
    out = []
    if int(stall.get("failed_streak") or 0) >= STALL_FAILED_RUNS:
        out.append(f"STALE sec_companyfacts: failed > 0 for {stall['failed_streak']} consecutive runs")
    since = _parse_utc(stall.get("records_since"))
    if since and (now - since).total_seconds() >= STALL_RECORDS_HOURS * 3600.0 and int(stall.get("records") or 0) + int(payload.get("quarantined_uncovered") or 0) < int(payload.get("universe_count") or 0):
        out.append(f"STALE sec_companyfacts: PIT records unchanged at {stall.get('records')} of {payload.get('universe_count')} for {STALL_RECORDS_HOURS:g} h or more")
    return out


def offline_fresh(root: Path, name: str, now: datetime) -> bool:
    """Freshness the way each job writes it: prices_fx writes data/cache/prices/latest.json (generated_at), every other job a stamped cache."""
    if name not in ("prices_fx", "leopold_13f"):
        return load_fresh_cache(root, name, now) is not None
    try:
        stamp = _parse_utc(json.loads(_doc_cache_path(root, name).read_text(encoding="utf-8")).get("generated_at"))
    except (OSError, ValueError):
        return False
    return stamp is not None and -300 <= (now - stamp).total_seconds() <= COLLECTOR_SPECS[name]["max_age_hours"] * 3600.0


def _is_fresh_for_refresh(root: Path, name: str, now: datetime, refresh_hours: float) -> bool:
    if refresh_hours <= 0:
        return False
    return load_fresh_cache(root, name, now, max_age_hours=refresh_hours) is not None


class SecRateLimiter:
    """Strict <= 8 req/s rate limiter for SEC EDGAR fair access (default 6.5 req/s)."""

    def __init__(
        self,
        max_rps: float = DEFAULT_SEC_RPS,
        *,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if isinstance(max_rps, bool) or not isinstance(max_rps, (int, float)) or max_rps <= 0 or max_rps > MAX_SEC_RPS:
            raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
        self.max_rps = float(max_rps)
        self.min_interval = 1.0 / self.max_rps
        self._clock = clock_fn
        self._sleep = sleep_fn
        self._last_at: float | None = None
        self.requests = 0

    def acquire(self) -> float:
        now = self._clock()
        waited = 0.0
        if self._last_at is not None:
            gap = self.min_interval - (now - self._last_at)
            if gap > 0:
                self._sleep(gap)
                waited = gap
                now = self._clock()
        self._last_at = now
        self.requests += 1
        return waited


def _collector_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for var in ("SEC_CONTACT_EMAIL", "SEC_CORE_USER_AGENT", "SEC_USER_AGENT"):
        if not env.get(var):
            try:
                import winreg

                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                    value, _ = winreg.QueryValueEx(key, var)
                if isinstance(value, str) and value:
                    env[var] = value
            except (ImportError, OSError, ValueError):
                pass
    return env


def _run_subprocess(cmd: list[str], cwd: Path, timeout: int, env: dict[str, str]) -> int:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )
    return proc.returncode


def collect_macro_industry(
    root: Path,
    now: datetime,
    *,
    runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess,
    force: bool = False,
) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["macro_industry"]
    if not force and _is_fresh_for_refresh(root, "macro_industry", now, spec["refresh_hours"]):
        return {"collector": "macro_industry", "status": "SKIPPED_FRESH"}
    native = _assert_inside(root, root / "data" / "v342-macro" / "industry_rotation_latest.json")
    native.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-B",
        str(root / "scripts" / "industry_rotation.py"),
        "--refresh",
        "--if-older-than-hours",
        "0" if force else str(spec["refresh_hours"]),
        "--output",
        str(native),
    ]
    code = runner(cmd, root, int(spec["timeout_seconds"]), _collector_env())
    if code != 0 or not native.is_file():
        return {"collector": "macro_industry", "status": "FAILED", "exit_code": code}
    payload = json.loads(native.read_bytes().decode("utf-8"))
    write_stamped_cache(
        root,
        "macro_industry",
        payload,
        now=now,
        max_age_hours=spec["max_age_hours"],
        source_meta={"native_relative": "data/v342-macro/industry_rotation_latest.json"},
    )
    return {"collector": "macro_industry", "status": "OK"}


def collect_public_events(
    root: Path,
    now: datetime,
    *,
    runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess,
    force: bool = False,
) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["public_events"]
    if not force and _is_fresh_for_refresh(root, "public_events", now, spec["refresh_hours"]):
        return {"collector": "public_events", "status": "SKIPPED_FRESH"}
    native = _assert_inside(root, root / "data" / "cache" / "public_event_research_latest.json")
    native.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-B",
        str(root / "scripts" / "public_event_research.py"),
        "--refresh-sec",
        "--if-older-than-hours",
        "0" if force else str(spec["refresh_hours"]),
        "--output",
        str(native),
    ]
    code = runner(cmd, root, int(spec["timeout_seconds"]), _collector_env())
    if code != 0 or not native.is_file():
        return {"collector": "public_events", "status": "FAILED", "exit_code": code}
    payload = json.loads(native.read_bytes().decode("utf-8"))
    write_stamped_cache(
        root,
        "public_events",
        payload,
        now=now,
        max_age_hours=spec["max_age_hours"],
        source_meta={"native_relative": "data/cache/public_event_research_latest.json"},
    )
    return {"collector": "public_events", "status": "OK", "events": len(payload.get("events", []))}


def collect_zh_names(
    root: Path,
    now: datetime,
    *,
    runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess,
    force: bool = False,
) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["zh_names"]
    if not force and _is_fresh_for_refresh(root, "zh_names", now, spec["refresh_hours"]):
        return {"collector": "zh_names", "status": "SKIPPED_FRESH"}
    native = _assert_inside(root, root / "data" / "cache" / "zh_names_latest.json")
    native.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-B",
        str(root / "scripts" / "build_zh_names.py"),
        "--if-older-than-hours",
        "0" if force else str(spec["refresh_hours"]),
        "--output",
        str(native),
    ]
    code = runner(cmd, root, int(spec["timeout_seconds"]), _collector_env())
    if code != 0 or not native.is_file():
        return {"collector": "zh_names", "status": "FAILED", "exit_code": code}
    payload = json.loads(native.read_bytes().decode("utf-8"))
    write_stamped_cache(
        root,
        "zh_names",
        payload,
        now=now,
        max_age_hours=spec["max_age_hours"],
        source_meta={"native_relative": "data/cache/zh_names_latest.json"},
    )
    return {"collector": "zh_names", "status": "OK", "names": len(payload.get("names", {}))}


def collect_identity_shards(
    root: Path,
    now: datetime,
    *,
    runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess,
    force: bool = False,
) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["identity_shards"]
    cached = load_fresh_cache(root, "identity_shards", now)
    degraded_before = bool(cached and cached["payload"].get("degraded"))
    if not force and _is_fresh_for_refresh(root, "identity_shards", now, DEGRADED_RETRY_HOURS if degraded_before else spec["refresh_hours"]):
        return {"collector": "identity_shards", "status": "SKIPPED_FRESH"}  # a degraded build is retried daily, a healthy one weekly
    native = _assert_inside(root, root / "data" / "cache" / "identity_shards_latest.json")
    native.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-B",
        str(root / "scripts" / "build_identity_shards.py"),
        "--weekly",
        "--if-older-than-hours",
        str(spec["refresh_hours"]),
        "--output",
        str(native),
    ]
    code = runner(cmd, root, int(spec["timeout_seconds"]), _collector_env())
    if code not in (0, 2) or not native.is_file():
        return {"collector": "identity_shards", "status": "FAILED", "exit_code": code}
    doc = json.loads(native.read_bytes().decode("utf-8"))
    meta_payload = {
        "schema": doc.get("schema"),
        "generated_at": doc.get("generated_at"),
        "records": doc.get("records", 0),
        "symbol_shards": len(doc.get("symbol_shards", {})),
        "name_shards": len(doc.get("name_shards", {})),
        "token_shards": len(doc.get("token_shards", {})),
        "degraded": code == 2,
        "degraded_feeds": doc.get("degraded_feeds", []),
        "native_sha256": _sha256_bytes(native.read_bytes()),
    }
    write_stamped_cache(
        root,
        "identity_shards",
        meta_payload,
        now=now,
        max_age_hours=spec["max_age_hours"],
        source_meta={"native_relative": "data/cache/identity_shards_latest.json"},
    )
    if code != 2:
        return {"collector": "identity_shards", "status": "OK"}
    if meta_payload["degraded_feeds"]:   # a non-SEC feed (e.g. nasdaq-stockholm-main HTTPError) is down: degrade with the named reason, never fail the job
        both = any(feed.get("fallback_for") for feed in doc.get("feeds", []))   # the US fallback is on as well: the status names both
        return {"collector": "identity_shards", "status": "DEGRADED_US_FALLBACK+DEGRADED_FEEDS" if both else "DEGRADED_FEEDS",
                "reason": ",".join(meta_payload["degraded_feeds"])}
    return {"collector": "identity_shards", "status": "DEGRADED_US_FALLBACK"}


def parse_sec_universe(raw: bytes) -> list[dict[str, Any]]:
    """Parse SEC company_tickers.json or company_tickers_exchange.json into sorted unique CIK records."""
    doc = json.loads(raw.decode("utf-8"))
    by_cik: dict[int, dict[str, Any]] = {}
    if isinstance(doc, dict) and isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list):
        fields = doc["fields"]
        if not {"cik", "ticker", "name"}.issubset(fields):
            raise ValueError("SEC_UNIVERSE_SCHEMA_INVALID")
        ci, ti, ni = fields.index("cik"), fields.index("ticker"), fields.index("name")
        ei = fields.index("exchange") if "exchange" in fields else None
        for row in doc["data"]:
            if not isinstance(row, list) or len(row) <= max(ci, ti, ni):
                continue
            try:
                cik = int(row[ci])
            except (TypeError, ValueError):
                continue
            ticker = str(row[ti] or "").strip().upper()
            name = str(row[ni] or "").strip()
            exchange = str(row[ei] or "").strip() if ei is not None and len(row) > ei else ""
            if cik <= 0 or not ticker:
                continue
            entry = by_cik.setdefault(cik, {"cik": cik, "tickers": [], "name": name, "exchange": exchange})
            if ticker not in entry["tickers"]:
                entry["tickers"].append(ticker)
    elif isinstance(doc, dict):
        for item in doc.values():
            if not isinstance(item, dict):
                continue
            try:
                cik = int(item.get("cik_str"))
            except (TypeError, ValueError):
                continue
            ticker = str(item.get("ticker") or "").strip().upper()
            name = str(item.get("title") or "").strip()
            if cik <= 0 or not ticker:
                continue
            entry = by_cik.setdefault(cik, {"cik": cik, "tickers": [], "name": name, "exchange": ""})
            if ticker not in entry["tickers"]:
                entry["tickers"].append(ticker)
    else:
        raise ValueError("SEC_UNIVERSE_SCHEMA_INVALID")
    result = []
    for cik in sorted(by_cik):
        row = by_cik[cik]
        row["tickers"].sort()
        result.append(row)
    return result


def sec_http_fetcher() -> Callable[[str], bytes]:
    from sec_contact_headers import sec_identity_headers

    headers = sec_identity_headers()

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise ValueError("SEC_REDIRECT_REFUSED")

    opener = urllib.request.build_opener(NoRedirect)

    def fetch(url: str) -> bytes:
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in ALLOWED_SEC_HOSTS
            or parsed.port not in (None, 443)
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
        ):
            raise ValueError("SEC_URL_REFUSED")
        with opener.open(urllib.request.Request(url, headers=headers), timeout=45) as resp:
            raw = resp.read(SEC_MAX_PAYLOAD_BYTES + 1)
        if len(raw) > SEC_MAX_PAYLOAD_BYTES:
            raise ValueError("SEC_PAYLOAD_TOO_LARGE")
        return raw

    return fetch


def collect_sec_companyfacts(
    root: Path,
    now: datetime,
    *,
    fetch: Callable[[str], bytes] | None = None,
    limiter: SecRateLimiter | None = None,
    batch_size: int = DEFAULT_SEC_BATCH_SIZE,
    max_rps: float = DEFAULT_SEC_RPS,
    item_ttl_hours: float = 168.0,
    cache_dir: Path | None = None,
    cache_max_bytes: int = SEC_CACHE_MAX_BYTES,
    cache_max_age_days: float = SEC_CACHE_MAX_AGE_DAYS,
    lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Incrementally cache SEC companyfacts for the full SEC-listed universe at <= 8 req/s.

    Every SEC request holds the shared SEC fair-access lock (same lock as the publication slot); the bulk files live outside
    the runtime root and are age/size pruned."""
    if batch_size <= 0 or batch_size > 2000:
        raise ValueError("SEC_BATCH_SIZE_INVALID")
    rate = limiter or SecRateLimiter(max_rps=max_rps)
    if rate.max_rps > MAX_SEC_RPS:
        raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
    if fetch is None:
        fetch = sec_http_fetcher()

    runtime = Path(root).resolve()
    base_dir = Path(cache_dir).resolve() if cache_dir is not None else companyfacts_cache_dir(runtime)
    if base_dir == runtime or runtime in base_dir.parents:
        raise ValueError("SEC_CACHE_INSIDE_RUNTIME")
    ciks_dir = _assert_inside(base_dir, base_dir / "ciks")
    ciks_dir.mkdir(parents=True, exist_ok=True)
    tickers_file = _assert_inside(base_dir, base_dir / "company_tickers.json")

    def locked_fetch(url: str) -> bytes:
        rate.acquire()  # the rate-limit sleep happens here, before the lock is taken (C5: no sleep inside the SEC lock)
        with sec_lock.sec_fair_access(runtime, wait_seconds=lock_wait_seconds):
            return fetch(url)

    need_tickers = True
    if tickers_file.is_file():
        mtime = datetime.fromtimestamp(tickers_file.stat().st_mtime, timezone.utc)
        if 0 <= (now - mtime).total_seconds() < 24 * 3600:
            need_tickers = False
    if need_tickers:
        try:
            tickers_raw = locked_fetch(SEC_TICKERS_URL)
        except sec_lock.SecLockBusy:
            return {"collector": "sec_companyfacts", "status": "SKIPPED_SEC_BUSY"}
        atomic_write_bytes(tickers_file, tickers_raw)
    else:
        tickers_raw = tickers_file.read_bytes()

    universe = parse_sec_universe(tickers_raw)
    if not universe:
        raise ValueError("SEC_UNIVERSE_EMPTY")
    # F6: CIKs that filed in the last 12 quarters (EDGAR full-index, written by the universe_prices job) but have no current ticker follow the current-ticker CIKs: backtest-only members.
    import sec_full_index
    n_current = len(universe)
    known = {item["cik"] for item in universe}
    universe += [{"cik": c, "tickers": [], "name": h["name"], "exchange": ""}
                 for c, h in sorted(sec_full_index.load_cached(cache_path(runtime, "universe_prices").parent / "fullindex", now.date()).items(), key=lambda kv: kv[1]["lf"], reverse=True) if c not in known]

    prev = load_fresh_cache(root, "sec_companyfacts", now, max_age_hours=30 * 24.0)
    prev_entries: dict[str, Any] = {}
    prev_cursor = 0
    prev_stall = ((prev or {}).get("payload") or {}).get("stall") if prev else None
    if prev and isinstance(prev.get("payload"), dict):
        if isinstance(prev["payload"].get("ciks"), dict):
            prev_entries = dict(prev["payload"]["ciks"])
        if isinstance(prev["payload"].get("cursor"), int) and prev["payload"]["cursor"] >= 0:
            prev_cursor = prev["payload"]["cursor"] % len(universe)

    fetched = 0
    skipped_fresh = 0
    failed = 0
    ttl_seconds = item_ttl_hours * 3600.0
    total = len(universe)
    processed = 0
    cursor = prev_cursor
    busy = False
    # 8b: the capturer cohort goes first every run (stale or missing only; fresh ones cost no request). Without this the rolling cursor left 33 of the
    # 40 SEC capturers without companyfacts, so the P/S band had only the 4 sealed quarters and every name fell to PS_HISTORY_SHORT.
    try:
        import active_pool
        cohort = set(active_pool.symbols(runtime))   # v3.5.9: the dynamic pool (the static layers only before the first pool)
    except (OSError, ValueError, KeyError, TypeError):
        cohort = set()
    queue = [n for n, entry in enumerate(universe) if cohort.intersection(entry["tickers"])]
    # F02: the real root cause of the flip-flop is the 4 GiB size eviction (about 2/3 of the universe), so the cohort is exempt from it.
    keep = frozenset(f"{universe[n]['cik']:010d}" for n in queue)
    # F5: every CIK gets a compact PIT record (scripts/pit_store.py) when its file is fetched, so eviction of the bulk file no longer shrinks the universe. Order after the cohort:
    # current-ticker CIKs without a record (US-listed first), then records older than a week, oldest first. The rotating cursor below only runs when this queue is empty.
    import pit_store
    import universe_pit as upit
    pit_dir = base_dir.parent / "sec_pit"
    have: dict[int, float] = {}
    pit_written = pit_failed = 0
    stale_ts = now.timestamp() - pit_store.REFRESH_DAYS * 86400.0
    try:   # a bad store, index or exchange file must never stop the bulk-cache job: the queue is just the cohort then (pit_error names why)
        have = pit_store.listing(pit_dir)
        try:
            listed = {x["cik"] for x in upit.parse_exchange_lines((base_dir / "company_tickers_exchange.json").read_bytes()) if x["exchange"].lower() in upit.US_EXCHANGES}
        except (OSError, ValueError):
            listed = None
        queued = set(queue)
        queue += sorted((n for n in range(total) if universe[n]["cik"] not in have and n not in queued),
                        key=lambda n: (n >= n_current, listed is not None and universe[n]["cik"] not in listed, n if n >= n_current else universe[n]["cik"]))
        queue += sorted((n for n in range(total) if have.get(universe[n]["cik"], stale_ts) < stale_ts and n not in queued), key=lambda n: have[universe[n]["cik"]])
        pit_error = None
    except Exception as err:  # noqa: BLE001 - one job must never crash the collector run (house pattern: leopold_13f)
        pit_error = type(err).__name__
    # CIKs that answered 404 (no XBRL companyfacts) are not asked again for a week; the payload carries them between runs
    stale_day = (now - timedelta(days=pit_store.REFRESH_DAYS)).date().isoformat()
    empty: dict[str, str] = {k: v for k, v in ((prev or {}).get("payload", {}).get("empty") or {}).items() if v >= stale_day}

    def pit_write(doc: dict[str, Any], cik: int, file: Path) -> bool:
        nonlocal pit_written, pit_failed
        try:
            pit_store.write(pit_dir, pit_store.record(doc, cik, now.date(), file.stat().st_mtime_ns))
            have[cik] = now.timestamp()
            pit_written += 1
            return True
        except Exception:  # noqa: BLE001 - the bulk file is cached anyway; the record is a side product and must never fail the fetch
            pit_failed += 1   # the bulk file is cached anyway; the next run or the universe job's catch-up writes the record
            return False

    fails: dict[str, Any] = {k: v for k, v in ((prev or {}).get("payload", {}).get("fails") or {}).items() if isinstance(v, dict)}
    quarantine_from = (now - timedelta(days=PIT_QUARANTINE_DAYS)).date().isoformat()
    quarantined = {k for k, v in fails.items() if fail_quarantined(v) and str(v.get("last")) > quarantine_from}
    run_fails: dict[str, tuple[str, bool]] = {}   # this run's failing CIKs; recorded once each after the loop
    not_found = 0   # 404 answers are requests too: they count toward the batch
    while (queue or processed < total) and fetched + not_found < batch_size and (deadline is None or clock_fn() < deadline):
        index, rotating = (queue.pop(0), False) if queue else (cursor, True)
        item = universe[index]
        cik = item["cik"]
        cik_key = f"{cik:010d}"
        cik_file = _assert_inside(base_dir, ciks_dir / f"CIK{cik_key}.json")
        meta = prev_entries.get(cik_key)
        fresh = False
        if isinstance(meta, dict) and cik_file.is_file():
            stamp = _parse_utc(meta.get("collected_at"))
            if stamp is not None and 0 <= (now - stamp).total_seconds() < ttl_seconds:
                fresh = True
        if cik_key in empty or (not item["tickers"] and have.get(cik, 0.0) >= stale_ts):
            fresh = True   # a 404 of this week, or a historical CIK (no ticker) whose record is current: only the compact record is kept for it, never the bulk file
        if cik_key in quarantined or cik_key in run_fails:
            fresh = True   # quarantined: not asked again until the 7 days pass; already failed this run: not asked twice (the cursor revisits the queue)
        if fresh:
            skipped_fresh += 1
            if cik not in have:   # resident and fresh, but no record yet: build it from the file, no request
                try:
                    pit_write(json.loads(cik_file.read_bytes().decode("utf-8")), cik, cik_file)
                except (OSError, ValueError, UnicodeError):
                    pit_failed += 1
        else:
            url = SEC_COMPANYFACTS_URL.format(cik=cik)
            try:
                raw = locked_fetch(url)
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict) or int(parsed.get("cik", -1)) != cik:
                    raise ValueError("SEC_COMPANYFACTS_CIK_MISMATCH")
                atomic_write_bytes(cik_file, raw)
                recorded = pit_write(parsed, cik, cik_file)
                if item["tickers"]:
                    prev_entries[cik_key] = {
                        "cik": cik,
                        "tickers": item["tickers"],
                        "collected_at": _iso(now),
                        "sha256": _sha256_bytes(raw),
                        "bytes": len(raw),
                    }
                elif recorded:   # historical CIK: the record is all T2 needs, the multi-MB file would only compete with the current names in the 4 GiB cache
                    cik_file.unlink(missing_ok=True)
                else:   # no record yet: keep the file (the next run builds the record from it, no request) and do not ask again for a week
                    empty[cik_key] = now.date().isoformat()
                fetched += 1
                fails.pop(cik_key, None)
                run_fails.pop(cik_key, None)
            except sec_lock.SecLockBusy:
                busy = True
                break
            except urllib.error.HTTPError as err:
                if err.code != 404:
                    run_fails[cik_key] = fail_reason(err)
                else:
                    fails.pop(cik_key, None)
                    run_fails.pop(cik_key, None)   # no XBRL companyfacts for this CIK (a pre-2009 filer, a fund): an empty record, so the queue moves on and asks again after a week
                    not_found += 1
                    empty[cik_key] = now.date().isoformat()
                    try:
                        pit_store.write(pit_dir, {"v": pit_store.VERSION, "cik": cik, "at": now.date().isoformat(), "m": None, "i": [], "r": {}, "c": None, "facts": {}})
                        have[cik] = now.timestamp()
                    except OSError:
                        pit_failed += 1
            except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err:
                run_fails[cik_key] = fail_reason(err)
        if rotating:
            cursor = (cursor + 1) % total
            processed += 1

    # Batch guard: a burst of failures is a SEC-side or network problem, never per-CIK data. It counts as failed (STALE can fire) and quarantines nothing;
    # a non-retryable class only quarantines when other requests of the run succeeded (the CIK failed alone).
    today = now.date().isoformat()
    ok_day = today if fetched + not_found > 0 else str(((prev or {}).get("payload") or {}).get("ok_day") or "")
    n_new = len(run_fails)
    if n_new >= 20 or (n_new >= 3 and n_new * 10 >= rate.requests):
        failed += n_new
    else:
        for key, (reason, retry) in run_fails.items():
            first = (fails.get(key) or {}).get("first", today)
            # shortcut: "others succeeded" means any success on or after the CIK's first failure day, not in this very run; upgrade if SEC outages hide behind one stale CIK
            fail_record(fails, key, reason, retry or ok_day < first, now)
            if not fail_quarantined(fails.get(key)):
                failed += 1
    quar_keys = [k for k, v in fails.items() if fail_quarantined(v) and str(v.get("last")) > quarantine_from]
    n_quarantined = len(quar_keys)
    n_uncovered = sum(1 for k in quar_keys if int(k) not in have)   # quarantined CIKs that already have a PIT record are counted in `records`

    pruned = prune_companyfacts_cache(
        ciks_dir, prev_entries, now, max_bytes=cache_max_bytes, max_age_days=cache_max_age_days, keep=keep
    )
    payload = {
        "universe_count": total,
        "cached_count": len(prev_entries),
        "cache_pruned": pruned,
        "pit": {"written": pit_written, "failed": pit_failed, "records": len(have)},
        "stall": stall_next(prev_stall, now, failed, len(have), busy),
        "empty": empty,
        "fails": fails,
        "ok_day": ok_day,
        "quarantined_uncovered": n_uncovered,
        "quarantined": n_quarantined,
        "cursor": cursor,
        "max_rps": rate.max_rps,
        "batch_size": batch_size,
        "last_run": {
            "fetched": fetched,
            "skipped_fresh": skipped_fresh,
            "failed": failed,
            "requests": rate.requests,
        },
        "ciks": prev_entries,
    }
    write_stamped_cache(
        root,
        "sec_companyfacts",
        payload,
        now=now,
        max_age_hours=COLLECTOR_SPECS["sec_companyfacts"]["max_age_hours"],
        source_meta={"tickers_source": SEC_TICKERS_URL, "max_rps": rate.max_rps},
    )
    return {
        "collector": "sec_companyfacts",
        "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if failed == 0 else "PARTIAL"),
        "universe_count": total,
        "cached_count": len(prev_entries),
        "fetched": fetched,
        "skipped_fresh": skipped_fresh,
        "failed": failed,
        "quarantined": n_quarantined,
        "pit_written": pit_written,
        "pit_failed": pit_failed,
        **({"pit_error": pit_error} if pit_error else {}),
        "max_rps": rate.max_rps,
    }


SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
UNIVERSE_RECORD_MAX_AGE_DAYS = 7.0       # a record older than this is refreshed (the weekly cycle)
UNIVERSE_SAVE_EVERY = 400
UNIVERSE_FAILURES_MAX = 3
UNIVERSE_TEXT_DOCS = ("10-K", "10-K405", "10-KT", "10-K/A")


def _universe_save(root: Path, now: datetime, state: dict[str, Any], base_dir: Path, universe_count: int, complete: bool) -> None:
    import sec_universe_t11a as t11
    summary = t11.summary(state["records"], universe_count)
    payload = {**state, "summary": summary, "complete": complete, "mapping_sha256": t11.mapping_sha256(),
               "gate": t11.gate(summary, (state.get("receipt") or {}).get("anchor_audit") or {})}
    write_stamped_cache(root, "sec_universe", payload, now=now, max_age_hours=COLLECTOR_SPECS["sec_universe"]["max_age_hours"],
                        source_meta={"tickers_source": SEC_TICKERS_URL, "max_rps": DEFAULT_SEC_RPS})


def collect_sec_universe(
    root: Path,
    now: datetime,
    *,
    fetch: Callable[[str], bytes] | None = None,
    limiter: SecRateLimiter | None = None,
    max_rps: float = DEFAULT_SEC_RPS,
    cache_dir: Path | None = None,
    lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    force: bool = False,
    max_items: int | None = None,
    macro: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """T11a weekly job: classify and score every SEC-listed filer (<= 8 req/s, incremental, resumable, deadline-bound).

    Per CIK: submissions (SIC, latest 10-K) over the network; companyfacts from the local cache written by `sec_companyfacts` (no request);
    the 10-K page only for layer candidates. Records are persisted in `data/cache/sec_universe/latest.json` every 400 items, so a killed or
    deadline-stopped run resumes with the stalest records first. When every record is under 7 days old the job returns SKIPPED_FRESH without a request."""
    import sec_universe_t11a as t11
    rate = limiter or SecRateLimiter(max_rps=max_rps)
    if rate.max_rps > MAX_SEC_RPS:
        raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
    fetch = fetch or sec_http_fetcher()
    runtime = Path(root).resolve()
    base_dir = Path(cache_dir).resolve() if cache_dir is not None else companyfacts_cache_dir(runtime)
    if base_dir == runtime or runtime in base_dir.parents:
        raise ValueError("SEC_CACHE_INSIDE_RUNTIME")
    tickers_file = base_dir / "company_tickers.json"

    def locked_fetch(url: str) -> bytes:
        rate.acquire()   # sleeps before the lock is taken
        with sec_lock.sec_fair_access(runtime, wait_seconds=lock_wait_seconds):
            return fetch(url)

    try:
        if not tickers_file.is_file() or not 0 <= (now - datetime.fromtimestamp(tickers_file.stat().st_mtime, timezone.utc)).total_seconds() < 24 * 3600:
            atomic_write_bytes(tickers_file, locked_fetch(SEC_TICKERS_URL))
    except sec_lock.SecLockBusy:
        return {"collector": "sec_universe", "status": "SKIPPED_SEC_BUSY"}
    except (OSError, ValueError):
        if not tickers_file.is_file():
            raise
    universe = parse_sec_universe(tickers_file.read_bytes())
    prev = load_fresh_cache(root, "sec_universe", now, ignore_age=True)
    state = {"records": dict(prev["payload"].get("records", {}))} if prev and isinstance(prev.get("payload"), dict) else {"records": {}}
    if prev and isinstance(prev.get("payload"), dict) and prev["payload"].get("rotation"):
        state["rotation"] = prev["payload"]["rotation"]   # F06: a partial run keeps the last complete rotation instead of dropping it
    records: dict[str, dict[str, Any]] = state["records"]
    day = now.date().isoformat()
    floor = (now - timedelta(days=UNIVERSE_RECORD_MAX_AGE_DAYS)).date().isoformat()
    todo = sorted((item for item in universe if force or not records.get(f"{item['cik']:010d}") or (records[f"{item['cik']:010d}"].get("u") or "") < floor),
                  key=lambda item: ((records.get(f"{item['cik']:010d}") or {}).get("u") or "", item["cik"]))
    if not todo:
        return {"collector": "sec_universe", "status": "SKIPPED_FRESH", "universe": len(universe), "records": len(records)}
    mapping = t11.load_mapping()
    ciks_dir = base_dir / "ciks"
    done = failed = texts = 0
    busy = False
    for item in todo:
        if (deadline is not None and clock_fn() >= deadline) or (max_items is not None and done >= max_items):
            break
        cik = item["cik"]
        key = f"{cik:010d}"
        try:
            subs = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8"))
            if int(subs.get("cik", -1)) != cik:
                raise ValueError("SEC_SUBMISSIONS_CIK_MISMATCH")
        except sec_lock.SecLockBusy:
            busy = True
            break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError):
            old = records.get(key) or {}
            fails = int(old.get("f", 0)) + 1
            if old.get("st") not in (None, "FETCH_FAILED", "NO_SUBMISSIONS") and fails < UNIVERSE_FAILURES_MAX:
                records[key] = {**old, "f": fails}   # F06: one transient failure keeps the last good record (older than the floor, so the cycle stays partial and retries)
                failed += 1
                continue
            records[key] = {"c": cik, "t": item["tickers"][0] if item["tickers"] else None, "n": item["name"][:40], "s": None, "l": None, "b": None, "h": 0, "sc": 0.0,
                            "sb": "NO_REVENUE_BASIS", "q": None, "y": None, "stale": False, "st": "NO_SUBMISSIONS" if fails >= UNIVERSE_FAILURES_MAX else "FETCH_FAILED",
                            "f": fails, "u": day if fails >= UNIVERSE_FAILURES_MAX else None}
            failed += 1
            continue
        sic = str(subs.get("sic") or "") or None
        facts = None
        facts_path = ciks_dir / f"CIK{key}.json"
        if facts_path.is_file():
            try:
                facts = json.loads(facts_path.read_bytes().decode("utf-8"))
            except (OSError, ValueError, UnicodeError):
                facts = None
        metrics = t11.facts_metrics(facts, cik, now.date())
        text = None
        if t11.needs_text(sic, metrics, mapping):
            recent = (subs.get("filings") or {}).get("recent") or {}
            for form, acc, doc in zip(recent.get("form", []), recent.get("accessionNumber", []), recent.get("primaryDocument", [])):
                if form in UNIVERSE_TEXT_DOCS and doc:
                    try:
                        text = t11.item1_text(locked_fetch(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc.rsplit('/', 1)[-1]}"))
                        texts += 1
                    except sec_lock.SecLockBusy:
                        busy = True
                    except (OSError, ValueError, UnicodeError):
                        text = None
                    break
            if busy:
                break
        records[key] = t11.build_record(cik, item["tickers"][0] if item["tickers"] else None, str(subs.get("name") or item["name"]), sic, metrics, text, mapping, day)
        done += 1
        if done % UNIVERSE_SAVE_EVERY == 0:
            _universe_save(root, now, state, base_dir, len(universe), False)
    # F06: complete = no record older than the cycle floor and no FETCH_FAILED (a deadline-stopped run leaves old records, so it is partial)
    complete = not busy and all((r := records.get(f"{i['cik']:010d}")) and (r.get("u") or "") >= floor and r.get("st") != "FETCH_FAILED" for i in universe)
    state["receipt"] = {"mapping_sha256": t11.mapping_sha256(), "anchor_audit": t11.anchor_audit(records, {t: i["cik"] for i in universe for t in i["tickers"]})}
    if complete:
        import rotation_t11b as t11b
        state["rotation"] = t11b.advance_from_records(records, (prev or {}).get("payload", {}).get("rotation"), macro if macro is not None else _macro_payload(root, now), now)
    if state.get("rotation"):   # F05: ranks carry the proxy label until the anchor audit passes
        label = t11.gate(t11.summary(records, len(universe)), state["receipt"]["anchor_audit"])["label"]
        state["rotation"] = {k: ({**v, "label": label} if isinstance(v, dict) else v) for k, v in state["rotation"].items()}
    _universe_save(root, now, state, base_dir, len(universe), complete)
    if complete:
        write_stamped_cache(root, "sec_universe_shards", t11.lookup_shards(records), now=now, max_age_hours=COLLECTOR_SPECS["sec_universe"]["max_age_hours"])
    return {"collector": "sec_universe", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if complete and failed == 0 else "PARTIAL"), "universe": len(universe),
            "processed": done, "failed": failed, "texts": texts, "remaining": len(todo) - done - failed, "requests": rate.requests, "complete": complete,
            "max_rps": rate.max_rps}


UNIVERSE_PRICES_MAX_NAMES = 400        # lines per hourly run at most (the time budget binds first): the first 3y fill takes about 20 runs
UNIVERSE_PRICES_MAX_SECONDS = 900.0    # own budget inside the 40 min collector deadline; measured about 2.7 s per line, so about 330 lines per run
UNIVERSE_PRICES_MIN_INTERVAL = 0.6     # seconds between Yahoo requests (the admitted limit is 2 req/s)
UNIVERSE_PRICES_TERMINAL_PER_RUN = 150  # SEC submissions lookups per run (about 25 s at 6.5 req/s) for price series that ended and backtest-only members
UNIVERSE_PRICES_UNIVERSE_DAYS = 7      # the PIT universe is rebuilt weekly from the companyfacts cache
UNIVERSE_PRICES_SAVE_EVERY = 100
UNIVERSE_PRICES_CANDIDATE_CAP = 1000    # names refreshed daily; every other eligible line once a week


def _collect_universe_prices(
    root: Path,
    now: datetime,
    *,
    fetch: Callable[[str], tuple[bytes, str]] | None = None,
    sec_fetch: Callable[[str], bytes] | None = None,
    limiter: SecRateLimiter | None = None,
    max_rps: float = DEFAULT_SEC_RPS,
    max_names: int = UNIVERSE_PRICES_MAX_NAMES,
    min_interval: float = UNIVERSE_PRICES_MIN_INTERVAL,
    max_seconds: float | None = UNIVERSE_PRICES_MAX_SECONDS,
    rebuild_seconds: float | None = None,
    candidate_cap: int = UNIVERSE_PRICES_CANDIDATE_CAP,
    universe_only: bool = False,
    cache_dir: Path | None = None,
    lines_dir: Path | None = None,
    pit_dir: Path | None = None,
    lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """T1 U2/U4: resumable 3y daily close+volume backfill of the PIT universe (scripts/universe_pit.py), Yahoo only for prices, SEC only for the
    ticker list and the terminal reason of ended series. Manifest data/cache/universe_prices/latest.json, bars data/cache/universe_prices/bars/<TICKER>.json,
    PIT store <companyfacts cache dir>/../sec_pit (scripts/pit_store.py: compact first-filed facts per CIK, survives the companyfacts eviction). `universe_only` rebuilds the universe and stops (no price fetch,
    no rights gate); the rebuild stops at `rebuild_seconds` (resumable, the previous universe stays in use meanwhile). `lines_dir` = where the SEC ticker file is
    read and refreshed (default: the companyfacts cache dir); `pit_dir` = the PIT store (default: next to it, <cache dir>/../sec_pit). Daily Yahoo requests: candidate lines every day, every other line once a week on its own weekday
    (universe_prices.plan); first fetch 3y, later only the days since the last bar."""
    import build_t05_prices_fx as t05
    import universe_prices as up
    runtime = Path(root).resolve()
    if not universe_only and not t05.price_gate.price_provider_admitted(t05.PROVIDER_ID, runtime, today=now.date()):
        return {"collector": "universe_prices", "status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    rate = limiter or SecRateLimiter(max_rps=max_rps)
    base_dir = Path(cache_dir).resolve() if cache_dir is not None else companyfacts_cache_dir(runtime)
    if base_dir == runtime or runtime in base_dir.parents:
        raise ValueError("SEC_CACHE_INSIDE_RUNTIME")
    sec = sec_fetch

    def locked_fetch(url: str) -> bytes:
        nonlocal sec
        sec = sec or sec_http_fetcher()
        rate.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=lock_wait_seconds):
            return sec(url)

    today, day = now.date(), now.date().isoformat()
    lines_file = (Path(lines_dir).resolve() if lines_dir is not None else base_dir) / "company_tickers_exchange.json"
    try:
        if not lines_file.is_file() or not 0 <= (now - datetime.fromtimestamp(lines_file.stat().st_mtime, timezone.utc)).total_seconds() < 24 * 3600:
            atomic_write_bytes(lines_file, locked_fetch(SEC_TICKERS_EXCHANGE_URL))
    except sec_lock.SecLockBusy:
        return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY"}
    except (OSError, ValueError):
        if not lines_file.is_file():
            raise
    prev = load_fresh_cache(runtime, "universe_prices", now, ignore_age=True)
    state: dict[str, Any] = dict(prev["payload"]) if prev and isinstance(prev.get("payload"), dict) else {}
    names: dict[str, dict[str, Any]] = state.setdefault("names", {})
    terms: dict[str, dict[str, Any]] = state.setdefault("terms", {})   # terminal reason per backtest-only CIK (it may have no price line)
    uni = state.get("universe")
    rebuilt = universe_only or not uni or (today - date.fromisoformat(uni["asof"])).days >= UNIVERSE_PRICES_UNIVERSE_DAYS
    started = clock_fn()

    def out_of_time() -> bool:
        return (deadline is not None and clock_fn() >= deadline) or (max_seconds is not None and clock_fn() - started >= max_seconds)

    def save() -> None:
        state["settle"] = {k: v for k, v in up.settle(state["universe"]["members"], names, today, terms).items() if k != "eligible_rows"}
        write_stamped_cache(runtime, "universe_prices", state, now=now, max_age_hours=COLLECTOR_SPECS["universe_prices"]["max_age_hours"],
                            source_meta={"provider": t05.PROVIDER_ID, "min_interval": min_interval, "kv": False})

    if rebuilt:
        import sec_universe_t11a as t11
        sec_doc = load_fresh_cache(runtime, "sec_universe", now, ignore_age=True)
        records = ((sec_doc or {}).get("payload", {}).get("records") or {})
        facts_doc = load_fresh_cache(runtime, "sec_companyfacts", now, ignore_age=True)
        last_tickers = {int(k): v["tickers"][0] for k, v in ((facts_doc or {}).get("payload", {}).get("ciks") or {}).items() if v.get("tickers")}
        last_tickers.update({int(k): r["t"] for k, r in records.items() if r.get("t") and int(k) not in last_tickers})
        try:
            import active_pool
            cohort = active_pool.symbols(runtime)
        except (OSError, ValueError, KeyError, TypeError):
            cohort = []
        import sec_full_index
        fi_dir = cache_path(runtime, "universe_prices").parent / "fullindex"
        try:
            index_run = sec_full_index.refresh(fi_dir, today, now, locked_fetch)
        except sec_lock.SecLockBusy:
            index_run = {"fetched": 0, "failed": 0, "busy": True}   # the cached quarters still count
        cap_seconds = rebuild_seconds if rebuild_seconds is not None else up.REBUILD_MAX_SECONDS
        if deadline is not None:
            cap_seconds = min(cap_seconds, max(0.0, deadline - clock_fn()))
        if max_seconds is not None:   # one budget for the full-index refresh, the rebuild, the price fetches and the terminal lookups
            cap_seconds = min(cap_seconds, max(0.0, max_seconds - (clock_fn() - started)))
        built = up.rebuild(lines_file.read_bytes(), base_dir / "ciks", (Path(pit_dir).resolve() if pit_dir is not None else base_dir.parent / "sec_pit"), today, historical=sec_full_index.load_cached(fi_dir, today),
                           sic={int(k): r.get("s") for k, r in records.items()}, last_tickers=last_tickers, names={int(k): r.get("n", "") for k, r in records.items()},
                           cohort_tickers=cohort, top_ciks=[r["c"] for r in t11.ranked(records)[:up.TOP_N]], cap=candidate_cap, max_seconds=cap_seconds, clock_fn=clock_fn,
                           listing={int(k): v.get("xd") or v.get("x301d") for k, v in terms.items() if "xd" in v})   # exchange-listing evidence from the terminal lookups (None = looked up, never listed)
        if built["complete"]:
            uni = state["universe"] = {k: built[k] for k in ("asof", "receipt", "members")} | {"rebuild_seconds": built["seconds"], "full_index": index_run}
            keep_bars = {t for m in uni["members"] for t in m["lines"]} | set(_global_price_targets(runtime, now))
            gone = up.prune_bars(cache_path(runtime, "universe_prices").parent / "bars", keep_bars, now.timestamp())
            for t in gone:
                names.pop(t, None)
            uni["bars_pruned"] = len(gone)
        elif not uni:
            return {"collector": "universe_prices", "status": "PARTIAL_UNIVERSE_SCAN", "scanned": built["scanned"], "remaining": built["remaining"], "seconds": built["seconds"]}
        else:
            rebuilt = False   # the cap stopped the scan: keep the previous universe, the next run resumes
    if universe_only:
        if not rebuilt:
            return {"collector": "universe_prices", "status": "PARTIAL_UNIVERSE_SCAN", "scanned": built["scanned"], "remaining": built["remaining"], "seconds": built["seconds"]}
        save()
        return {"collector": "universe_prices", "status": "UNIVERSE_OK", "seconds": built["seconds"], "scanned": built["scanned"], "receipt": uni["receipt"]}
    members = uni["members"]
    tickers = sorted(t for m in members for t in m["lines"])
    todo = up.plan(members, names, today)
    global_targets = _global_price_targets(runtime, now)
    global_todo = [s for s in global_targets if (names.get(s) or {}).get("u") != day]
    bars_dir = cache_path(runtime, "universe_prices").parent / "bars"

    def ended_lookups() -> list[dict[str, Any]]:
        """The members whose price ended (or that are backtest-only) and whose terminal reason is missing (see universe_prices.needs_terminal)."""
        return [m for m in members if up.needs_terminal(m, names, today, terms)]

    if not todo and not global_todo and not ended_lookups() and not rebuilt:
        return {"collector": "universe_prices", "status": "SKIPPED_FRESH", "lines": len(tickers)}
    yahoo = t05.RateLimiter(min_interval, sleep_fn=sleep_fn)
    done = failed = lookups = global_done = 0
    busy = False
    for t in todo:
        if done >= max_names or out_of_time():
            break
        names[t] = up.refresh(t, names.get(t), bars_dir, fetch or t05.default_http_fetch, yahoo, today, sleep_fn)
        failed += names[t]["s"] == "FETCH_FAILED"
        done += 1
        if done % UNIVERSE_PRICES_SAVE_EVERY == 0:
            save()
    for t in global_todo:
        if done >= max_names or global_done >= GLOBAL_PRICES_BATCH_PER_RUN or out_of_time():
            break
        names[t] = up.refresh(t, names.get(t), bars_dir, fetch or t05.default_http_fetch, yahoo, today, sleep_fn)
        failed += names[t]["s"] == "FETCH_FAILED"
        done += 1
        global_done += 1
        if done % UNIVERSE_PRICES_SAVE_EVERY == 0:
            save()
    for m in ended_lookups():
        if lookups >= UNIVERSE_PRICES_TERMINAL_PER_RUN or out_of_time():
            break
        line = next((t for t in m["lines"] if t in names), None)
        try:
            doc = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=m["cik"])).decode("utf-8"))
            anchor = (names.get(line) or {}).get("last") or m.get("lf")   # the last bar, else (backtest-only, no price) the last filing the index saw
            recent = (doc.get("filings") or {}).get("recent") or {}
            reason = up.terminal_reason(recent, date.fromisoformat(anchor) if anchor else None, today, str(doc.get("sic") or "") or None)
            if m.get("bt"):
                live = m.get("own") and any(up.is_live(names[t]) for t in m["lines"] if t in names)   # a still-trading own line has no terminal event, whatever form was filed
                terms[f"{m['cik']:010d}"] = {"term": up.LIVE_OTC if live else reason, "xd": up.delisting_day(recent), "x301d": up.item_day(recent, "3.01"), "x103d": up.item_day(recent, "1.03"), "tu": day}
            else:
                names[line].update(term=reason, x301d=up.item_day(recent, "3.01"), x103d=up.item_day(recent, "1.03"), tu=day)
        except sec_lock.SecLockBusy:
            busy = True
            break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError):
            failed += 1
        lookups += 1
    save()
    receipt = state["settle"]
    complete = not busy and receipt["complete"] and done >= len(todo) and failed == 0
    return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if complete else "PARTIAL"), "lines": len(tickers), "processed": done,
            "failed": failed, "remaining": len(todo) - done, "terminal_lookups": lookups, "members": receipt["members"], "eligible": receipt["eligible"],
            "complete": complete, "universe_rebuilt": rebuilt}


def collect_universe_prices(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Failure isolation for `_collect_universe_prices`: any error becomes a named FAILED_SOURCE result (like leopold_13f), so it can never stop sec_universe or the slot path behind it."""
    try:
        return _collect_universe_prices(*args, **kwargs)
    except sec_lock.SecLockBusy:
        return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY"}
    except Exception as err:  # noqa: BLE001
        return {"collector": "universe_prices", "status": "FAILED_SOURCE", "error": type(err).__name__}


def collect_news_radar(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Failure isolation for scripts/v352_news_radar.py: any error becomes a named FAILED_SOURCE result, so it can never stop the jobs or the slot path behind it."""
    try:
        import v352_news_radar as radar

        return radar.collect(*args, **kwargs)
    except Exception as err:  # noqa: BLE001
        return {"collector": "news_radar", "status": "FAILED_SOURCE", "error": type(err).__name__}


def _macro_payload(root: Path, now: datetime) -> dict[str, Any] | None:
    cached = load_fresh_cache(root, "macro_industry", now, ignore_age=True)
    return cached["payload"] if cached and isinstance(cached.get("payload"), dict) else None


def rights_gate(root: Path, name: str, now: datetime) -> list[str]:
    """Provider ids this collector needs that the public-data rights gate does not admit today (empty list = go)."""
    claims = GATE_CLAIMS.get(name)
    if not claims:
        return []
    import public_data_provider_gate as gate

    policy = gate.load_public_data_policy(Path(root), today=now.date())
    return sorted({
        c[0] for c in claims
        if gate.public_data_source_admission(
            {"provider_id": c[0], "jurisdiction": c[1], "venue": c[2], "data_kind": c[3], "publication_scope": "public_line_display"}, policy,
        ) is not None
    })


_FPI_CURRENCY = {"TSM": "TWD", "ASX": "TWD", "CCJ": "CAD"}


def _sec_6k_observations(t04a: Any, ticker: str, cik: int, filing: dict[str, str], get: Callable[[str], bytes]) -> list[dict[str, Any]]:
    """Quarterly revenue observations of one 6-K: the primary document first, then at most a few other .htm files of the filing."""
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{filing['acc'].replace('-', '')}/"
    names = [filing["primary"]]
    tried_index = False
    while names:
        name = names.pop(0)
        url = base + name
        raw = get(url)
        obs = t04a.parse_sec_6k_exhibit(raw, filed=filing["filed"], source_url=url, accession=filing["acc"],
                                        default_currency=_FPI_CURRENCY.get(ticker, "USD"))
        if obs:
            return obs
        if not tried_index:
            tried_index = True
            if len(raw) > NONUS_COVER_MAX_BYTES:
                return []
            items = json.loads(get(base + "index.json").decode("utf-8")).get("directory", {}).get("item", [])
            names = [i["name"] for i in items if str(i.get("name", "")).lower().endswith((".htm", ".html"))
                     and "-index" not in i["name"] and i["name"] != filing["primary"]][:NONUS_INDEX_FILES_PER_FILING]
    return []


def collect_nonus_revenue(
    root: Path,
    now: datetime,
    *,
    fetch: Callable[[str], bytes] | None = None,
    force: bool = False,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_rps: float = NONUS_MAX_RPS,
) -> dict[str, Any]:
    """T04a daily job: FPI quarterly revenue from SEC 6-K exhibits and the TWSE/TPEx monthly ledger -> `revenue_trend_basis` per symbol.

    Cache `data/cache/nonus_revenue/latest.json`: payload.bases {SYMBOL: basis} (what scripts/ladder_inputs.py reads), payload.reasons,
    and the incremental ledgers (parsed 6-K accessions, TW months). Re-runs fetch only new 6-Ks, so the cold start is the only big run.
    """
    spec = COLLECTOR_SPECS["nonus_revenue"]
    if not force and _is_fresh_for_refresh(root, "nonus_revenue", now, spec["refresh_hours"]):
        return {"collector": "nonus_revenue", "status": "SKIPPED_FRESH"}
    import nonus_revenue_t04a as t04a

    limiter = SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn)
    raw = fetch or (lambda url: t04a.fetch_public_bytes(url)[0])
    state = {"requests": 0, "failed": 0}
    runtime = Path(root).resolve()

    def get(url: str) -> bytes:
        if state["requests"] >= NONUS_MAX_REQUESTS or (deadline is not None and clock_fn() >= deadline):
            raise TimeoutError("NONUS_BUDGET_EXHAUSTED")
        state["requests"] += 1
        limiter.acquire()  # sleeps here, never inside the SEC lock
        if (urlparse(url).hostname or "").endswith("sec.gov"):
            with sec_lock.sec_fair_access(runtime, wait_seconds=SEC_LOCK_WAIT_SECONDS):
                return raw(url)
        return raw(url)

    prev = load_fresh_cache(root, "nonus_revenue", now, ignore_age=True) or {}  # ledgers accumulate: never dropped for age; the max age stamps the derived bases written below
    ledger = prev.get("payload", {}) if isinstance(prev.get("payload"), dict) else {}
    sec6k: dict[str, dict[str, Any]] = {t: dict(v) for t, v in (ledger.get("sec6k") or {}).items()}
    tw_months: dict[str, dict[str, Any]] = {s: dict(v) for s, v in (ledger.get("tw_months") or {}).items()}
    bases: dict[str, Any] = {}
    reasons: dict[str, str] = {}
    results: dict[str, dict[str, Any]] = {}
    since = (now.date() - timedelta(days=NONUS_6K_LOOKBACK_DAYS)).isoformat()
    busy = False

    for ticker, cik in t04a.fpi_issuers(runtime).items():
        done = sec6k.setdefault(ticker, {})
        try:
            recent = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").decode("utf-8"))["filings"]["recent"]
            todo = [{"acc": a, "filed": f, "primary": p} for a, form, f, p in
                    zip(recent["accessionNumber"], recent["form"], recent["filingDate"], recent["primaryDocument"])
                    if form in ("6-K", "6-K/A") and f >= since and p and (a not in done or 0 < done[a].get("failed", 0) < 3)]
            first = state["requests"]
            for filing in todo:
                if (len({o["end"] for v in done.values() for o in v.get("obs", [])}) >= NONUS_QUARTERS_WANTED
                        or state["requests"] - first >= NONUS_ISSUER_REQUESTS):
                    break
                try:
                    done[filing["acc"]] = {"filed": filing["filed"], "obs": _sec_6k_observations(t04a, ticker, cik, filing, get)}
                except (sec_lock.SecLockBusy, TimeoutError):
                    raise
                except (OSError, ValueError, KeyError, TypeError, t04a.NonUsSourceError):
                    state["failed"] += 1
                    done[filing["acc"]] = {"filed": filing["filed"], "obs": [], "failed": done.get(filing["acc"], {}).get("failed", 0) + 1}
        except sec_lock.SecLockBusy:
            busy = True
        except TimeoutError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            state["failed"] += 1
        for acc in [a for a, v in done.items() if v.get("filed", "") < since]:
            del done[acc]   # keep the ledger inside the look-back window
        obs = [o for v in done.values() for o in v.get("obs", [])]
        results[ticker] = t04a.build_basis_from_quarters(
            obs, report_day=now.date(), source_label="SEC 6-K exhibits",
            source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=6-K")
    for source_id, url, suffix in (("TWSE", t04a.TWSE_MONTHLY_URL, ".TW"), ("TPEX", t04a.TPEX_MONTHLY_URL, ".TWO")):
        symbols = [s for s in t04a.tw_issuers(runtime) if s.endswith(suffix)]
        try:
            feed_raw = get(url)
            _cache_tw_raw_feed(runtime, source_id, feed_raw)
            fresh = t04a.parse_tw_monthly_feed(feed_raw, source_id=source_id, source_url=url, symbols=symbols)
        except (TimeoutError, OSError, ValueError, t04a.NonUsSourceError):
            state["failed"] += 1
            fresh = {}
        for sym, rec in fresh.items():
            tw_months[sym] = t04a.merge_monthly_history(tw_months.get(sym), rec["months"])
        for sym in symbols:
            results[sym] = t04a.aggregate_tw_monthly_to_trend_basis(
                sym, tw_months.get(sym, {}), report_day=now.date(), source_id=source_id, source_url=url)
    for sym, res in results.items():
        if res.get("status") == "OK" and res.get("revenue_trend_basis") is not None:
            bases[sym] = res["revenue_trend_basis"]
        else:
            reasons[sym] = str(res.get("reason") or "NO_DATA")
    payload = {"bases": bases, "reasons": reasons, "sec6k": sec6k, "tw_months": tw_months, "requests": state["requests"],
               "coverage": t04a.summarize_t04a_coverage(results, results.keys())}
    write_stamped_cache(root, "nonus_revenue", payload, now=now, max_age_hours=spec["max_age_hours"],
                        source_meta={"max_rps": limiter.max_rps})
    return {"collector": "nonus_revenue", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if state["failed"] == 0 else "PARTIAL"),
            "bases": len(bases), "targets": len(results), "requests": state["requests"], "failed": state["failed"]}


NONSEC_FUND_MAX_RPS = 1.0
NONSEC_MAX_STORED_SYMBOLS = 2000
GLOBAL_PRICES_BATCH_PER_RUN = 60


def _cache_tw_raw_feed(root: Path, source_id: str, raw_bytes: bytes) -> None:
    """Persist the full TWSE/TPEx monthly revenue OpenAPI JSON locally so dynamic_pool screens all ~1,900 Taiwan stocks with zero extra HTTP requests."""
    try:
        parsed = json.loads(raw_bytes.decode("utf-8-sig"))
        if not isinstance(parsed, list) or not parsed:
            return
        fname = "twse.json" if source_id == "TWSE" else "tpex.json"
        target = _assert_inside(root, Path(root) / "data" / "cache" / "tw_monthly_feeds" / fname)
        atomic_write_bytes(target, raw_bytes)
    except (OSError, ValueError, UnicodeError):
        pass


def _global_price_targets(root: Path, now: datetime) -> list[str]:
    """Non-US global symbols whose daily OHLCV bars should be kept fresh in universe_prices/bars/."""
    import yahoo_timeseries as yts
    out: list[str] = []
    seen: set[str] = set()
    try:
        import active_pool
        for s in active_pool.global_symbols(root):
            up_s = str(s).upper()
            if up_s.endswith(yts.NON_SEC_SUFFIXES) and up_s not in seen:
                seen.add(up_s)
                out.append(up_s)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    ns_doc = load_fresh_cache(root, "nonsec_fundamentals", now, ignore_age=True)
    for s in sorted(((ns_doc or {}).get("payload") or {}).get("symbols") or ()):
        up_s = str(s).upper()
        if up_s.endswith(yts.NON_SEC_SUFFIXES) and up_s not in seen:
            seen.add(up_s)
            out.append(up_s)
    return out


def collect_nonsec_fundamentals(
    root: Path,
    now: datetime,
    *,
    fetch: Callable[[str], bytes] | None = None,
    force: bool = False,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_rps: float = NONSEC_FUND_MAX_RPS,
) -> dict[str, Any]:
    """Global non-SEC quarterly/annual fundamentals (Yahoo timeseries, accumulated across runs for 8Q YoY) and full-market TW monthly revenue YoY.

    Cache `data/cache/nonsec_fundamentals/latest.json`: payload.symbols {SYM: {yahooKey: [{asOfDate, currencyCode, reportedValue:{raw}}]}},
    payload.tw {SYM: {latest_month, monthly_revenue_twd, monthly_yoy, ytd_yoy, currency, source_url}}, payload.reasons {SYM: reason},
    payload.cursor (rotating index across all global non-US common stocks in identity_shards_latest.json).
    One breaker for the feed: three failed reads in a row end the Yahoo pass (the names keep their previous cache row)."""
    spec = COLLECTOR_SPECS["nonsec_fundamentals"]
    denied = rights_gate(root, "nonsec_fundamentals", now)   # run_all checks it too; a direct call must not bypass the gate
    if denied:
        return {"collector": "nonsec_fundamentals", "status": "SKIPPED_RIGHTS_GATE", "providers": denied}
    if not force and _is_fresh_for_refresh(root, "nonsec_fundamentals", now, spec["refresh_hours"]):
        return {"collector": "nonsec_fundamentals", "status": "SKIPPED_FRESH"}
    import build_t05_prices_fx as t05
    import dynamic_pool as dp
    import global_universe as gu
    import nonus_revenue_t04a as t04a
    import yahoo_timeseries as yts

    runtime = Path(root).resolve()
    raw = fetch or (lambda url: t05.default_http_fetch(url)[0])
    limiter = SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn)
    prev = load_fresh_cache(root, "nonsec_fundamentals", now, ignore_age=True) or {}
    old = prev.get("payload", {}) if isinstance(prev.get("payload"), dict) else {}
    symbols: dict[str, Any] = dict(old.get("symbols") or {})
    fetched_at: dict[str, str] = {
        str(k).upper(): str(v)
        for k, v in ((old.get("fetched_at") or {}).items() if isinstance(old.get("fetched_at"), dict) else ())
    }
    tw: dict[str, Any] = dict(old.get("tw") or {})
    reasons: dict[str, str] = {}
    failed = streak = 0
    now_stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    p2 = int(now.timestamp())
    p1 = p2 - 4 * 365 * 86400
    try:
        pool_cfg = dp.load_config(runtime / "config" / "dynamic-pool-v1.json") if (runtime / "config" / "dynamic-pool-v1.json").is_file() else dp.load_config()
    except (OSError, ValueError):
        pool_cfg = {}
    batch_size = int((pool_cfg.get("candidates") or {}).get("global_fund_batch_per_run", 40))
    prev_cursor = int(old.get("cursor") or 0) if isinstance(old.get("cursor"), int) else 0
    targets, next_cursor, total_global = gu.select_nonsec_batch(runtime, cursor=prev_cursor, batch_size=batch_size, cfg=pool_cfg)
    for sym in targets:
        if streak >= 3 or (deadline is not None and clock_fn() >= deadline):
            reasons[sym] = "FEED_BREAKER_OR_DEADLINE"
            continue
        limiter.acquire()
        try:
            fresh_series = yts.parse(raw(yts.url_for(sym, p1, p2)))
            symbols[sym] = yts.merge_series(symbols.get(sym), fresh_series)
            fetched_at[sym] = now_stamp
            streak = 0
        except (OSError, ValueError, KeyError, TypeError) as err:
            failed += 1
            streak += 1
            reasons[sym] = type(err).__name__
    if len(symbols) > NONSEC_MAX_STORED_SYMBOLS:
        try:
            import active_pool
            pool_keep = {str(s).upper() for s in active_pool.global_symbols(runtime)}
        except (OSError, ValueError, KeyError, TypeError):
            pool_keep = set()
        keep_now = set(targets) | pool_keep
        extras = sorted((k for k in symbols if k not in keep_now), key=lambda k: (fetched_at.get(k, ""), k))
        for drop_k in extras[: max(0, len(symbols) - NONSEC_MAX_STORED_SYMBOLS)]:
            symbols.pop(drop_k, None)
            fetched_at.pop(drop_k, None)
    try:   # v3.5.8 U6: the Taiwan listings of the pool's ADRs (2330.TW of TSM, 3711.TW of ASX) read the same monthly feed: an ADR filer's 20-F lags, the parent's monthly revenue does not
        parents = [str(v["listing"]).upper() for v in t05.load_adr_map(runtime / "config" / "option-adr-map-v1.json").values() if str(v.get("listing", "")).upper().endswith((".TW", ".TWO"))]
    except (OSError, ValueError, KeyError, TypeError):
        parents = []
    issuers = list(dict.fromkeys([*t04a.tw_issuers(runtime), *parents]))
    if not rights_gate(root, "nonus_revenue", now):
        for source_id, url, suffix in (("TWSE", t04a.TWSE_MONTHLY_URL, ".TW"), ("TPEX", t04a.TPEX_MONTHLY_URL, ".TWO")):
            try:
                limiter.acquire()
                feed_raw = raw(url)
                _cache_tw_raw_feed(runtime, source_id, feed_raw)
                for sym, rec in t04a.parse_tw_monthly_feed(feed_raw, source_id=source_id, source_url=url,
                                                           symbols=[s for s in issuers if s.endswith(suffix)]).items():
                    tw[sym] = {k: rec[k] for k in ("latest_month", "monthly_revenue_twd", "monthly_yoy", "ytd_yoy", "currency", "source_url")}
            except (OSError, ValueError, t04a.NonUsSourceError):
                failed += 1
    payload = {"symbols": symbols, "fetched_at": fetched_at, "tw": tw, "reasons": reasons, "cursor": next_cursor, "global_nonus_total": total_global}
    write_stamped_cache(root, "nonsec_fundamentals", payload, now=now, max_age_hours=spec["max_age_hours"], source_meta={"max_rps": max_rps})
    return {"collector": "nonsec_fundamentals", "status": "OK" if failed == 0 else "PARTIAL", "symbols": len(symbols), "tw": len(tw), "failed": failed, "global_nonus_total": total_global}


PRICES_FX_MIN_SECONDS = 300.0


def collect_prices_fx_job(root: Path, now: datetime, *, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, collect: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """T05 daily job: Yahoo daily closes + ECB FX (<= 2 req/s, provider gate inside) -> data/cache/prices/latest.json, the file the seal reads."""
    spec = COLLECTOR_SPECS["prices_fx"]
    import build_t05_prices_fx as t05
    if deadline is not None and deadline - clock_fn() < PRICES_FX_MIN_SECONDS:  # one uninterruptible provider run needs headroom inside the task deadline
        return {"collector": "prices_fx", "status": "SKIPPED_DEADLINE"}

    target = _assert_inside(root, Path(root) / "data" / "cache" / "prices" / "latest.json")
    if not force and target.is_file():
        try:
            cached_prices = json.loads(target.read_text(encoding="utf-8"))
            stamp = _parse_utc(cached_prices.get("generated_at"))
        except (OSError, ValueError):
            cached_prices, stamp = None, None
        if stamp is not None and 0 <= (now - stamp).total_seconds() < spec["refresh_hours"] * 3600.0:
            try:
                import active_pool  # noqa: PLC0415
                pool_doc = active_pool.load(Path(root))
                cached_syms_map = (cached_prices or {}).get("symbols")
                if pool_doc is not None and isinstance(cached_syms_map, dict):
                    pool_syms = set(active_pool.symbols(Path(root)))
                    has_missing = bool(pool_syms - set(cached_syms_map))
                else:
                    has_missing = False
            except (OSError, ValueError, KeyError, TypeError):
                has_missing = False
            if not has_missing:
                return {"collector": "prices_fx", "status": "SKIPPED_FRESH"}
    shares: dict[str, Any] = {}
    try:
        import active_pool  # noqa: PLC0415
        import ladder_inputs  # noqa: PLC0415  (lazy: it imports this module)

        index = ladder_inputs.facts_index(Path(root), now)
        for sym in active_pool.symbols(Path(root)):
            _, path = index.get(sym.upper(), (None, None))
            info = t05.extract_sec_dei_shares(json.loads(path.read_text(encoding="utf-8"))) if path and path.is_file() else None
            if info:
                shares[sym] = info
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        doc = (collect or t05.collect_prices_fx)(now=now, shares_map=shares, root=Path(root))
    except t05.price_gate.PublicPricesProviderError:
        return {"collector": "prices_fx", "status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    t05.write_cache_atomic(target, doc)
    return {"collector": "prices_fx", "status": "OK", "quoted": doc["summary"]["quoted"], "no_quote": doc["summary"]["no_quote"]}


LEOPOLD_13F_MIN_SECONDS = 300.0
LEOPOLD_13F_MAX_REQUESTS = 400   # one full run is about 150 (8 fund periods, 13D/G, 7 panel filers x 2 periods); the cap stops a runaway, not a normal run
LEOPOLD_13F_MAX_RPS = 4.0
LEOPOLD_13F_RETRY_HOURS = 6.0   # after a failed or PARTIAL run: no full rerun every hour


def collect_leopold_13f(
    root: Path,
    now: datetime,
    *,
    fetch: Callable[[str], bytes] | None = None,
    force: bool = False,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_rps: float = LEOPOLD_13F_MAX_RPS,
) -> dict[str, Any]:
    """T10 daily job: Leopold 13F history, QoQ, fixed panel and 13D/G reconciliation -> data/cache/leopold_13f_t10_latest.json, the file the
    seal's l13f block reads. SEC only (no catalog provider, so no rights-gate claim); every request takes the SEC fair-access lock and the limiter.
    A run that does not end COMPLETE keeps the previous file (the block is withheld anyway) and is retried by the next hourly run.
    """
    spec = COLLECTOR_SPECS["leopold_13f"]
    if deadline is not None and deadline - clock_fn() < LEOPOLD_13F_MIN_SECONDS:
        return {"collector": "leopold_13f", "status": "SKIPPED_DEADLINE"}
    target = _doc_cache_path(root, "leopold_13f")
    if not force and _doc_fresh_within(target, now, spec["refresh_hours"]):
        return {"collector": "leopold_13f", "status": "SKIPPED_FRESH"}
    attempt = target.with_name("leopold_13f_t10_attempt.json")
    if not force and _doc_fresh_within(attempt, now, LEOPOLD_13F_RETRY_HOURS):
        return {"collector": "leopold_13f", "status": "SKIPPED_BACKOFF"}
    import leopold_13f_t10 as t10

    limiter = SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn)
    runtime = Path(root).resolve()
    state = {"requests": 0}
    raw = fetch

    def get(url: str) -> bytes:
        if state["requests"] >= LEOPOLD_13F_MAX_REQUESTS or (deadline is not None and clock_fn() >= deadline):
            raise TimeoutError("LEOPOLD_13F_BUDGET_EXHAUSTED")
        state["requests"] += 1
        limiter.acquire()  # sleeps here, never inside the SEC lock
        with sec_lock.sec_fair_access(runtime, wait_seconds=SEC_LOCK_WAIT_SECONDS):
            return raw(url)

    def failed(result: dict[str, Any]) -> dict[str, Any]:
        atomic_write_bytes(attempt, json.dumps({"generated_at": _iso(now)}).encode("utf-8"))
        return result

    try:
        panel = t10.load_panel()
        raw = raw or t10.sec_fetcher(tuple(f["cik"] for f in panel["filers"]), pace=0.0)  # the limiter above paces, outside the SEC lock
        submissions = get(t10.SUBMISSIONS)
        index = t10.ticker_index(runtime / "data" / "cache" / "v21" / "company_tickers_exchange.json")
        document = t10.build(lambda url: submissions if url == t10.SUBMISSIONS else get(url), index, now)
        t10.build_extras(get, document, json.loads(submissions.decode("utf-8")), index, now, panel=panel)
    except sec_lock.SecLockBusy:
        return {"collector": "leopold_13f", "status": "SKIPPED_SEC_BUSY", "requests": state["requests"]}
    except Exception as err:  # one job must never crash the collector run (SecContactError, IncompleteRead, IndexError ...)
        return failed({"collector": "leopold_13f", "status": "FAILED_SOURCE", "error": type(err).__name__, "requests": state["requests"]})
    if document.get("refresh_status") != "COMPLETE":
        return failed({"collector": "leopold_13f", "status": "PARTIAL_KEPT_PREVIOUS", "refresh_status": document.get("refresh_status"), "requests": state["requests"]})
    attempt.unlink(missing_ok=True)
    atomic_write_bytes(target, json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    return {"collector": "leopold_13f", "status": "OK", "period": document["filing"]["period"], "requests": state["requests"],
            "extras": document.get("extras_status")}


SEC_FILINGS_MIN_SECONDS = 120.0
SEC_FILINGS_MAX_REQUESTS = 800   # 61 submissions plus the documents the filing readers open; the cap stops a runaway, not a normal run
SEC_FILINGS_FAILURES_MAX = 3


def collect_sec_filings(
    root: Path,
    now: datetime,
    *,
    fetch: Callable[[str], bytes] | None = None,
    limiter: SecRateLimiter | None = None,
    max_rps: float = DEFAULT_SEC_RPS,
    lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS,
    deadline: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    force: bool = False,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """v3.4.9 daily job (items 9, 10, 12): per US company of the screened layers, its SEC submissions and the filing documents sec_filings_t12 reads
    (merger forms; shelf, 424B5 and ATM sales; order announcements). <= 8 req/s under the SEC lock, the limiter and the shared deadline; no KV.
    A name that fails keeps its last good record (three failures in a row mark it FETCH_FAILED); a run stopped by the deadline is PARTIAL and
    resumes with the stalest names first."""
    spec = COLLECTOR_SPECS["sec_filings"]
    if deadline is not None and deadline - clock_fn() < SEC_FILINGS_MIN_SECONDS:
        return {"collector": "sec_filings", "status": "SKIPPED_DEADLINE"}
    fresh = load_fresh_cache(root, "sec_filings", now, max_age_hours=spec["refresh_hours"]) if spec["refresh_hours"] > 0 else None
    import corporate_actions as actions
    import sec_filings_t12 as t12
    runtime = Path(root).resolve()
    if not force and fresh is not None and (fresh.get("payload") or {}).get("complete"):   # a PARTIAL run or new pool entrants missing from records trigger catch-up
        try:
            import active_pool
            rec_map = (fresh.get("payload") or {}).get("records") or {}
            pool_us = [s for s in active_pool.symbols(runtime) if "." not in s and actions.SYMBOL.fullmatch(s)]
            missing_entrant = any((s not in rec_map) or (not rec_map[s].get("u") and rec_map[s].get("st") != "NO_CIK") for s in pool_us)
        except (OSError, ValueError, KeyError, TypeError):
            missing_entrant = False
        if not missing_entrant:
            return {"collector": "sec_filings", "status": "SKIPPED_FRESH"}
    rate = limiter or SecRateLimiter(max_rps=max_rps)
    if rate.max_rps > MAX_SEC_RPS:
        raise ValueError("SEC_RATE_LIMIT_EXCEEDED")
    fetch = fetch or sec_http_fetcher()
    base_dir = Path(cache_dir).resolve() if cache_dir is not None else companyfacts_cache_dir(runtime)
    state = {"busy": False}

    def locked_fetch(url: str) -> bytes:
        if rate.requests >= SEC_FILINGS_MAX_REQUESTS:
            raise TimeoutError("SEC_FILINGS_BUDGET_EXHAUSTED")
        rate.acquire()   # sleeps before the lock is taken
        with sec_lock.sec_fair_access(runtime, wait_seconds=lock_wait_seconds):
            return fetch(url)

    try:
        cik_by = {t: e["cik"] for e in parse_sec_universe((base_dir / "company_tickers.json").read_bytes()) for t in e["tickers"]}
        import active_pool
        symbols = sorted(s for s in active_pool.symbols(runtime) if "." not in s and actions.SYMBOL.fullmatch(s))
    except (OSError, ValueError, KeyError, TypeError):
        return {"collector": "sec_filings", "status": "FAILED_NO_COHORT"}
    prev = load_fresh_cache(root, "sec_filings", now, ignore_age=True)
    old = dict(prev["payload"].get("records", {})) if prev and isinstance(prev.get("payload"), dict) else {}
    records: dict[str, dict[str, Any]] = {}
    day, failed, done = now.date().isoformat(), 0, 0
    for sym in sorted(symbols, key=lambda s: str((old.get(s) or {}).get("u") or "")):   # the stalest names first
        if deadline is not None and clock_fn() >= deadline:
            records[sym] = old[sym] if sym in old else {"st": "NOT_REACHED"}
            continue
        cik = cik_by.get(sym)
        if type(cik) is not int:
            records[sym] = {"st": "NO_CIK"}
            continue
        try:
            subs = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8"))
            if int(subs.get("cik", -1)) != cik:
                raise ValueError("SEC_SUBMISSIONS_CIK_MISMATCH")
            try:
                facts = json.loads((base_dir / "ciks" / f"CIK{cik:010d}.json").read_bytes().decode("utf-8"))
            except (OSError, ValueError, UnicodeError):
                facts = None   # no cached companyfacts: only the filing text can name an ATM sale
            records[sym] = {"u": day, "cik": cik, **t12.company_record((subs.get("filings") or {}).get("recent"), cik, now.date(), locked_fetch, facts, old.get(sym), str(subs.get("name") or ""))}
            done += 1
        except sec_lock.SecLockBusy:
            state["busy"] = True
            records[sym] = old[sym] if sym in old else {"st": "NOT_REACHED"}
            break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err:
            if isinstance(err, TimeoutError) and str(err) == "SEC_FILINGS_BUDGET_EXHAUSTED":   # the run's request budget, not this company's failure: stop, the next run resumes
                records[sym] = old[sym] if sym in old else {"st": "NOT_REACHED"}
                break
            prior = old.get(sym) or {}
            fails = int(prior.get("f", 0)) + 1
            records[sym] = {**prior, "f": fails} if prior.get("u") and fails < SEC_FILINGS_FAILURES_MAX else {"st": "FETCH_FAILED", "f": fails}
            failed += 1
    for sym in symbols:
        records.setdefault(sym, old.get(sym) or {"st": "NOT_REACHED"})
    complete = not state["busy"] and all((r.get("u") or "") == day for r in records.values() if r.get("st") != "NO_CIK")
    write_stamped_cache(root, "sec_filings", {"as_of": day, "records": records, "complete": complete, "requests": rate.requests}, now=now, max_age_hours=spec["max_age_hours"])
    return {"collector": "sec_filings", "status": "SKIPPED_SEC_BUSY" if state["busy"] else ("OK" if complete else "PARTIAL"), "names": len(symbols),
            "processed": done, "failed": failed, "requests": rate.requests, "max_rps": rate.max_rps}


def _doc_fresh_within(target: Path, now: datetime, hours: float) -> bool:
    try:
        stamp = _parse_utc(json.loads(target.read_text(encoding="utf-8")).get("generated_at"))
    except (OSError, ValueError):
        return False
    return stamp is not None and 0 <= (now - stamp).total_seconds() < hours * 3600.0


def run_all(
    root: Path,
    *,
    collectors: tuple[str, ...] = COLLECTOR_ORDER,
    now: datetime | None = None,
    sec_batch_size: int = DEFAULT_SEC_BATCH_SIZE,
    sec_max_rps: float = DEFAULT_SEC_RPS,
    force: bool = False,
    deadline_seconds: float = COLLECTOR_DEADLINE_SECONDS,
    clock_fn: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    ref_now = now or _utc_now()
    results: list[dict[str, Any]] = []
    deadline = clock_fn() + deadline_seconds   # overall budget: nothing starts after it, subprocess timeouts shrink to what is left

    def bounded_runner(cmd: list[str], cwd: Path, timeout: int, env: dict[str, str]) -> int:
        return _run_subprocess(cmd, cwd, max(1, min(timeout, int(deadline - clock_fn()))), env)

    # R1-F4: never run inside or across a publication slot window (start - 5 min to the slot task limit).
    if cadence.overlaps_slot(ref_now, cadence.COLLECTOR_TASK_LIMIT_MINUTES):
        return {
            "schema": "V345_OFFSLOT_RUN_V1",
            "ran_at": _iso(ref_now),
            "results": [],
            "failed": 0,
            "skipped": "SLOT_WINDOW_OVERLAP",
            "real_kv_puts": 0,
        }
    for name in collectors:
        if name not in COLLECTOR_SPECS:
            raise ValueError(f"UNKNOWN_COLLECTOR:{name}")
        if clock_fn() >= deadline:
            results.append({"collector": name, "status": "SKIPPED_DEADLINE"})
            continue
        denied = rights_gate(root, name, ref_now)
        if denied:
            results.append({"collector": name, "status": "SKIPPED_RIGHTS_GATE", "providers": denied})
            continue
        try:
            if name in SUBPROCESS_COLLECTORS:
                # SEC-touching subprocess collectors hold the shared SEC fair-access lock for the whole step.
                fn = {
                    "macro_industry": collect_macro_industry,
                    "public_events": collect_public_events,
                    "zh_names": collect_zh_names,
                    "identity_shards": collect_identity_shards,
                }[name]
                try:
                    with sec_lock.sec_fair_access(root, wait_seconds=SEC_LOCK_WAIT_SECONDS):
                        res = fn(root, ref_now, force=force, runner=bounded_runner)
                except sec_lock.SecLockBusy:
                    res = {"collector": name, "status": "SKIPPED_SEC_BUSY"}
            elif name == "sec_companyfacts":
                res = collect_sec_companyfacts(
                    root,
                    ref_now,
                    batch_size=sec_batch_size,
                    max_rps=sec_max_rps,
                    deadline=deadline,
                    clock_fn=clock_fn,
                )
            elif name == "nonus_revenue":
                res = collect_nonus_revenue(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn)
            elif name == "prices_fx":
                res = collect_prices_fx_job(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn)
            elif name == "nonsec_fundamentals":
                res = collect_nonsec_fundamentals(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn)
            elif name == "leopold_13f":
                res = collect_leopold_13f(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn)
            elif name == "sec_filings":
                res = collect_sec_filings(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps)
            elif name == "news_radar":
                res = collect_news_radar(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps)
            elif name == "universe_prices":
                res = collect_universe_prices(root, ref_now, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps)
            elif name == "sec_universe":
                res = collect_sec_universe(root, ref_now, force=False, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps)
            else:
                raise ValueError(f"UNKNOWN_COLLECTOR:{name}")
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as err:
            res = {"collector": name, "status": "FAILED", "error": type(err).__name__}
        results.append(res)
    failed = sum(1 for item in results if item.get("status") == "FAILED")
    return {
        "schema": "V345_OFFSLOT_RUN_V1",
        "ran_at": _iso(ref_now),
        "results": results,
        "failed": failed,
        "real_kv_puts": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", type=Path, default=ROOT)
    parser.add_argument("--collectors", default=",".join(COLLECTOR_ORDER))
    parser.add_argument("--sec-batch-size", type=int, default=DEFAULT_SEC_BATCH_SIZE)
    parser.add_argument("--sec-max-rps", type=float, default=DEFAULT_SEC_RPS)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--offline-check", action="store_true")
    args = parser.parse_args(argv)
    root = args.runtime_root.resolve()
    if not (root / "scripts" / "v345_collect.py").is_file():
        print("V345_COLLECT_ROOT_INVALID", file=sys.stderr)
        return 1
    if args.sec_max_rps <= 0 or args.sec_max_rps > MAX_SEC_RPS:
        print("V345_COLLECT_RATE_LIMIT_INVALID", file=sys.stderr)
        return 1
    selected = tuple(item.strip() for item in args.collectors.split(",") if item.strip())
    if not selected or any(item not in COLLECTOR_SPECS for item in selected):
        print("V345_COLLECT_SELECTOR_INVALID", file=sys.stderr)
        return 1
    if args.offline_check:
        now = _utc_now()
        status = {name: offline_fresh(root, name, now) for name in selected}
        print(json.dumps({"status": "V345_OFFSLOT_CHECK_OK", "fresh": status, "max_rps": args.sec_max_rps, "stale": stale_lines(root, now)}, sort_keys=True))
        return 0
    summary = run_all(
        root,
        collectors=selected,
        sec_batch_size=args.sec_batch_size,
        sec_max_rps=args.sec_max_rps,
        force=args.force,
    )
    if not summary.get("skipped"):  # v3.5.0 T16: local ledger + scoring of the published estimates (no network); never fails the run
        import estimate_scorecard  # noqa: PLC0415

        summary["scorecard"] = estimate_scorecard.run(root, _utc_now())
    summary["stale"] = stale_lines(root, _utc_now())
    print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
