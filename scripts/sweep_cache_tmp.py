#!/usr/bin/env python3
import argparse, re, sys, time; from pathlib import Path; PATTERN, MAX_AGE_SECONDS = re.compile(r"(?:freshness-read|sealed-sync)-[0-9a-f]{32}\.json|sealed-sync-retry-\d{8}T\d{6}Z-[0-9a-f]{12}\.json"), 24 * 3600
def sweep(runtime_root: Path, now: float | None = None) -> tuple[int, int]:
    if ((root := Path(runtime_root).resolve()), (cache := (root / "data" / "cache").resolve()), (root not in cache.parents or cache.name != "cache" or (root / "data" / "cache").is_symlink()))[-1]: raise ValueError("CACHE_OUTSIDE_RUNTIME_ROOT")
    if not cache.is_dir(): return 0, 0
    for path in ([((now := _u0), (deleted := _u1), (kept := _u2)) for (_u0, _u1, _u2) in [((time.time() if now is None else now), 0, 0)]], ((path for path in cache.iterdir() if (not (not PATTERN.fullmatch(path.name) or path.is_symlink() or not path.is_file())) if (not ((now - path.stat().st_mtime <= MAX_AGE_SECONDS) and ((kept := (kept + 1)), True)[-1])))))[-1]:
        try: path.unlink(); deleted += 1
        except OSError: kept += 1
    return deleted, kept
def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--runtime-root", type=Path, required=True)
    try: deleted, kept = sweep(ap.parse_args().runtime_root)
    except ValueError as e: print("SWEEP_REFUSED " + str(e), file=sys.stderr); return 2
    print("SWEEP_CACHE_TMP deleted=%d kept=%d" % (deleted, kept)); return 0
sys.exit(main()) if (__name__ == "__main__") else None
