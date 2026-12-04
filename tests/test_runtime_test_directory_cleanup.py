"""No real subst.exe: exercise owned mapping cleanup on every Python exit path."""
from __future__ import annotations
import os, tempfile, unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from tests import runtime_test_directory as runtime

class FakeTemp:
    def __init__(self, name: Path): self.name, self.cleanups = str(name), 0
    def cleanup(self): self.cleanups += 1

@unittest.skipUnless(os.name == "nt", "native Windows mapping behavior only")
class RuntimeTemporaryDirectoryCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="mapping-cleanup-"); self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "_workspace" / "test-r5"; self.root.mkdir(parents=True)
        self.temp_owner, self.mapping, self.callbacks, self.subst_calls, self.original_mkdir = FakeTemp(self.root), {}, [], [], Path.mkdir
    def _subst(self, argv, **kw):
        self.assertEqual((argv[0], argv[1]), ("subst.exe", "Z:")); self.assertFalse(any("shell" in k for k in kw)); self.subst_calls.append(tuple(argv))
        self.mapping.pop("Z:", None) if argv[2] == "/D" else self.mapping.__setitem__("Z:", "\\??\\" + argv[2])
        return SimpleNamespace(returncode=0)
    def _mkdir(self, path, *a, **kw): return None if str(path).upper().startswith("Z:") else self.original_mkdir(path, *a, **kw)
    @contextmanager
    def fake_windows_subst(self):
        with (mock.patch.object(runtime.tempfile, "TemporaryDirectory", return_value=self.temp_owner), mock.patch.object(runtime, "_mapping", side_effect=lambda d: self.mapping.get(d)),
              mock.patch.object(runtime.subprocess, "run", side_effect=self._subst), mock.patch.object(runtime.os.path, "samefile", return_value=True),
              mock.patch.object(Path, "mkdir", new=lambda p, *a, **kw: self._mkdir(p, *a, **kw)),
              mock.patch.object(runtime.atexit, "register", side_effect=lambda cb: (self.callbacks.append(cb), cb)[1]), mock.patch.object(runtime.atexit, "unregister", side_effect=self.callbacks.remove)):
            yield
    def _unmap_count(self): return len([c for c in self.subst_calls if c[-1] == "/D"])
    def test_context_manager_always_drops_its_owned_mapping(self):
        with self.fake_windows_subst():
            with runtime.RuntimeTemporaryDirectory() as folder:
                self.assertTrue(str(folder).startswith("Z:")); self.assertEqual(len(self.callbacks), 1); self.assertIn("Z:", self.mapping)
            self.assertEqual((self.mapping, self.callbacks, self.temp_owner.cleanups, self._unmap_count()), ({}, [], 1, 1))
    def test_atexit_hook_unmaps_and_unregisters(self):
        with self.fake_windows_subst():
            owner = runtime.RuntimeTemporaryDirectory(); self.assertEqual(len(self.callbacks), 1); self.callbacks[0]()
            self.assertEqual((owner._drive, self.mapping, self.callbacks, self.temp_owner.cleanups), (None, {}, [], 1))
            owner.cleanup(); self.assertEqual(self._unmap_count(), 1)
    def test_failed_fixture_setup_removes_just_created_mapping(self):
        with self.fake_windows_subst():
            with mock.patch.object(runtime.os.path, "samefile", side_effect=OSError("synthetic failed fixture path")), self.assertRaises(OSError): runtime.RuntimeTemporaryDirectory()
            self.assertEqual((self.mapping, self.callbacks, self.temp_owner.cleanups), ({}, [], 1))
    def test_foreign_drive_mapping_is_never_removed(self):
        with self.fake_windows_subst():
            owner = runtime.RuntimeTemporaryDirectory(); good = self.mapping["Z:"]; self.mapping["Z:"] = "foreign-mapping-owned-by-another-process"
            with self.assertRaisesRegex(RuntimeError, "OWNERSHIP_CHANGED"): owner.cleanup()
            self.assertEqual((self._unmap_count(), len(self.callbacks)), (0, 1))
            self.mapping["Z:"] = good; owner.cleanup(); self.assertEqual((self.mapping, self._unmap_count()), ({}, 1))

if __name__ == "__main__": unittest.main()
