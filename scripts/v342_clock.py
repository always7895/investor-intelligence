"""The single clock seam of the v3.4.2 publisher.

Production reads the system UTC clock. Setting V342_CLOCK_UTC to a fixed
YYYY-MM-DDTHH:MM:SSZ instant overrides it (used only by offline harnesses that
need a UTC slot or day rollover). A malformed override is refused, never ignored.
"""
from __future__ import annotations
import os
import re
from datetime import datetime, timezone

ENV = "V342_CLOCK_UTC"
_FORMAT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def now() -> datetime:
    raw = os.environ.get(ENV)
    if raw is None:
        return datetime.now(timezone.utc)
    if not _FORMAT.match(raw):
        raise ValueError("V342_CLOCK_OVERRIDE_INVALID")
    return datetime.fromisoformat(raw[:-1] + "+00:00")
