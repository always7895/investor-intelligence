from __future__ import annotations
import os, re
from datetime import datetime, timezone
ENV, _FORMAT = "V342_CLOCK_UTC", re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
def now() -> datetime:
    if (raw := os.environ.get(ENV)) is None: return datetime.now(timezone.utc)
    if not _FORMAT.match(raw): raise ValueError("V342_CLOCK_OVERRIDE_INVALID")
    return datetime.fromisoformat(raw[:-1] + "+00:00")
