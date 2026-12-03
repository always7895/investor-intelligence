"""Test-only native runtime paths without relaxing production path guards.

When a test checkout and its permitted TEMP both live below _workspace, a
process-local test lifetime uses an unused DOS drive mapping to its own fresh
physical temporary directory. The mapping is not a junction. No file is written
outside TEMP, no existing mapping is replaced, and the production scripts are
neither copied, patched nor given a bypass switch. Negative protected-path cases
still name the actual checkout and literal _workspace paths.
"""
from __future__ import annotations

import atexit
import ctypes
import os
import string
import subprocess
import tempfile
from pathlib import Path


def _mapping(drive: str) -> str | None:
    buffer = ctypes.create_unicode_buffer(32768)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    query = kernel.QueryDosDeviceW
    query.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32)
    query.restype = ctypes.c_uint32
    if query(drive, buffer, len(buffer)):
        return buffer.value
    if ctypes.get_last_error() in (2, 3):
        return None
    raise RuntimeError("TEST_RUNTIME_DRIVE_QUERY_FAILED")


class RuntimeTemporaryDirectory:
    """TemporaryDirectory-compatible owner of one strictly scoped test mapping."""

    def __init__(self, *, prefix: str = "runtime-test-"):
        self._temporary = tempfile.TemporaryDirectory(prefix=prefix)
        self._drive: str | None = None
        self._target: str | None = None
        self._atexit_registered = False
        self.name = self._temporary.name
        self.physical_path = Path(self.name).resolve()
        try:
            # A normal CI TEMP outside protected paths needs no mapping at all.
            protected = any(part.casefold() in {"_workspace", "_archive"}
                            for part in self.physical_path.parts)
            if os.name != "nt" or not protected:
                return
            for letter in reversed(string.ascii_uppercase[9:]):
                drive = letter + ":"
                if _mapping(drive) is not None:
                    continue
                result = subprocess.run(["subst.exe", drive, str(self.physical_path)],
                                        capture_output=True, timeout=15, check=False)
                if result.returncode:
                    continue  # another process may have acquired this letter
                target = _mapping(drive)
                expected = "\\??\\" + str(self.physical_path)
                if target is None or target.casefold() != expected.casefold():
                    raise RuntimeError("TEST_RUNTIME_MAPPING_NOT_OWNED")
                self._drive, self._target = drive, target
                # Own the mapping across abnormal Python exits as well as
                # context-manager exits. Do not remove any unowned drive.
                atexit.register(self._atexit_cleanup)
                self._atexit_registered = True
                self.name = drive + "\\"
                if not os.path.samefile(self.name, self.physical_path):
                    raise RuntimeError("TEST_RUNTIME_MAPPING_NOT_OWNED")
                # Native PowerShell 5.1 New-Item does not accept a drive root as
                # a directory creation operand; use a real child as normal TEMP.
                self.name = str(Path(self.name) / "fixture")
                Path(self.name).mkdir()
                self.physical_path = self.physical_path / "fixture"
                return
            raise RuntimeError("TEST_RUNTIME_NO_UNUSED_DRIVE")
        except BaseException:
            self.cleanup()
            raise

    def _atexit_cleanup(self) -> None:
        # A changed owner cannot be safely unmapped, even during interpreter
        # exit. Never log the absolute profile/drive path from this hook.
        try:
            self.cleanup()
        except (OSError, RuntimeError):
            pass

    def cleanup(self) -> None:
        try:
            if self._drive is not None:
                if _mapping(self._drive) != self._target:
                    raise RuntimeError("TEST_RUNTIME_MAPPING_OWNERSHIP_CHANGED")
                result = subprocess.run(["subst.exe", self._drive, "/D"],
                                        capture_output=True, timeout=15, check=False)
                if result.returncode or _mapping(self._drive) is not None:
                    raise RuntimeError("TEST_RUNTIME_MAPPING_RELEASE_FAILED")
                self._drive = None
        finally:
            if self._drive is None:
                if self._atexit_registered:
                    atexit.unregister(self._atexit_cleanup)
                    self._atexit_registered = False
                self._temporary.cleanup()

    def __enter__(self) -> str:
        return self.name

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.cleanup()
