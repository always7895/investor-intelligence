#!/usr/bin/env python3
"""v3.4.5 R1-F4: ONE cross-process SEC fair-access lock shared by the publication slot and the off-slot collector.

Whoever makes SEC requests (the slot's SEC refresh and macro step, the collector's companyfacts requests and its SEC-touching
subprocess collectors) holds this file lock while it does so. Only one holder at a time means the combined request rate can
never exceed the holder's own limiter (the collector's is <= 8 req/s, the slot adapter's about 2.9 req/s).
The lock is non-blocking at the OS level; this module polls it for a bounded time and then raises SecLockBusy.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

import ranking_write_policy as policy

LOCK_RELATIVE = "data/v342-publication/sec-fair-access.lock"
DEFAULT_WAIT_SECONDS = 120.0
POLL_SECONDS = 0.05


class SecLockBusy(ValueError):
    pass


def lock_path(root: Path) -> Path:
    return Path(root) / LOCK_RELATIVE


@contextmanager
def sec_fair_access(
    root: Path,
    *,
    wait_seconds: float | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
):
    path = lock_path(root)
    policy._safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wait = DEFAULT_WAIT_SECONDS if wait_seconds is None else wait_seconds
    deadline = clock_fn() + max(0.0, float(wait))
    while True:
        holder = policy._locked(path)
        try:
            holder.__enter__()
            break
        except OSError:
            if clock_fn() >= deadline:
                raise SecLockBusy("V345_SEC_LOCK_BUSY") from None
            sleep_fn(POLL_SECONDS)
    try:
        yield
    finally:
        holder.__exit__(None, None, None)
