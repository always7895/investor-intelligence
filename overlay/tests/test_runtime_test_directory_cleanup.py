"""No real subst.exe: exercise owned mapping cleanup on every Python exit path."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import os
import tempfile
import unittest

from tests import runtime_test_directory as runtime


class FakeTemp:
    def __init__(self, name: Path):
        self.name = str(name)
        self.cleanups = 0

    def cleanup(self):
        self.cleanups += 1


@unittest.skipUnless(os.name == "nt", "native Windows mapping behavior only")
class RuntimeTemporaryDirectoryCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="mapping-cleanup-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "_workspace" / "test-r5"
        self.root.mkdir(parents=True)
        self.temp_owner = FakeTemp(self.root)
        self.mapping: dict[str, str] = {}
        self.callbacks = []
        self.subst_calls = []
        self.original_mkdir = Path.mkdir

    def _mapping(self, drive):
        return self.mapping.get(drive)

    def _subst(self, argv, **kw):
        self.assertEqual(argv[0], "subst.exe")
        self.assertEqual(argv[1], "Z:")
        self.assertFalse(any("shell" in key for key in kw))
        self.subst_calls.append(tuple(argv))
        if argv[2] == "/D":
            self.mapping.pop("Z:", None)
        else:
            self.mapping["Z:"] = "\\??\\" + argv[2]
        return SimpleNamespace(returncode=0)

    def _mkdir(self, path, *args, **kwargs):
        if str(path).upper().startswith("Z:"):
            return None
        return self.original_mkdir(path, *args, **kwargs)

    def _register(self, callback):
        self.callbacks.append(callback)
        return callback

    def _unregister(self, callback):
        self.callbacks.remove(callback)

    @contextmanager
    def fake_windows_subst(self):
        with mock.patch.object(runtime.tempfile, "TemporaryDirectory", return_value=self.temp_owner), \
             mock.patch.object(runtime, "_mapping", side_effect=self._mapping), \
             mock.patch.object(runtime.subprocess, "run", side_effect=self._subst), \
             mock.patch.object(runtime.os.path, "samefile", return_value=True), \
             mock.patch.object(Path, "mkdir",
                               new=lambda path, *a, **kw: self._mkdir(path, *a, **kw)), \
             mock.patch.object(runtime.atexit, "register", side_effect=self._register), \
             mock.patch.object(runtime.atexit, "unregister", side_effect=self._unregister):
            yield

    def test_context_manager_always_drops_its_owned_mapping(self):
        with self.fake_windows_subst():
            with runtime.RuntimeTemporaryDirectory() as folder:
                self.assertTrue(str(folder).startswith("Z:"))
                self.assertEqual(len(self.callbacks), 1)
                self.assertIn("Z:", self.mapping)
            self.assertEqual(self.mapping, {})
            self.assertEqual(self.callbacks, [])
            self.assertEqual(self.temp_owner.cleanups, 1)
            self.assertEqual(len([call for call in self.subst_calls if call[-1] == "/D"]), 1)

    def test_atexit_hook_unmaps_and_unregisters(self):
        with self.fake_windows_subst():
            owner = runtime.RuntimeTemporaryDirectory()
            self.assertEqual(len(self.callbacks), 1)
            callback = self.callbacks[0]
            callback()
            self.assertIsNone(owner._drive)
            self.assertEqual(self.mapping, {})
            self.assertEqual(self.callbacks, [])
            self.assertEqual(self.temp_owner.cleanups, 1)
            owner.cleanup()
            self.assertEqual(len([call for call in self.subst_calls if call[-1] == "/D"]), 1)

    def test_failed_fixture_setup_removes_just_created_mapping(self):
        with self.fake_windows_subst():
            with mock.patch.object(runtime.os.path, "samefile",
                                   side_effect=OSError("synthetic failed fixture path")):
                with self.assertRaises(OSError):
                    runtime.RuntimeTemporaryDirectory()
            self.assertEqual(self.mapping, {})
            self.assertEqual(self.callbacks, [])
            self.assertEqual(self.temp_owner.cleanups, 1)

    def test_foreign_drive_mapping_is_never_removed(self):
        with self.fake_windows_subst():
            owner = runtime.RuntimeTemporaryDirectory()
            good = self.mapping["Z:"]
            self.mapping["Z:"] = "foreign-mapping-owned-by-another-process"
            with self.assertRaisesRegex(RuntimeError, "OWNERSHIP_CHANGED"):
                owner.cleanup()
            self.assertEqual(len([c for c in self.subst_calls if c[-1] == "/D"]), 0)
            self.assertEqual(len(self.callbacks), 1)
            self.mapping["Z:"] = good
            owner.cleanup()
            self.assertEqual(self.mapping, {})
            self.assertEqual(len([c for c in self.subst_calls if c[-1] == "/D"]), 1)


if __name__ == "__main__":
    unittest.main()
