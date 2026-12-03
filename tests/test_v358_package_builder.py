"""v3.5.8 M2: tools/golive/build_v342_package.py builds the B37_V342_WIRED_PACKAGE_V1 zip from a git repo, deterministically. Synthetic repo, offline."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/golive"))
import build_v342_package as bp  # noqa: E402

CAD = "config/v342-publication-cadence.json"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=none", "-c", "core.autocrlf=false"]


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class PackageBuilder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        files = {CAD: b'{"version": "9.9.2"}\r\n', "scripts/a.py": b"print(1)\r\nprint(2)\r\n", "README.md": b"hello\n",
                 "RUNBOOK-V342.md": b"operator only\n", "tools/golive/x.py": b"x\n", "tests/golive/t.py": b"t\n",
                 "cloud/test/golive/t.ts": b"t\n", "tests/test_keep.py": b"keep\n", "cloud/src/z.ts": b"z\n"}
        for name, data in files.items():
            p = self.repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        self.files = files
        # the previous package: its manifest and zip, with the vendored (untracked) members
        self.vendor_dir = base / "vendor"
        self.vendor_dir.mkdir()
        vend = {"cloud/node_modules/m/index.js": b"module.exports=1\n", "cloud/node_modules/.bin/x": b"#!x\n", "InvestorIntelligence.exe": b"MZ\x00\x01",
                "scripts/a.py": b"print(0)\n", "README.md": b"hello\n", CAD: b'{"version": "9.9.1"}\n'}
        rows = [{"path": p, "bytes": len(b), "sha256": sha(b), "mode": "0644"} for p, b in sorted(vend.items())]
        self.vendor_zip = self.vendor_dir / "investor-intelligence-9.9.1.zip"
        with ZipFile(self.vendor_zip, "w") as z:
            for p, b in sorted(vend.items()):
                z.writestr(p, b)
        (self.vendor_dir / "investor-intelligence-9.9.1.manifest.json").write_text(
            json.dumps({"schema": bp.SCHEMA, "product_version": "9.9.1", "files": rows, "file_count": len(rows), "production_deploy_authorized": False}), encoding="utf-8")
        self.vendor_sha = bp.sha256_file(self.vendor_zip)
        self.old_range = bp.MEMBER_RANGE
        bp.MEMBER_RANGE = (1, 50)
        self.addCleanup(lambda: setattr(bp, "MEMBER_RANGE", self.old_range))

    def git(self, *args):
        subprocess.run([*GIT, "-C", str(self.repo), *args], check=True, capture_output=True)

    def build(self, out="out", **kw):
        return bp.build(self.repo, "HEAD", self.vendor_zip, kw.pop("vendor_sha", self.vendor_sha), Path(self.tmp.name) / out, **kw)

    def test_members_exclusions_vendored_and_exact_blob_bytes(self):
        result = self.build()
        out = Path(self.tmp.name) / "out"
        with ZipFile(out / "investor-intelligence-9.9.2.zip") as z:
            names = z.namelist()
            self.assertEqual(names, sorted(names))
            self.assertEqual(set(names), {CAD, "scripts/a.py", "README.md", "tests/test_keep.py", "cloud/src/z.ts",
                                           "cloud/node_modules/m/index.js", "cloud/node_modules/.bin/x", "InvestorIntelligence.exe"})
            self.assertEqual(z.read("scripts/a.py"), self.files["scripts/a.py"])      # CRLF blob kept: no checkout, no conversion
            self.assertTrue(all(i.date_time == bp.ZIP_DATE and i.external_attr >> 16 == 0o100644 and i.create_system == 3 for i in z.infolist()))
            manifest = json.loads((out / "investor-intelligence-9.9.2.manifest.json").read_text(encoding="utf-8"))
            self.assertEqual([r["path"] for r in manifest["files"]], names)
            self.assertTrue(all(sha(z.read(r["path"])) == r["sha256"] and len(z.read(r["path"])) == r["bytes"] and r["mode"] == "0644" for r in manifest["files"]))
        self.assertEqual((manifest["schema"], manifest["product_version"], manifest["file_count"], manifest["production_deploy_authorized"]), (bp.SCHEMA, "9.9.2", 8, False))
        self.assertEqual(manifest["V992_modified_vs_V991"], sorted([CAD, "scripts/a.py"]))
        self.assertEqual(manifest["V992_added_vs_V991"], ["cloud/src/z.ts", "tests/test_keep.py"])
        self.assertEqual(manifest["V992_removed_vs_V991"], [])
        self.assertEqual(result["zip_sha256"], bp.sha256_file(out / "investor-intelligence-9.9.2.zip"))
        self.assertEqual((out / "SHA256SUMS").read_text(encoding="utf-8").splitlines()[0].split()[0], result["zip_sha256"])

    def test_two_builds_are_byte_identical(self):
        a, b = self.build("one"), self.build("two")
        self.assertEqual((a["zip_sha256"], a["manifest_sha256"]), (b["zip_sha256"], b["manifest_sha256"]))
        self.assertEqual((Path(self.tmp.name) / "one" / "FILE-DIFF.md").read_bytes(), (Path(self.tmp.name) / "two" / "FILE-DIFF.md").read_bytes())

    def test_refusals(self):
        with self.assertRaisesRegex(bp.BuildError, "VENDOR_ZIP_SHA_MISMATCH"):
            self.build(vendor_sha="0" * 64)
        self.build("full")
        with self.assertRaisesRegex(bp.BuildError, "OUT_NOT_EMPTY"):
            self.build("full")
        with self.assertRaisesRegex(bp.BuildError, "VERSION_INVALID"):
            self.build("t", tag="1.2.3")                        # --expect-version must equal the version inside the repo
        (self.repo / CAD).write_bytes(b'{"version": "9.9.1"}\n')
        self.git("commit", "-q", "-am", "same version")
        with self.assertRaisesRegex(bp.BuildError, "VERSION_NOT_BUMPED"):
            self.build("same")
        bp.MEMBER_RANGE = (3450, 3850)
        (self.repo / CAD).write_bytes(b'{"version": "9.9.3"}\n')
        self.git("commit", "-q", "-am", "bump")
        with self.assertRaisesRegex(bp.BuildError, "MEMBER_COUNT_OUT_OF_RANGE"):
            self.build("range")

    def test_a_vendor_zip_member_the_manifest_does_not_list_is_refused(self):
        with ZipFile(self.vendor_zip, "a") as z:   # same manifest, one more vendored file in the zip: its own sha is given, the per-member check cannot see it
            z.writestr("cloud/node_modules/extra/index.js", b"x")
        with self.assertRaisesRegex(bp.BuildError, "VENDOR_FILE_SET_MISMATCH"):
            self.build("t0", vendor_sha=bp.sha256_file(self.vendor_zip))

    def test_a_tracked_vendored_path_and_a_tampered_vendored_member_never_ship(self):
        # a vendor zip whose members no longer match its manifest rows (its own sha is given, so only the per-member check can catch it)
        tampered = self.vendor_dir / "investor-intelligence-9.9.1.zip"
        with ZipFile(tampered, "w") as z:
            for p in ("cloud/node_modules/m/index.js", "cloud/node_modules/.bin/x", "InvestorIntelligence.exe", "scripts/a.py", "README.md", CAD):
                z.writestr(p, b"tampered" if p.startswith("cloud/node_modules/m") else b"")
        with self.assertRaisesRegex(bp.BuildError, "MEMBER_DIGEST_MISMATCH"):
            self.build("t1", vendor_sha=bp.sha256_file(tampered))
        (self.repo / "InvestorIntelligence.exe").write_bytes(b"MZ")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "tracked exe")
        with self.assertRaisesRegex(bp.BuildError, "VENDORED_PATH_IS_TRACKED"):
            self.build("t2", vendor_sha=bp.sha256_file(tampered))

    def test_the_installers_follow_the_version_inside_the_package(self):
        installer = (ROOT / "install-v342-runtime.ps1").read_text(encoding="utf-8")
        golive = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")
        for text in (installer, golive):
            self.assertNotRegex(text, r"investor-intelligence-\d+\.\d+\.\d+")
        self.assertNotRegex(installer, r"product_version -cne '\d")
        self.assertIn("$ProductVersion", installer)


if __name__ == "__main__":
    unittest.main()
