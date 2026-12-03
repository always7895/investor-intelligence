#!/usr/bin/env python3
"""Build the B37_V342_WIRED_PACKAGE_V1 package (zip + manifest) that install-v342-runtime.ps1 and tools/golive/v342.ps1 expect, from this repository.

  python tools/golive/build_v342_package.py --repo <git repo> --rev HEAD --vendor-zip <previous package zip> --vendor-zip-sha256 <hex> --out <new empty dir> [--twice]

Members = every git-tracked file of --rev (blob bytes, no checkout and no line-ending conversion) except the go-live tooling and its tests
(EXCLUDE_*), plus the VENDORED members that git does not track (cloud/node_modules/** and InvestorIntelligence.exe), copied from the previous
accepted package after its sha256 is verified; each vendored member is checked against that package's manifest while it is copied.
Deterministic: members sorted by path, fixed ZIP timestamp and attributes, nothing read from the clock or the host; --twice builds again and
requires a byte-identical zip. Output (the names the installer derives from the version in config/v342-publication-cadence.json):
  investor-intelligence-<version>.zip, .manifest.json, build.json, SHA256SUMS, FILE-DIFF.md (against the previous package).
Reads --repo and the vendor zip; writes only --out (must not exist or be empty). No network, no KV, no deploy. Prints no secret (none is read).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

SCHEMA = "B37_V342_WIRED_PACKAGE_V1"
EXCLUDE_PREFIXES = ("tests/golive/", "cloud/test/golive/", "tools/")   # operator go-live tooling and its harness are not part of the runtime package
EXCLUDE_FILES = ("RUNBOOK.md", "RUNBOOK-V342.md")
VENDORED_PREFIXES = ("cloud/node_modules/",)
VENDORED_FILES = ("InvestorIntelligence.exe",)
MEMBER_RANGE = (3450, 3850)             # install-v342-runtime.ps1 and v342.ps1 accept this many members
ZIP_DATE = (2026, 11, 30, 0, 0, 0)      # the fixed timestamp of the 3.5.2 .. 3.5.7 packages
VERSION_FILE = "config/v342-publication-cadence.json"


class BuildError(Exception):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def git(repo: Path, *args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if done.returncode != 0:
        raise BuildError("GIT_FAILED:" + args[0])
    return done.stdout


def is_vendored(path: str) -> bool:
    return path in VENDORED_FILES or path.startswith(VENDORED_PREFIXES)


def is_excluded(path: str) -> bool:
    return path in EXCLUDE_FILES or path.startswith(EXCLUDE_PREFIXES)


def tracked_members(repo: Path, rev: str) -> dict[str, bytes]:
    """{path: blob bytes} of the git members of the package at `rev`."""
    listing = git(repo, "ls-tree", "-r", "-z", "--full-tree", rev).decode("utf-8")
    wanted: list[str] = []
    for entry in filter(None, listing.split("\0")):
        meta, path = entry.split("\t", 1)
        mode, kind, _blob = meta.split()
        if is_excluded(path):
            continue
        if kind != "blob" or mode not in ("100644", "100755"):
            raise BuildError("NOT_A_REGULAR_BLOB:" + path)      # symlinks and submodules never ship
        if is_vendored(path):
            raise BuildError("VENDORED_PATH_IS_TRACKED:" + path)
        wanted.append(path)
    proc = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    out: dict[str, bytes] = {}
    try:
        for path in wanted:
            proc.stdin.write((rev + ":" + path + "\n").encode("utf-8"))
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                raise BuildError("BLOB_UNREADABLE:" + path)
            data = proc.stdout.read(int(header[2]))
            proc.stdout.read(1)
            out[path] = data
    finally:
        proc.stdin.close()
        proc.wait()
    return out


def build(repo: Path, rev: str, vendor_zip: Path, vendor_sha: str, out: Path, tag: str | None = None) -> dict:
    if sha256_file(vendor_zip) != vendor_sha:
        raise BuildError("VENDOR_ZIP_SHA_MISMATCH")
    vendor_manifest_path = vendor_zip.with_name(vendor_zip.name[:-len(".zip")] + ".manifest.json")
    prior = json.loads(vendor_manifest_path.read_text(encoding="utf-8"))
    if prior.get("schema") != SCHEMA:
        raise BuildError("VENDOR_MANIFEST_SCHEMA")
    prev = {x["path"]: x for x in prior["files"]}
    commit = git(repo, "rev-parse", "--verify", rev + "^{commit}").decode().strip()
    members = tracked_members(repo, commit)
    version = json.loads(members[VERSION_FILE].decode("utf-8"))["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or (tag is not None and tag != version):
        raise BuildError("VERSION_INVALID")
    name = "investor-intelligence-" + version
    if version == prior.get("product_version"):
        raise BuildError("VERSION_NOT_BUMPED")
    rows: dict[str, dict] = {p: {"path": p, "bytes": len(b), "sha256": sha256(b), "mode": "0644"} for p, b in members.items()}
    vendored = [p for p in prev if is_vendored(p)]
    with ZipFile(vendor_zip) as vz:   # the manifest's vendored rows must be exactly the vendored members of the zip (a row missing from the manifest would pass the count check unnoticed)
        if set(vendored) != {n for n in vz.namelist() if is_vendored(n)}:
            raise BuildError("VENDOR_FILE_SET_MISMATCH")
    for p in vendored:
        rows[p] = {"path": p, "bytes": prev[p]["bytes"], "sha256": prev[p]["sha256"], "mode": "0644"}
    ordered = [rows[p] for p in sorted(rows)]
    if not MEMBER_RANGE[0] <= len(ordered) <= MEMBER_RANGE[1]:
        raise BuildError("MEMBER_COUNT_OUT_OF_RANGE:%d" % len(ordered))
    mod = sorted(p for p in rows if p in prev and rows[p]["sha256"] != prev[p]["sha256"])
    add = sorted(set(rows) - set(prev))
    rem = sorted(set(prev) - set(rows))

    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise BuildError("OUT_NOT_EMPTY")
    zip_path = out / (name + ".zip")
    with ZipFile(vendor_zip) as vz:
        write_zip(zip_path, ordered, members, vz)

    pv, nv = "V" + prior["product_version"].replace(".", ""), "V" + version.replace(".", "")
    manifest = dict(prior)
    manifest.update({
        "files": ordered, "file_count": len(ordered), "product_version": version,
        "build_kind": "REPO_BUILD_%s_REVIEW_REQUIRED" % nv,
        "%s_base_%s_sha256" % (nv, pv): vendor_sha,
        "%s_modified_vs_%s" % (nv, pv): mod, "%s_added_vs_%s" % (nv, pv): add, "%s_removed_vs_%s" % (nv, pv): rem,
        "%s_source_commit" % nv: commit,
    })
    man_path = out / (name + ".manifest.json")
    man_path.write_text(json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    lines = ["# FILE-DIFF vs %s (%s)" % (pv, vendor_sha[:8]), "",
             "members %d -> %d (modified %d, added %d, removed %d)" % (len(prev), len(ordered), len(mod), len(add), len(rem)), "", "## Modified"]
    lines += ["- %s  %s -> %s" % (p, prev[p]["sha256"][:12], rows[p]["sha256"][:12]) for p in mod]
    lines += ["", "## Added"] + ["- %s  %s" % (p, rows[p]["sha256"][:12]) for p in add]
    lines += ["", "## Removed"] + ["- %s  %s" % (p, prev[p]["sha256"][:12]) for p in rem]
    (out / "FILE-DIFF.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    result = {"zip_sha256": sha256_file(zip_path), "members": len(ordered), "modified": len(mod), "added": len(add), "removed": len(rem),
              "manifest_sha256": sha256_file(man_path)}
    (out / "build.json").write_text(json.dumps(result), encoding="utf-8", newline="\n")
    (out / "SHA256SUMS").write_text("%s *%s\n%s *%s\n" % (result["zip_sha256"], zip_path.name, result["manifest_sha256"], man_path.name),
                                    encoding="utf-8", newline="\n")
    return {**result, "version": version, "commit": commit, "zip": str(zip_path)}


def write_zip(dest: Path, ordered: list[dict], members: dict[str, bytes], vendor: ZipFile) -> None:
    with ZipFile(dest, "w", compression=ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for row in ordered:
            path = row["path"]
            data = members[path] if path in members else vendor.read(path)
            if len(data) != row["bytes"] or sha256(data) != row["sha256"]:
                raise BuildError("MEMBER_DIGEST_MISMATCH:" + path)     # a vendored member that differs from its manifest row never ships
            info = ZipInfo(path, ZIP_DATE)
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            with archive.open(info, "w", force_zip64=False) as stream:
                stream.write(data)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--vendor-zip", type=Path, required=True)
    ap.add_argument("--vendor-zip-sha256", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--expect-version", default=None)
    ap.add_argument("--twice", action="store_true", help="build a second time into <out>.twice and require a byte-identical zip and manifest")
    a = ap.parse_args(argv)
    try:
        result = build(a.repo.resolve(), a.rev, a.vendor_zip.resolve(), a.vendor_zip_sha256, a.out.resolve(), a.expect_version)
        if a.twice:
            import shutil
            again = a.out.resolve().with_name(a.out.name + ".twice")
            second = build(a.repo.resolve(), a.rev, a.vendor_zip.resolve(), a.vendor_zip_sha256, again, a.expect_version)
            same = second["zip_sha256"] == result["zip_sha256"] and second["manifest_sha256"] == result["manifest_sha256"]
            shutil.rmtree(again)
            if not same:
                raise BuildError("NOT_DETERMINISTIC")
            result["twice_identical"] = True
    except BuildError as error:
        print("BUILD_REFUSED " + str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
