#!/usr/bin/env python3
"""v3.5.8 one-time cleanup of leaked outcome temp files in <runtime-root>/data/cache.

Deletes ONLY files named exactly freshness-read-<32 hex>.json, sealed-sync-<32 hex>.json (a retryable primary outcome the :42 retry
did not consume) or sealed-sync-retry-<run id>.json (the leftover of a retry child that timed out) (regular files, not links) that are
older than 24 hours. Anything else, including the sealed-sync-retry-markers folder, is never touched. Run by the installer and at the
start of every production refresh run.
  python sweep_cache_tmp.py --runtime-root <install root>
Prints only counts. Exit 0 also when nothing matched; 2 on a refused path.
"""
import argparse, re, sys, time
from pathlib import Path

PATTERN = re.compile(r"(?:freshness-read|sealed-sync)-[0-9a-f]{32}\.json|sealed-sync-retry-\d{8}T\d{6}Z-[0-9a-f]{12}\.json")
MAX_AGE_SECONDS = 24 * 3600


def sweep(runtime_root: Path, now: float | None = None) -> tuple[int, int]:
    root = Path(runtime_root).resolve()
    cache = (root / "data" / "cache").resolve()
    if root not in cache.parents or cache.name != "cache" or (root / "data" / "cache").is_symlink():
        raise ValueError("CACHE_OUTSIDE_RUNTIME_ROOT")
    if not cache.is_dir():
        return 0, 0
    now = time.time() if now is None else now
    deleted = kept = 0
    for path in cache.iterdir():
        if not PATTERN.fullmatch(path.name) or path.is_symlink() or not path.is_file():
            continue
        if now - path.stat().st_mtime <= MAX_AGE_SECONDS:
            kept += 1
            continue
        try:
            path.unlink()
            deleted += 1
        except OSError:
            kept += 1   # locked on Windows: the next run's sweep gets it
    return deleted, kept


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime-root", type=Path, required=True)
    try:
        deleted, kept = sweep(ap.parse_args().runtime_root)
    except ValueError as e:
        print("SWEEP_REFUSED " + str(e), file=sys.stderr)
        return 2
    print("SWEEP_CACHE_TMP deleted=%d kept=%d" % (deleted, kept))
    return 0


if __name__ == "__main__":
    sys.exit(main())
