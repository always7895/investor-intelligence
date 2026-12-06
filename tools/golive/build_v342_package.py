#!/usr/bin/env python3
"""Build the B37_V342_WIRED_PACKAGE_V1 package (zip + manifest) deterministically."""
from __future__ import annotations
import argparse, hashlib, json, re, shutil, subprocess, sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
SCHEMA, VERSION_FILE, EXCLUDE_PREFIXES, EXCLUDE_FILES, VENDORED_PREFIXES, VENDORED_FILES, MEMBER_RANGE, TRACKED_MIN, ZIP_DATE = "B37_V342_WIRED_PACKAGE_V1", "config/v342-publication-cadence.json", ("tests/golive/", "cloud/test/golive/", "tools/"), ("RUNBOOK.md", "RUNBOOK-V342.md"), ("cloud/node_modules/",), ("InvestorIntelligence.exe",), (2500, 4200), 100, (2026, 11, 30, 0, 0, 0)
class BuildError(Exception): pass
sha256, is_vendored, is_excluded = (lambda data: hashlib.sha256(data).hexdigest()), (lambda path: path in VENDORED_FILES or path.startswith(VENDORED_PREFIXES)), (lambda path: path in EXCLUDE_FILES or path.startswith(EXCLUDE_PREFIXES))
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""): h.update(block)
    return h.hexdigest()
git = lambda repo, *args: done.stdout if (done := subprocess.run(["git", "-C", str(repo), *args], capture_output=True)).returncode == 0 else (_ for _ in ()).throw(BuildError("GIT_FAILED:" + args[0]))
def tracked_members(repo: Path, rev: str) -> dict[str, bytes]:
    wanted = []
    for entry in filter(None, git(repo, "ls-tree", "-r", "-z", "--full-tree", rev).decode("utf-8").split("\0")):
        meta, path = entry.split("\t", 1); mode, kind, _ = meta.split()
        if is_excluded(path): continue
        if kind != "blob" or mode not in ("100644", "100755"): raise BuildError("NOT_A_REGULAR_BLOB:" + path)
        if is_vendored(path): raise BuildError("VENDORED_PATH_IS_TRACKED:" + path)
        wanted.append(path)
    proc, out = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE), {}
    try:
        for path in wanted: proc.stdin.write((rev + ":" + path + "\n").encode("utf-8")); proc.stdin.flush(); header = proc.stdout.readline().split(); out[path] = blob if len(header) == 3 and header[1] == b"blob" and len(blob := proc.stdout.read(int(header[2]))) == int(header[2]) else (_ for _ in ()).throw(BuildError("BLOB_UNREADABLE:" + path)); proc.stdout.read(1)
    finally: proc.stdin.close(); proc.wait()
    return out if proc.returncode == 0 else (_ for _ in ()).throw(BuildError("GIT_FAILED:cat-file"))  # a short read or a failed exit never packages truncated bytes
def write_zip(dest: Path, ordered: list[dict], members: dict[str, bytes], vendor: ZipFile) -> None:
    with ZipFile(dest, "w", compression=ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for row in ordered:
            path = row["path"]; data = members[path] if path in members else vendor.read(path); info = ZipInfo(path, ZIP_DATE); info.compress_type, info.external_attr, info.create_system = ZIP_DEFLATED, 0o100644 << 16, 3
            if len(data) != row["bytes"] or sha256(data) != row["sha256"]: raise BuildError("MEMBER_DIGEST_MISMATCH:" + path)
            with archive.open(info, "w", force_zip64=False) as stream: stream.write(data)
def build(repo: Path, rev: str, vendor_zip: Path, vendor_sha: str, out: Path, tag: str | None = None) -> dict:
    if sha256_file(vendor_zip) != vendor_sha: raise BuildError("VENDOR_ZIP_SHA_MISMATCH")
    if (prior := json.loads(vendor_zip.with_name(vendor_zip.name[:-4] + ".manifest.json").read_text(encoding="utf-8"))).get("schema") != SCHEMA: raise BuildError("VENDOR_MANIFEST_SCHEMA")
    prev, commit = {x["path"]: x for x in prior["files"]}, git(repo, "rev-parse", "--verify", rev + "^{commit}").decode().strip(); members = tracked_members(repo, commit); version = json.loads(members[VERSION_FILE].decode("utf-8"))["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or (tag is not None and tag != version): raise BuildError("VERSION_INVALID")
    if version == prior.get("product_version"): raise BuildError("VERSION_NOT_BUMPED")
    rows, vendored = {p: {"path": p, "bytes": len(b), "sha256": sha256(b), "mode": "0644"} for p, b in members.items()}, [p for p in prev if is_vendored(p)]
    with ZipFile(vendor_zip) as vz:
        if set(vendored) != {n for n in vz.namelist() if is_vendored(n)}: raise BuildError("VENDOR_FILE_SET_MISMATCH")
        for p in vendored: rows[p] = {"path": p, "bytes": prev[p]["bytes"], "sha256": prev[p]["sha256"], "mode": "0644"}
        ordered = [rows[p] for p in sorted(rows)]
        if not MEMBER_RANGE[0] <= len(ordered) <= MEMBER_RANGE[1]: raise BuildError("MEMBER_COUNT_OUT_OF_RANGE:%d" % len(ordered))
        if len(members) < min(TRACKED_MIN, MEMBER_RANGE[0]): raise BuildError("TRACKED_COUNT_TOO_LOW:%d" % len(members))  # ~2,900 vendored files alone fill MEMBER_RANGE
        mod, add, rem = sorted(p for p in rows if p in prev and rows[p]["sha256"] != prev[p]["sha256"]), sorted(set(rows) - set(prev)), sorted(set(prev) - set(rows)); out.mkdir(parents=True, exist_ok=True)
        if any(out.iterdir()): raise BuildError("OUT_NOT_EMPTY")
        name = "investor-intelligence-" + version; zip_path = out / (name + ".zip"); write_zip(zip_path, ordered, members, vz)
    pv, nv = "V" + prior["product_version"].replace(".", ""), "V" + version.replace(".", ""); man_path = out / (name + ".manifest.json"); man_path.write_text(json.dumps({**prior, "files": ordered, "file_count": len(ordered), "product_version": version, "build_kind": f"REPO_BUILD_{nv}_REVIEW_REQUIRED", f"{nv}_base_{pv}_sha256": vendor_sha, f"{nv}_modified_vs_{pv}": mod, f"{nv}_added_vs_{pv}": add, f"{nv}_removed_vs_{pv}": rem, f"{nv}_source_commit": commit}, sort_keys=True, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "FILE-DIFF.md").write_text("\n".join([f"# FILE-DIFF vs {pv} ({vendor_sha[:8]})", "", f"members {len(prev)} -> {len(ordered)} (modified {len(mod)}, added {len(add)}, removed {len(rem)})", "", "## Modified", *[f"- {p}  {prev[p]['sha256'][:12]} -> {rows[p]['sha256'][:12]}" for p in mod], "", "## Added", *[f"- {p}  {rows[p]['sha256'][:12]}" for p in add], "", "## Removed", *[f"- {p}  {prev[p]['sha256'][:12]}" for p in rem]]) + "\n", encoding="utf-8", newline="\n"); result = {"zip_sha256": sha256_file(zip_path), "members": len(ordered), "modified": len(mod), "added": len(add), "removed": len(rem), "manifest_sha256": sha256_file(man_path)}; (out / "build.json").write_text(json.dumps(result), encoding="utf-8", newline="\n"); (out / "SHA256SUMS").write_text(f"{result['zip_sha256']} *{zip_path.name}\n{result['manifest_sha256']} *{man_path.name}\n", encoding="utf-8", newline="\n"); return {**result, "version": version, "commit": commit, "zip": str(zip_path)}
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--repo", type=Path, required=True); ap.add_argument("--rev", default="HEAD"); ap.add_argument("--vendor-zip", type=Path, required=True); ap.add_argument("--vendor-zip-sha256", required=True); ap.add_argument("--out", type=Path, required=True); ap.add_argument("--expect-version", default=None); ap.add_argument("--twice", action="store_true"); a = ap.parse_args(argv)
    try:
        result = build(a.repo.resolve(), a.rev, a.vendor_zip.resolve(), a.vendor_zip_sha256, a.out.resolve(), a.expect_version)
        if a.twice:
            again = a.out.resolve().with_name(a.out.name + ".twice"); second = build(a.repo.resolve(), a.rev, a.vendor_zip.resolve(), a.vendor_zip_sha256, again, a.expect_version); same = second["zip_sha256"] == result["zip_sha256"] and second["manifest_sha256"] == result["manifest_sha256"]; shutil.rmtree(again)
            if not same: raise BuildError("NOT_DETERMINISTIC")
            result["twice_identical"] = True
    except BuildError as error: print("BUILD_REFUSED " + str(error), file=sys.stderr); return 1
    print(json.dumps(result, sort_keys=True)); return 0
if __name__ == "__main__": sys.exit(main())
