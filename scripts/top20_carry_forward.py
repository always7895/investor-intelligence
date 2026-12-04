#!/usr/bin/env python3
"""Top20 last-known-good (LKG) bundle for the hourly sealed publisher (single-writer design, T5)."""
from __future__ import annotations

import argparse, hashlib, json, os, re, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ranking_write_policy as write_policy, v213_evidence_policy as policy  # noqa: E402
from core_primitives import assert_no_reparse, atomic_write_bytes, parse_utc_iso, sha256_hex  # noqa: E402

CONFIRMED_NAME, AMBIGUOUS_NAME = ".ranking-last-good.json", ".ranking-pointer-pending.json"
SEALED_RANKING_KEY, SEALED_MANIFEST_KEY = "v213:bottleneck-top20:v3", "v213:snapshot-seal:v1"
LKG_DIR, PUBLICATION_MODE_PATH, STATE_NAME = ROOT / "data" / "cache" / "top20-lkg", ROOT / "config" / "v213-r75-publication-mode-v2.json", "refresh-state.json"
RUN_ID, SHARED_FIELDS = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$"), ("long_term_return_pct", "short_term_return_pct", "industry", "profit_summary")
CARRIED_OBJECTS = {"top20_json": "v21:top20:latest", "v212_top20_report_json": "v212:top20-report:latest", "v213_top20_report_json": "v213:top20-report:latest"}
SEAL_INTERVAL_SECONDS, BACKOFF_SECONDS, KEEP_LKG = 3600, 2 * 3600, 5
class BundleRejected(ValueError): pass

def plain_path(path: Path) -> Path:
    p = Path(os.path.abspath(path)); assert_no_reparse(p, check_file=False, err="UNSAFE_RANKING_PATH"); return p

def ranking_from_objects(objects: dict, pointer: dict) -> dict | None:
    if not isinstance(run := pointer.get("run_id"), str) or not RUN_ID.fullmatch(run): raise ValueError("SEALED_RANKING_RUN")
    if (seal_text := objects.get(f"snapshot:{run}:{SEALED_MANIFEST_KEY}")) is None: return None
    if sha256_hex(seal_text) != pointer.get("seal_sha256"): raise ValueError("SEALED_RANKING_DIGEST")
    seal = json.loads(seal_text)
    if seal.get("run_id") != run or not isinstance(seal.get("objects"), dict) or ("core_run_id" in seal) != ("ranking_persisted_at" in seal): raise ValueError("SEALED_RANKING_MANIFEST")
    if "core_run_id" in seal:
        if not isinstance(seal["core_run_id"], str) or not RUN_ID.fullmatch(seal["core_run_id"]): raise ValueError("SEALED_RANKING_MANIFEST")
        p_dt, a_dt = parse_utc_iso(seal["ranking_persisted_at"]), parse_utc_iso(seal["generated_at"])
        if p_dt.tzinfo is None or a_dt.tzinfo is None or p_dt > a_dt: raise ValueError("SEALED_RANKING_MANIFEST")
    name = SEALED_RANKING_KEY if SEALED_RANKING_KEY in seal["objects"] else "v213:top20-report:latest"
    if not isinstance(entry := seal["objects"].get(name), dict): return None
    key = "blob:v1:" + str(entry.get("sha256")) if name == SEALED_RANKING_KEY else f"snapshot:{seal.get('core_run_id', run)}:{name}"
    body = objects.get(key)
    if not isinstance(body, str) or sha256_hex(body) != entry.get("sha256") or len(body.encode("utf-8")) != entry.get("utf8_bytes"): raise ValueError("SEALED_RANKING_BODY")
    if not isinstance(doc := json.loads(body), dict): raise ValueError("SEALED_RANKING_DOCUMENT")
    rows = doc.get("top", doc.get("records"))
    if doc.get("schema") != "v213-bottleneck-top20-v3-sealed" and (not isinstance(rows, list) or not 10 <= len(rows) <= 20): return None
    r_clk = seal.get("ranking_persisted_at", seal["generated_at"]); write_policy.publication_due(None, doc, parse_utc_iso(r_clk))
    return {**doc, "generated_at": r_clk}

pointer_ambiguous = lambda snapshot_root: plain_path(plain_path(snapshot_root) / AMBIGUOUS_NAME).exists()

def mark_pointer_pending(run_dir: Path) -> None:
    run_dir = plain_path(run_dir); ptr = plain_path(run_dir / "pointer.raw.json").read_bytes(); parsed = json.loads(ptr)
    if not isinstance(parsed, dict) or not RUN_ID.fullmatch(str(parsed.get("run_id", ""))): raise ValueError("LAST_GOOD_POINTER")
    _write_atomic(run_dir.parent / AMBIGUOUS_NAME, json.dumps({"schema_version": 1, "run_id": parsed["run_id"], "pointer_sha256": sha256_hex(ptr)}, separators=(",", ":")).encode("utf-8"))

def confirmed_snapshot(snapshot_root: Path) -> dict | None:
    root = plain_path(snapshot_root)
    if pointer_ambiguous(root) or not (rp := plain_path(root / CONFIRMED_NAME)).exists(): return None
    rcpt = json.loads(rp.read_text(encoding="utf-8")); run = rcpt.get("run_id")
    if rcpt.get("schema_version") != 1 or not isinstance(run, str) or not RUN_ID.fullmatch(run): raise ValueError("LAST_GOOD_RECEIPT")
    run_dir = plain_path(root / run); obj_raw, ptr_raw = plain_path(run_dir / "objects.json").read_bytes(), plain_path(run_dir / "pointer.raw.json").read_bytes()
    if sha256_hex(obj_raw) != rcpt.get("objects_sha256") or sha256_hex(ptr_raw) != rcpt.get("pointer_sha256"): raise ValueError("LAST_GOOD_IMMUTABLE_BYTES")
    if (ptr := json.loads(ptr_raw)).get("run_id") != run: raise ValueError("LAST_GOOD_POINTER")
    objs = json.loads(obj_raw); doc = ranking_from_objects(objs, ptr)
    return {"run_id": run, "ranking": doc, "pointer": ptr, "objects": objs, "run_dir": run_dir} if doc is not None else None

def confirm_snapshot(run_dir: Path) -> None:
    run_dir = plain_path(run_dir); objs, ptr = plain_path(run_dir / "objects.json").read_bytes(), plain_path(run_dir / "pointer.raw.json").read_bytes(); parsed = json.loads(ptr)
    if ranking_from_objects(json.loads(objs), parsed) is None: return
    _write_atomic(plain_path(run_dir.parent / CONFIRMED_NAME), json.dumps({"schema_version": 1, "run_id": parsed["run_id"], "objects_sha256": sha256_hex(objs), "pointer_sha256": sha256_hex(ptr)}, separators=(",", ":")).encode("utf-8"))
    if (pending := plain_path(run_dir.parent / AMBIGUOUS_NAME)).exists(): pending.unlink(); _sync_directory(run_dir.parent)

def retained_snapshot(snapshot_root: Path, reason: str = "NO_CHANGE") -> dict:
    if (prev := confirmed_snapshot(snapshot_root)) is None: raise BundleRejected("BOOTSTRAP_REQUIRED")
    p = prev["pointer"]
    return {"status": "RETAINED_LAST_GOOD", "retention_reason": reason, "pointer_state": "NOT_ATTEMPTED", "run_id": prev["run_id"],
            "retained_run_id": prev["run_id"], "public_data_as_of": p.get("public_data_as_of"), "promoted_at": p.get("promoted_at")}

def _age_ok(value: Any, now: datetime, limit_seconds: float) -> bool:
    m = policy.parse_time(value)
    return m is not None and -policy.CLOCK_SKEW_SECONDS <= (now - m).total_seconds() <= limit_seconds

def load_top20_bundle(path: Path, now: datetime) -> dict[str, Any]:
    path = plain_path(path)
    try: raw = path.read_bytes()
    except OSError as e: raise BundleRejected("TOP20_BUNDLE_MISSING") from e
    try: bundle = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e: raise BundleRejected("TOP20_BUNDLE_JSON_INVALID") from e
    mode = json.loads(PUBLICATION_MODE_PATH.read_text(encoding="utf-8"))
    if not isinstance(bundle, dict) or bundle.get("schema_version") != mode["bundle_schema_version"]: raise BundleRejected("TOP20_BUNDLE_SCHEMA")
    if not RUN_ID.fullmatch(str(bundle.get("run_id", ""))): raise BundleRejected("TOP20_BUNDLE_RUN_ID")
    payloads, digests, names = bundle.get("payloads"), bundle.get("sha256"), set(mode["payload_names"])
    if not isinstance(payloads, dict) or not isinstance(digests, dict) or set(payloads) != names or set(digests) != names: raise BundleRejected("TOP20_BUNDLE_PAYLOAD_NAMES")
    for name in sorted(names):
        if not isinstance(payloads[name], str) or sha256_hex(payloads[name]) != digests[name]: raise BundleRejected("TOP20_BUNDLE_DIGEST")
    try: top20, v212, v213 = (json.loads(payloads[k]) for k in ("top20_json", "v212_top20_report_json", "v213_top20_report_json"))
    except ValueError as e: raise BundleRejected("TOP20_PAYLOAD_JSON_INVALID") from e
    for moment in (now, now + timedelta(seconds=SEAL_INTERVAL_SECONDS)):
        if (reasons := policy.validate_seven_field_report(v213, now=moment)): raise BundleRejected("TOP20_REPORT_INVALID:" + reasons[0])
    limit = policy.report_freshness()["report_max_age_hours"] * 3600 - SEAL_INTERVAL_SECONDS
    if not _age_ok(v213.get("generated_at"), now, limit): raise BundleRejected("TOP20_REPORT_TOO_OLD")
    if not isinstance(top20, list) or len(top20) != 20 or not isinstance(v212, dict) or not isinstance(v212.get("records"), list) or len(v212["records"]) != 20:
        raise BundleRejected("TOP20_RECORD_COUNT")
    order = [str(r.get("ticker")) for r in v213["records"]]
    if any([str(r.get("ticker")) if isinstance(r, dict) else None for r in src] != order for src in (top20, v212["records"])):
        raise BundleRejected("TOP20_ORDER_MISMATCH")
    if any(r.get(k) != f.get(k) for r, f in zip(v213["records"], v212["records"]) for k in SHARED_FIELDS): raise BundleRejected("TOP20_ACQUISITION_MISMATCH")
    times = [v212.get("generated_at"), *(r.get("generated_at") for r in top20), *(r.get("retrieved_at") for r in v212["records"])]
    if not all(_age_ok(v, now, limit) for v in times): raise BundleRejected("TOP20_ROW_TOO_OLD")
    return {"payloads": {n: payloads[n] for n in CARRIED_OBJECTS}, "run_id": bundle["run_id"], "bundle_sha256": sha256_hex(raw),
            "report_generated_at": v213["generated_at"], "tickers": order, "test_only_admission": v213["records"][0]["test_only_admission"]}

def newest_lkg(lkg_dir: Path = LKG_DIR) -> Path | None:
    files = sorted(plain_path(p) for p in plain_path(lkg_dir).glob("*.json") if RUN_ID.fullmatch(p.stem))
    return files[-1] if files else None

def _read_state(lkg_dir: Path) -> dict[str, Any]:
    try: st = json.loads(plain_path(lkg_dir / STATE_NAME).read_text(encoding="utf-8")); return st if isinstance(st, dict) else {}
    except (OSError, ValueError): return {}

def _sync_directory(path: Path) -> None:
    if os.name != "nt":
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try: os.fsync(fd)
        finally: os.close(fd)

def _write_atomic(path: Path, data: bytes) -> None:
    path = plain_path(path); plain_path(path.with_name(path.name + ".tmp"))
    atomic_write_bytes(path, data, fsync_dir=True)

def refresh_due(now: datetime, lkg_dir: Path = LKG_DIR) -> dict[str, Any]:
    st = _read_state(lkg_dir); failed_at = policy.parse_time(st.get("last_failure_at"))
    if st.get("last_result") == "fail" and failed_at and (now - failed_at).total_seconds() < BACKOFF_SECONDS:
        return {"due": False, "reason": "BACKOFF_ACTIVE", "retry_after": policy.iso_z(failed_at + timedelta(seconds=BACKOFF_SECONDS))}
    newest = newest_lkg(lkg_dir)
    if newest is None: return {"due": True, "reason": "LKG_MISSING"}
    try: carried = load_top20_bundle(newest, now)
    except BundleRejected as e: return {"due": True, "reason": "LKG_REJECTED", "detail": str(e)}
    age_h = (now - policy.parse_time(carried["report_generated_at"])).total_seconds() / 3600
    if age_h >= policy.report_freshness()["refresh_after_hours"]: return {"due": True, "reason": "LKG_AGED", "age_hours": round(age_h, 2)}
    return {"due": False, "reason": "LKG_FRESH", "age_hours": round(age_h, 2)}

def promote(candidate: Path, now: datetime, lkg_dir: Path = LKG_DIR) -> dict[str, Any]:
    carried = load_top20_bundle(candidate, now); cur_rep = json.loads(carried["payloads"]["v213_top20_report_json"])
    write_policy.publication_due(None, cur_rep, now); newest = newest_lkg(lkg_dir)
    if newest is not None and newest.stem >= carried["run_id"]: raise BundleRejected("TOP20_CANDIDATE_NOT_NEWER")
    if newest is not None:
        try: prev = load_top20_bundle(newest, now)
        except BundleRejected: prev = None
        if prev is not None and write_policy.publication_due(json.loads(prev["payloads"]["v213_top20_report_json"]), cur_rep, now) == "NO_CHANGE":
            return {"retained": prev["run_id"], "reason": "NO_CHANGE", "report_generated_at": prev["report_generated_at"]}
    _write_atomic(lkg_dir / f"{carried['run_id']}.json", candidate.read_bytes())
    for old in sorted(p for p in lkg_dir.glob("*.json") if RUN_ID.fullmatch(p.stem))[:-KEEP_LKG]: old.unlink()
    return {"promoted": carried["run_id"], "bundle_sha256": carried["bundle_sha256"], "report_generated_at": carried["report_generated_at"]}

def record(result: str, now: datetime, note: str = "", lkg_dir: Path = LKG_DIR) -> dict[str, Any]:
    st = _read_state(lkg_dir); st.update({"schema_version": 1, "last_result": result, "last_attempt_at": policy.iso_z(now), "note": note[:200]})
    st["consecutive_failures"] = (int(st.get("consecutive_failures", 0)) + 1) if result == "fail" else 0
    if result == "fail": st["last_failure_at"] = policy.iso_z(now)
    _write_atomic(lkg_dir / STATE_NAME, json.dumps(st, indent=1).encode("utf-8")); return st

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["check", "due", "promote", "record", "retained"])
    p.add_argument("--bundle", type=Path); p.add_argument("--candidate", type=Path); p.add_argument("--lkg-dir", type=Path, default=LKG_DIR)
    p.add_argument("--snapshot-root", type=Path, default=ROOT / (os.environ.get("II_SNAPSHOT_ROOT", "").strip() or "state/v213-snapshots"))
    p.add_argument("--result", choices=["ok", "fail"]); p.add_argument("--note", default="")
    args = p.parse_args(argv); now = datetime.now(timezone.utc).replace(microsecond=0)
    try:
        if args.command == "check": carried = load_top20_bundle(args.bundle, now); out = {"status": "VALID", **{k: v for k, v in carried.items() if k != "payloads"}}
        elif args.command == "due": out = refresh_due(now, args.lkg_dir)
        elif args.command == "promote": pr = promote(args.candidate, now, args.lkg_dir); out = {"status": "RETAINED_LAST_GOOD" if "retained" in pr else "PROMOTED", **pr}
        elif args.command == "retained": out = retained_snapshot(args.snapshot_root)
        else:
            if not args.result: p.error("record needs --result")
            out = record(args.result, now, args.note, args.lkg_dir)
    except BundleRejected as e: print(json.dumps({"status": "REJECTED", "reason": str(e)})); return 2
    except (OSError, ValueError, TypeError, KeyError): print(json.dumps({"status": "REJECTED", "reason": "TOP20_LOCAL_STATE_UNAVAILABLE"})); return 2
    print(json.dumps(out, ensure_ascii=False)); return 0

if __name__ == "__main__": sys.exit(main())
