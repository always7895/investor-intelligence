#!/usr/bin/env python3
from __future__ import annotations
import re, runpy, sys
from pathlib import Path
SCRIPTS_DIR, SCRIPT_NAME_RE = Path(__file__).resolve().parent, re.compile(r"^[a-z][a-z0-9_]{1,79}\.py$")
class RepositoryScriptError(ValueError): pass
def resolve_script(name: object, scripts_dir: Path = SCRIPTS_DIR) -> Path:
    value = str(name or "").strip()
    if not SCRIPT_NAME_RE.fullmatch(value): raise RepositoryScriptError("Script name must be one lowercase sibling .py filename")
    orig = scripts_dir / value
    if orig.is_symlink(): raise RepositoryScriptError(f"Reviewed repository script must not be a symlink: {value}")
    if not orig.exists(): raise RepositoryScriptError(f"Reviewed repository script does not exist: {value}")
    if not orig.is_file(): raise RepositoryScriptError(f"Reviewed repository script must be a regular file: {value}")
    target = orig.resolve()
    try: target.relative_to(scripts_dir.resolve())
    except ValueError as exc: raise RepositoryScriptError("Script path escapes the reviewed scripts directory") from exc
    if target == Path(__file__).resolve(): raise RepositoryScriptError("The repository launcher cannot recursively launch itself")
    if not target.is_file() or target.is_symlink(): raise RepositoryScriptError(f"Reviewed repository script does not exist: {value}")
    return target
def run_script(name: object) -> None:
    target, st = resolve_script(name), str(SCRIPTS_DIR)
    if st not in sys.path: sys.path.insert(0, st)
    sys.argv = [str(target), *sys.argv[2:]]; runpy.run_path(str(target), run_name="__main__")
def main() -> int:
    if len(sys.argv) < 2: print("REPOSITORY SCRIPT LAUNCH FAILED: a sibling script name is required"); return 2
    try: run_script(sys.argv[1]); return 0
    except (OSError, RepositoryScriptError) as exc: print(f"REPOSITORY SCRIPT LAUNCH FAILED: {exc}"); return 2
if __name__ == "__main__": raise SystemExit(main())
