#!/usr/bin/env python3
from __future__ import annotations
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable
import ranking_write_policy as policy
LOCK_RELATIVE, DEFAULT_WAIT_SECONDS, POLL_SECONDS = "data/v342-publication/sec-fair-access.lock", 120.0, 0.05
class SecLockBusy(ValueError): pass
lock_path = lambda root: Path(root) / LOCK_RELATIVE
@contextmanager
def sec_fair_access(root: Path, *, wait_seconds: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep):
    path = lock_path(root); policy._safe_path(path); path.parent.mkdir(parents=True, exist_ok=True); deadline = clock_fn() + max(0.0, float(DEFAULT_WAIT_SECONDS if wait_seconds is None else wait_seconds))
    while True:
        holder = policy._locked(path)
        try: holder.__enter__(); break
        except OSError:
            if clock_fn() >= deadline: raise SecLockBusy("V345_SEC_LOCK_BUSY") from None
            sleep_fn(POLL_SECONDS)
    try: yield
    finally: holder.__exit__(None, None, None)
