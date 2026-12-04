"""v3.5.8 M2: tools/golive/build_v342_package.py builds B37_V342_WIRED_PACKAGE_V1 zip deterministically (synthetic repo, offline)."""
from __future__ import annotations
import hashlib, json, subprocess, sys, tempfile, unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "tools/golive"))
import build_v342_package as bp  # noqa: E402
CAD, GIT = "config/v342-publication-cadence.json", ["git", "-c", "user.name=t", "-c", "user.email=none", "-c", "core.autocrlf=false"]
sha = lambda b: hashlib.sha256(b).hexdigest()

class PackageBuilder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); base = Path(self.tmp.name)
        self.repo = base / "repo"; self.repo.mkdir()
        self.files = {CAD: b'{"version": "9.9.2"}\r\n', "scripts/a.py": b"print(1)\r\nprint(2)\r\n", "README.md": b"hello\n", "RUNBOOK-V342.md": b"operator only\n",
                      "tools/golive/x.py": b"x\n", "tests/golive/t.py": b"t\n", "cloud/test/golive/t.ts": b"t\n", "tests/test_keep.py": b"keep\n", "cloud/src/z.ts": b"z\n"}
        for name, data in self.files.items(): p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)
        self.git("init", "-q"); self.git("add", "-A"); self.git("commit", "-q", "-m", "x")
        self.vendor_dir = base / "vendor"; self.vendor_dir.mkdir()
        vend = {"cloud/node_modules/m/index.js": b"module.exports=1\n", "cloud/node_modules/.bin/x": b"#!x\n", "InvestorIntelligence.exe": b"MZ\x00\x01", "scripts/a.py": b"print(0)\n", "README.md": b"hello\n", CAD: b'{"version": "9.9.1"}\n'}
        rows = [{"path": p, "bytes": len(b), "sha256": sha(b), "mode": "0644"} for p, b in sorted(vend.items())]
        self.vendor_zip = self.vendor_dir / "investor-intelligence-9.9.1.zip"
        with ZipFile(self.vendor_zip, "w") as z:
            for p, b in sorted(vend.items()): z.writestr(p, b)
        (self.vendor_dir / "investor-intelligence-9.9.1.manifest.json").write_text(json.dumps({"schema": bp.SCHEMA, "product_version": "9.9.1", "files": rows, "file_count": len(rows), "production_deploy_authorized": False}), encoding="utf-8")
        self.vendor_sha, self.old_range = bp.sha256_file(self.vendor_zip), bp.MEMBER_RANGE
        bp.MEMBER_RANGE = (1, 50); self.addCleanup(lambda: setattr(bp, "MEMBER_RANGE", self.old_range))

    def git(self, *args): subprocess.run([*GIT, "-C", str(self.repo), *args], check=True, capture_output=True)
    def build(self, out="out", **kw): return bp.build(self.repo, "HEAD", self.vendor_zip, kw.pop("vendor_sha", self.vendor_sha), Path(self.tmp.name) / out, **kw)

    def test_members_exclusions_vendored_and_exact_blob_bytes(self):
        result, out = self.build(), Path(self.tmp.name) / "out"
        with ZipFile(out / "investor-intelligence-9.9.2.zip") as z:
            names = z.namelist(); self.assertEqual((names, set(names)), (sorted(names), {CAD, "scripts/a.py", "README.md", "tests/test_keep.py", "cloud/src/z.ts", "cloud/node_modules/m/index.js", "cloud/node_modules/.bin/x", "InvestorIntelligence.exe"}))
            self.assertEqual(z.read("scripts/a.py"), self.files["scripts/a.py"])
            self.assertTrue(all(i.date_time == bp.ZIP_DATE and i.external_attr >> 16 == 0o100644 and i.create_system == 3 for i in z.infolist()))
            m = json.loads((out / "investor-intelligence-9.9.2.manifest.json").read_text(encoding="utf-8"))
            self.assertEqual([r["path"] for r in m["files"]], names)
            self.assertTrue(all(sha(z.read(r["path"])) == r["sha256"] and len(z.read(r["path"])) == r["bytes"] and r["mode"] == "0644" for r in m["files"]))
        self.assertEqual((m["schema"], m["product_version"], m["file_count"], m["production_deploy_authorized"], m["V992_modified_vs_V991"], m["V992_added_vs_V991"], m["V992_removed_vs_V991"]),
                         (bp.SCHEMA, "9.9.2", 8, False, sorted([CAD, "scripts/a.py"]), ["cloud/src/z.ts", "tests/test_keep.py"], []))
        self.assertEqual((result["zip_sha256"], (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines()[0].split()[0]), (bp.sha256_file(out / "investor-intelligence-9.9.2.zip"), result["zip_sha256"]))

    def test_two_builds_are_byte_identical_and_refusals(self):
        a, b = self.build("one"), self.build("two")
        self.assertEqual((a["zip_sha256"], a["manifest_sha256"], (Path(self.tmp.name) / "one" / "FILE-DIFF.md").read_bytes()), (b["zip_sha256"], b["manifest_sha256"], (Path(self.tmp.name) / "two" / "FILE-DIFF.md").read_bytes()))
        self.build("full")
        for pat, fn in (("VENDOR_ZIP_SHA_MISMATCH", lambda: self.build(vendor_sha="0" * 64)), ("OUT_NOT_EMPTY", lambda: self.build("full")), ("VERSION_INVALID", lambda: self.build("t", tag="1.2.3"))):
            with self.assertRaisesRegex(bp.BuildError, pat): fn()
        (self.repo / CAD).write_bytes(b'{"version": "9.9.1"}\n'); self.git("commit", "-q", "-am", "same version")
        with self.assertRaisesRegex(bp.BuildError, "VERSION_NOT_BUMPED"): self.build("same")
        bp.MEMBER_RANGE = (3450, 3850); (self.repo / CAD).write_bytes(b'{"version": "9.9.3"}\n'); self.git("commit", "-q", "-am", "bump")
        with self.assertRaisesRegex(bp.BuildError, "MEMBER_COUNT_OUT_OF_RANGE"): self.build("range")

    def test_vendor_zip_tampering_and_tracked_path_and_installer_versions(self):
        with ZipFile(self.vendor_zip, "a") as z: z.writestr("cloud/node_modules/extra/index.js", b"x")
        with self.assertRaisesRegex(bp.BuildError, "VENDOR_FILE_SET_MISMATCH"): self.build("t0", vendor_sha=bp.sha256_file(self.vendor_zip))
        tampered = self.vendor_dir / "investor-intelligence-9.9.1.zip"
        with ZipFile(tampered, "w") as z:
            for p in ("cloud/node_modules/m/index.js", "cloud/node_modules/.bin/x", "InvestorIntelligence.exe", "scripts/a.py", "README.md", CAD): z.writestr(p, b"tampered" if p.startswith("cloud/node_modules/m") else b"")
        with self.assertRaisesRegex(bp.BuildError, "MEMBER_DIGEST_MISMATCH"): self.build("t1", vendor_sha=bp.sha256_file(tampered))
        (self.repo / "InvestorIntelligence.exe").write_bytes(b"MZ"); self.git("add", "-A"); self.git("commit", "-q", "-m", "tracked exe")
        with self.assertRaisesRegex(bp.BuildError, "VENDORED_PATH_IS_TRACKED"): self.build("t2", vendor_sha=bp.sha256_file(tampered))
        inst, golive = (ROOT / "install-v342-runtime.ps1").read_text(encoding="utf-8"), (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")
        for text in (inst, golive): self.assertNotRegex(text, r"investor-intelligence-\d+\.\d+\.\d+")
        self.assertNotRegex(inst, r"product_version -cne '\d"); self.assertIn("$ProductVersion", inst)

if __name__ == "__main__": unittest.main()
