"""Test-only native runtime paths without relaxing production path guards (isolated DOS drive via subst)."""
from __future__ import annotations
import atexit, ctypes, os, string, subprocess, tempfile
from pathlib import Path

def _mapping(drive: str) -> str | None:
    buf, query = ctypes.create_unicode_buffer(32768), ctypes.WinDLL("kernel32", use_last_error=True).QueryDosDeviceW
    query.argtypes, query.restype = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32), ctypes.c_uint32
    if query(drive, buf, len(buf)): return buf.value
    if ctypes.get_last_error() in (2, 3): return None
    raise RuntimeError("TEST_RUNTIME_DRIVE_QUERY_FAILED")

class RuntimeTemporaryDirectory:
    """TemporaryDirectory-compatible owner of one strictly scoped test mapping."""
    def __init__(self, *, prefix: str = "runtime-test-"):
        self._temporary = tempfile.TemporaryDirectory(prefix=prefix); self._drive = self._target = None; self._atexit_registered = False
        self.name = self._temporary.name; self.physical_path = Path(self.name).resolve()
        try:
            if os.name != "nt" or not any(part.casefold() in {"_workspace", "_archive"} for part in self.physical_path.parts): return
            for letter in reversed(string.ascii_uppercase[9:]):
                drive = letter + ":"
                if _mapping(drive) is not None or subprocess.run(["subst.exe", drive, str(self.physical_path)], capture_output=True, timeout=15, check=False).returncode: continue
                target = _mapping(drive)
                if target is None or target.casefold() != ("\\??\\" + str(self.physical_path)).casefold(): raise RuntimeError("TEST_RUNTIME_MAPPING_NOT_OWNED")
                self._drive, self._target = drive, target; atexit.register(self._atexit_cleanup); self._atexit_registered = True; self.name = drive + "\\"
                if not os.path.samefile(self.name, self.physical_path): raise RuntimeError("TEST_RUNTIME_MAPPING_NOT_OWNED")
                self.name = str(Path(self.name) / "fixture"); Path(self.name).mkdir(); self.physical_path = self.physical_path / "fixture"; return
            raise RuntimeError("TEST_RUNTIME_NO_UNUSED_DRIVE")
        except BaseException: self.cleanup(); raise
    def _atexit_cleanup(self) -> None:
        try: self.cleanup()
        except (OSError, RuntimeError): pass
    def cleanup(self) -> None:
        try:
            if self._drive is not None:
                if _mapping(self._drive) != self._target: raise RuntimeError("TEST_RUNTIME_MAPPING_OWNERSHIP_CHANGED")
                if subprocess.run(["subst.exe", self._drive, "/D"], capture_output=True, timeout=15, check=False).returncode or _mapping(self._drive) is not None: raise RuntimeError("TEST_RUNTIME_MAPPING_RELEASE_FAILED")
                self._drive = None
        finally:
            if self._drive is None:
                if self._atexit_registered: atexit.unregister(self._atexit_cleanup); self._atexit_registered = False
                self._temporary.cleanup()
    def __enter__(self) -> str: return self.name
    def __exit__(self, exc_type, exc_value, traceback) -> None: self.cleanup()