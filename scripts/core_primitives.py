"""Shared zero-dependency primitives for Investor Intelligence scripts."""
from __future__ import annotations

import email.utils, hashlib, json, math, os, re, ssl, stat, tempfile, threading, time, urllib.error, urllib.request
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlsplit

_UTC_Z_RE, _DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"), re.compile(r"^\d{4}-\d{2}-\d{2}$")

def utc_now(*, floor_sec: bool = False) -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=0) if floor_sec else now

def utc_iso(dt: datetime | None = None) -> str:
    return (dt or utc_now()).astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")

def parse_utc_iso(raw: Any, *, strict_z: bool = False) -> datetime | None:
    if not isinstance(raw, str): return None
    s = raw if strict_z else raw.strip()
    if not s or (strict_z and not _UTC_Z_RE.fullmatch(s)): return None
    try: dt = datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if strict_z else datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError: return None
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return dt if (not strict_z or utc_iso(dt) == s) else None

def parse_utc_flex(raw: Any) -> datetime | None:
    if (dt := parse_utc_iso(raw)) is not None or not isinstance(raw, str) or not raw.strip(): return dt
    with suppress(TypeError, ValueError, IndexError):
        dt = email.utils.parsedate_to_datetime(raw.strip())
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)) if dt else None
    return None

def parse_iso_day(val: Any) -> date | None:
    if not isinstance(val, str) or not _DAY_RE.fullmatch(val): return None
    try: return date.fromisoformat(val)
    except ValueError: return None

def canonical_day(val: Any) -> bool: return parse_iso_day(val) is not None

def finite_float(val: Any, *, allow_str: bool = False) -> float | None:
    if val is None or isinstance(val, bool) or (not allow_str and not isinstance(val, (int, float))): return None
    try: x = float(val)
    except (TypeError, ValueError, OverflowError): return None
    return x if math.isfinite(x) else None

def pos_float(val: Any, *, allow_str: bool = False) -> float | None:
    x = finite_float(val, allow_str=allow_str)
    return x if x is not None and x > 0 else None

def canon_bytes(val: Any, *, ensure_ascii: bool = False, indent: int | None = None, newline: bool = False, allow_nan: bool = False) -> bytes:
    text = json.dumps(val, ensure_ascii=ensure_ascii, sort_keys=True, separators=None if indent is not None else (",", ":"), indent=indent, allow_nan=allow_nan)
    return (text + ("\n" if newline else "")).encode("utf-8")

def sha256_hex(raw: bytes | str) -> str:
    return hashlib.sha256(raw if isinstance(raw, (bytes, bytearray)) else str(raw).encode("utf-8")).hexdigest()

def assert_no_reparse(path: Path, *, check_file: bool = True, err: str = "UNSAFE_PATH") -> None:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    for item in reversed((path.absolute(), *path.absolute().parents)):
        with suppress(FileNotFoundError):
            meta = item.lstat()
            if stat.S_ISLNK(meta.st_mode) or (getattr(meta, "st_file_attributes", 0) & reparse): raise ValueError(err)
    if check_file and path.exists() and not path.is_file(): raise ValueError(err)

def assert_inside(root: Path, target: Path, *, err: str = "OFFSLOT_PATH_OUTSIDE_ROOT") -> Path:
    r, t = Path(root).resolve(), Path(target).resolve()
    if t != r and r not in t.parents: raise ValueError(err)
    return t

def _no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out: raise ValueError(f"DUPLICATE_KEY:{k}")
        out[k] = v
    return out

def read_bounded_bytes(path: Path, max_bytes: int, *, check_reparse: bool = False, err: str = "FILE_TOO_LARGE") -> bytes:
    if check_reparse: assert_no_reparse(path, err=err)
    if path.stat().st_size > max_bytes: raise ValueError(err)
    raw = path.read_bytes()
    if len(raw) > max_bytes: raise ValueError(err)
    return raw

def read_json(path: Path, *, max_bytes: int | None = None, strict_dup: bool = False, check_reparse: bool = False, err: str = "FILE_TOO_LARGE") -> Any:
    raw = read_bounded_bytes(path, max_bytes, check_reparse=check_reparse, err=err) if max_bytes is not None else path.read_bytes()
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs if strict_dup else None)

def safe_read_json(path: Path, default: Any = None, *, encoding: str = "utf-8") -> Any:
    try: return json.loads(Path(path).read_text(encoding=encoding))
    except (OSError, ValueError, UnicodeError): return default

def atomic_write_bytes(path: Path, raw: bytes, *, fsync_dir: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True); tmp: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=str(path.parent), prefix=f".{path.name}.{os.getpid()}.{threading.get_ident()}.", suffix=".tmp", delete=False) as fh:
            tmp = fh.name; fh.write(raw); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path); tmp = None
        if fsync_dir and hasattr(os, "O_RDONLY"):
            with suppress(OSError):
                dfd = os.open(str(path.parent), os.O_RDONLY)
                try: os.fsync(dfd)
                finally: os.close(dfd)
    finally:
        if tmp is not None:
            with suppress(OSError): Path(tmp).unlink()

def atomic_write_json(path: Path, val: Any, *, ensure_ascii: bool = False, indent: int | None = None, newline: bool = False, allow_nan: bool = False, fsync_dir: bool = True) -> None:
    atomic_write_bytes(path, canon_bytes(val, ensure_ascii=ensure_ascii, indent=indent, newline=newline, allow_nan=allow_nan), fsync_dir=fsync_dir)

def check_https_url(url: str, *, allowed_hosts: Iterable[str] | None = None, allow_query: bool = True, err: str = "URL_REFUSED", exc_cls: type[Exception] = ValueError):
    parts = urlsplit(str(url or "").strip()); host = (parts.hostname or "").lower()
    hosts = {h.lower() for h in allowed_hosts} if allowed_hosts is not None else None
    if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None or parts.port is not None or (hosts is not None and host not in hosts) or (not allow_query and parts.query):
        raise exc_cls(err)
    return parts

def read_bounded_stream(resp: Any, max_bytes: int, *, err: str = "PAYLOAD_TOO_LARGE", exc_cls: type[Exception] = ValueError) -> bytes:
    try: raw = resp.read(max_bytes + 1)
    except TypeError: raw = resp.read()
    if len(raw) > max_bytes: raise exc_cls(err)
    return raw

def make_https_getter(*, allowed_hosts: Iterable[str] | None = None, headers: Mapping[str, str] | None = None, timeout: float = 30.0, max_bytes: int = 12_000_000, allow_redirects: bool = False, allow_query: bool = True, no_proxy: bool = True, use_certifi: bool = False, err: str = "URL_REFUSED", exc_cls: type[Exception] = RuntimeError) -> Callable[..., bytes]:
    hosts = {h.lower() for h in allowed_hosts} if allowed_hosts is not None else None
    class _Guard(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            if not allow_redirects: raise exc_cls(f"{err}:REDIRECT_{code}")
            check_https_url(newurl, allowed_hosts=hosts, allow_query=allow_query, err=err, exc_cls=exc_cls)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)
    cafile = None
    if use_certifi:
        with suppress(ImportError): import certifi; cafile = certifi.where()
    handlers: list[Any] = [urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=cafile)), _Guard()] + ([urllib.request.ProxyHandler({})] if no_proxy else [])
    opener, base_hdrs = urllib.request.build_opener(*handlers), dict(headers or {})
    def _fetch(url: str, *, extra_headers: Mapping[str, str] | None = None, data: bytes | None = None) -> bytes:
        check_https_url(url, allowed_hosts=hosts, allow_query=allow_query, err=err, exc_cls=exc_cls)
        with opener.open(urllib.request.Request(url, data=data, headers={**base_hdrs, **(extra_headers or {})}), timeout=timeout) as resp:
            return read_bounded_stream(resp, max_bytes, err="PAYLOAD_TOO_LARGE", exc_cls=exc_cls)
    return _fetch

class PaceLimiter:
    def __init__(self, *, max_rps: float | None = None, min_interval: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self.min_interval = float(min_interval if min_interval is not None else 1.0 / max(0.1, 4.0 if max_rps is None else float(max_rps)))
        self._clock, self._sleep, self._lock, self._next = clock_fn, sleep_fn, threading.Lock(), 0.0
    def wait(self) -> float:
        with self._lock:
            now = self._clock(); delay = max(0.0, self._next - now)
            if delay > 0: self._sleep(delay); now = self._clock()
            self._next = max(self._next, now) + self.min_interval
            return delay
    acquire = wait

def iter_sec_tickers(doc: Any) -> list[tuple[int, str, str, str]]:
    out: list[tuple[int, str, str, str]] = []
    if isinstance(doc, dict) and isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list):
        idx = {name: i for i, name in enumerate(doc["fields"]) if isinstance(name, str)}
        for row in doc["data"]:
            if isinstance(row, (list, tuple)):
                col = lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else ""
                c, s = col("cik"), str(col("ticker") or "").strip().upper()
                if s and str(c or "").isdigit(): out.append((int(c), s, str(col("name") or col("title") or "").strip(), str(col("exchange") or "").strip()))
    elif isinstance(doc, dict):
        for row in doc.values():
            if isinstance(row, dict):
                c, s = row.get("cik_str", row.get("cik")), str(row.get("ticker") or "").strip().upper()
                if s and str(c or "").isdigit(): out.append((int(c), s, str(row.get("title") or row.get("name") or "").strip(), str(row.get("exchange") or "").strip()))
    return out

def fact_revision_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return str(row.get("filed") or ""), json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

def fact_operand(row: Mapping[str, Any], unit: str) -> dict[str, Any]:
    return {k: row[k] for k in ("start", "end", "filed", "val")} | {"unit": unit}

def valid_filed_fact(row: Any) -> bool:
    return isinstance(row, dict) and canonical_day(row.get("end")) and canonical_day(row.get("filed")) and row["filed"] >= row["end"] and finite_float(row.get("val")) is not None

def latest_facts(rows: Iterable[dict[str, Any]], *, duration: bool, conflicted_ends: set[str] | None = None) -> list[dict[str, Any]]:
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for row in rows:
        if valid_filed_fact(row) and (not duration or canonical_day(row.get("start"))):
            groups.setdefault((row["start"], row["end"]) if duration else (row["end"],), []).append(row)
    result: list[dict[str, Any]] = []
    for group in groups.values():
        filed = max(row["filed"] for row in group); latest = [row for row in group if row["filed"] == filed]
        if any(row["val"] != latest[0]["val"] for row in latest):
            if conflicted_ends is not None: conflicted_ends.add(latest[0]["end"])
        else: result.append(max(latest, key=fact_revision_key))
    return sorted(result, key=fact_revision_key)

def near_period(series: Mapping[str, dict[str, Any]], end: str, days: int, tol: int = 20) -> dict[str, Any] | None:
    target = date.fromisoformat(end) - timedelta(days=days)
    cands = [k for k in series if abs((date.fromisoformat(k) - target).days) <= tol]
    return series[min(cands, key=lambda k: abs((date.fromisoformat(k) - target).days))] if cands else None

def scan_unit_quarter_buckets(rows: Iterable[dict[str, Any]], unit: str):
    series, six_m, nine_m, annual, conflicted = {}, {}, {}, [], set()
    for row in latest_facts(rows, duration=True, conflicted_ends=conflicted):
        days = (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days
        if 80 <= days <= 100 and (row["end"] not in series or fact_revision_key(row) > fact_revision_key(series[row["end"]])): series[row["end"]] = {**row, "unit": unit}
        elif 170 <= days <= 195: six_m[(row["start"], row["end"])] = row
        elif 260 <= days <= 285: nine_m[(row["start"], row["end"])] = row
        elif 350 <= days <= 380: annual.append(row)
    return series, six_m, nine_m, annual, conflicted

def derive_q4_candidates(series: Mapping[str, dict[str, Any]], annual: Iterable[dict[str, Any]], nine_month: Mapping[tuple[str, str], dict[str, Any]], conflicted_ends: set[str], unit: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for year in sorted(annual, key=fact_revision_key):
        cands = [r for r in nine_month.values() if r["start"] == year["start"] and 80 <= (date.fromisoformat(year["end"]) - date.fromisoformat(r["end"])).days <= 100]
        if (ytd := max(cands, key=fact_revision_key) if cands else None) and year["end"] not in conflicted_ends and (year["end"] not in series or series[year["end"]].get("derived") == "annual_minus_9m"):
            row = {**year, "val": year["val"] - ytd["val"], "unit": unit, "derived": "annual_minus_9m", "start": (date.fromisoformat(ytd["end"]) + timedelta(days=1)).isoformat(), "filed": max(year["filed"], ytd["filed"]), "operands": [fact_operand(year, unit), fact_operand(ytd, unit)]}
            if valid_filed_fact(row): out[year["end"]] = row
    return out

def derive_q1_candidates(series: Mapping[str, dict[str, Any]], six_month: Mapping[tuple[str, str], dict[str, Any]], conflicted_ends: set[str], unit: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for ytd6 in sorted(six_month.values(), key=fact_revision_key):
        q2 = series.get(ytd6["end"])
        if not q2 or q2.get("derived") or not (80 <= (date.fromisoformat(q2["end"]) - date.fromisoformat(q2["start"])).days <= 100): continue
        q1_end_dt = date.fromisoformat(q2["start"]) - timedelta(days=1)
        if not (80 <= (q1_end_dt - date.fromisoformat(ytd6["start"])).days <= 100): continue
        q1_end = q1_end_dt.isoformat()
        if q1_end not in conflicted_ends and (q1_end not in series or series[q1_end].get("derived") == "6m_minus_q2"):
            row = {**ytd6, "start": ytd6["start"], "end": q1_end, "filed": max(ytd6["filed"], q2["filed"]), "val": ytd6["val"] - q2["val"], "unit": unit, "derived": "6m_minus_q2", "operands": [fact_operand(ytd6, unit), fact_operand(q2, unit)]}
            if valid_filed_fact(row): out[q1_end] = row
    return out

def ttm_sum(series: Mapping[str, Mapping[str, Any]]) -> float | None:
    keys = sorted(series)[-4:]
    return sum(float(series[k]["val"]) for k in keys) if len(keys) == 4 else None

def yoy_ratio(cur: Any, prior: Any) -> float | None:
    c, p = finite_float(cur), finite_float(prior)
    return (c / p - 1.0) if c is not None and p is not None and p > 0 else None

def gross_margin_from(rev: Any, gross: Any, cost: Any = None) -> float | None:
    r, g, c = finite_float(rev), finite_float(gross), finite_float(cost)
    gp = g if g is not None else ((r - c) if (r is not None and c is not None) else None)
    return (gp / r) if r is not None and r > 0 and gp is not None else None
