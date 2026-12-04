"""Shared numeric, quote, tick-limit, instant, hash, and atomic JSON helpers for options & KV scripts."""
from __future__ import annotations
import hashlib, json, math, os, re, tempfile
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path
from typing import Any

LIMIT_TICK, _ISO_DATE_RE = Decimal("0.01"), re.compile(r"\d{4}-\d{2}-\d{2}")

def req(cond: Any, msg: str, exc_cls: type[Exception] = ValueError) -> None:
    if not cond: raise exc_cls(msg)

def is_finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)): return False
    try: return math.isfinite(value)
    except (OverflowError, ValueError, TypeError): return False

is_positive = lambda value: is_finite(value) and value > 0
is_two_sided = lambda bid, ask: is_positive(bid) and is_positive(ask) and bid <= ask
quote_ok = lambda row: isinstance(row, dict) and is_positive(row.get("strike")) and is_two_sided(row.get("bid"), row.get("ask"))
cent_exact = lambda strike: is_positive(strike) and strike == round(strike, 2)

def require_finite(value: Any, name: str, exc_cls: type[Exception] = ValueError) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)): raise exc_cls(f"STRICT_FINITE_NUMBER_REQUIRED: {name}")
    try: number = float(value)
    except (OverflowError, ValueError, TypeError) as err: raise exc_cls(f"STRICT_FINITE_NUMBER_REQUIRED: {name}") from err
    req(math.isfinite(number), f"STRICT_FINITE_NUMBER_REQUIRED: {name}", exc_cls)
    return number

def parse_float(value: Any, *, strip_commas: bool = False) -> float | None:
    if value is None or isinstance(value, bool) or value == "": return None
    try:
        text = str(value).replace(",", "").strip() if strip_commas else None
        number = (float(text) if text else None) if strip_commas else float(value)
    except (TypeError, ValueError, OverflowError): return None
    return number if number is not None and math.isfinite(number) else None

parse_int = lambda value: int(n) if (n := parse_float(value, strip_commas=True)) is not None else None
safe_int = lambda value: 0 if (n := parse_float(value)) is None else max(0, int(n))

def decimal_tick_limit(bid: float, ask: float, theoretical: float, *, buy: bool, tick: Decimal = LIMIT_TICK) -> float | None:
    if not (is_positive(bid) and is_positive(ask) and is_finite(theoretical) and theoretical >= 0 and bid <= ask and tick > 0): return None
    lower, upper = Decimal(str(bid)), Decimal(str(ask))
    model, mid = Decimal(str(theoretical)).quantize(Decimal("0.000000000001")), (lower + upper) / 2
    mid_floor = (mid / tick).to_integral_value(rounding=ROUND_FLOOR) * tick
    first_tick = (lower / tick).to_integral_value(rounding=ROUND_CEILING) * tick
    if first_tick > mid_floor: return None
    snapped = (max(lower, min(mid, model)) / tick).to_integral_value(rounding=ROUND_CEILING if buy else ROUND_FLOOR) * tick
    return float(min(mid_floor, max(first_tick, snapped)).quantize(tick))

def quote_limit_price(bid: float, ask: float | None, *, buy: bool = False, tick: str = "0.01") -> float:
    if not buy and ask is None: return bid
    if buy and bid is None: return ask  # type: ignore[return-value]
    mid = (Decimal(str(bid)) + Decimal(str(ask))) / 2
    rounded = float(mid.quantize(Decimal(tick), rounding=ROUND_CEILING if buy else ROUND_FLOOR))
    return max(bid, min(ask, rounded)) if buy else min(ask, max(bid, rounded))  # type: ignore[arg-type,type-var]

utc_now = lambda: datetime.now(timezone.utc).replace(microsecond=0)
iso_utc = lambda moment: moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
parse_utc_instant = lambda stamp: datetime.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
sha256_text = lambda raw: hashlib.sha256(raw.encode("utf-8")).hexdigest()

def iso_date(value: Any) -> date | None:
    if not isinstance(value, str) or _ISO_DATE_RE.fullmatch(value) is None: return None
    try: return date.fromisoformat(value)
    except ValueError: return None

def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True); temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data); temp.replace(path)

def atomic_write_json(path: Path, value: Any, *, indent: int | None = None, default: Any = None, ensure_ascii: bool = False,
                      allow_nan: bool = True, separators: tuple[str, str] | None = None, mkstemp_fsync: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not mkstemp_fsync:
        atomic_write_bytes(path, json.dumps(value, ensure_ascii=ensure_ascii, indent=indent, default=default, allow_nan=allow_nan, separators=separators).encode("utf-8")); return
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=ensure_ascii, indent=indent, default=default, allow_nan=allow_nan, separators=separators)
            handle.write("\n"); handle.flush(); os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally: tmp.unlink(missing_ok=True)

def health_entry(venue: str, underlying: str, cycle: str, status: str, *, expiry: str | None = None, read: bool = False, two_sided: bool = False, **extra: Any) -> dict[str, Any]:
    return {"venue": venue, "underlying": underlying, "expiry": expiry, "cycle": cycle, "status": status, "read": read, "two_sided": two_sided, **extra}
