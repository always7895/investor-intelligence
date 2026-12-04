"""Fake KV, fixtures and row harnesses for T13-P1 sealed-snapshot transaction tests (offline)."""
from __future__ import annotations

import contextlib, hashlib, io, json, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent; ROOT = TESTS_DIR.parent
NOWRITE, WRITE_THEN_FAIL, NETWORK, LOCALE_CODEC = "NOWRITE", "WRITE_THEN_FAIL", "NETWORK", "cp950"
RUN, RUN2, POINTER_KEY, OLD_POINTER, BLOB_PREFIX = "20261001T000000Z-0123456789ab", "20261002T000000Z-0123456789cd", "snapshot:current", b'{"run_id":"previous-pointer-placeholder"}', "blob:v1:"
Q_OK = ("SUCCEEDED", "COMPLETE", "NONE", "READBACK_CONFIRMED")
SY_FIELDS = RB_FIELDS = ("exit", "outcome", "ops", "diff", "ledger", "stage")
GUARD_HITS: list = []

class KvGuardError(RuntimeError): pass
def is_kv(argv) -> bool: return isinstance(argv, (list, tuple)) and "kv" in [str(p) for p in argv]
def guard(argv):
    GUARD_HITS.append([str(p) for p in argv] if isinstance(argv, (list, tuple)) else [repr(argv)])
    raise KvGuardError("real subprocess blocked")
def guarded_run(*args, **kwargs): return guard(args[0] if args else kwargs.get("args"))
def guarded_popen(*args, **kwargs): return guard(args[0] if args else kwargs.get("args"))
def sha(raw: str) -> str: return hashlib.sha256(raw.encode("utf-8")).hexdigest()

class Row(tuple):
    def __new__(cls, names, values): self = super().__new__(cls, tuple(values)); self.names = tuple(names); return self

class KvTestCase(unittest.TestCase):
    lenient_put_gate = False
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t13p1-")).resolve(); self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.assertFalse(self.tmp.is_relative_to(ROOT.resolve()), "tmp must be outside the repository"); GUARD_HITS.clear()
        for name, rep in (("run", guarded_run), ("Popen", guarded_popen)):
            p = mock.patch.object(subprocess, name, rep); p.start(); self.addCleanup(p.stop)
        if self.lenient_put_gate:
            import sync_sealed_snapshot_kv as sync
            p = mock.patch.object(sync, "ACTIVE_PUT_GATE", mock.Mock(permit=lambda: True, now=lambda: sync.datetime.now(sync.timezone.utc))); p.start(); self.addCleanup(p.stop)
    def tearDown(self): self.assertEqual(GUARD_HITS, [], "a real subprocess was attempted")
    def assertRow(self, got, want):
        want = tuple(want); diff = [n for n, a, b in zip(got.names, got, want) if a != b] + (["arity"] if len(got) != len(want) else [])
        self.assertEqual(tuple(got), want, "DIFF_FIELDS=" + ",".join(diff))

class FakeKV:
    def __init__(self, store: dict | None = None):
        self.store: dict[str, bytes] = dict(store or {}); self.log: list[tuple[str, str]] = []; self.puts: list[tuple[str, object]] = []
        self.argv_log: list[list[str]] = []; self.tracked: frozenset = frozenset(); self.git_calls: list[tuple] = []
        self.git_kwargs: list[dict] = []; self.kv_kwargs: list[dict] = []; self._count: dict[tuple[str, str], int] = {}
        self._put_hooks: dict[str, dict] = {}; self._get_hooks: dict[str, dict] = {}
    def fail_put(self, key: str, nth: int | None = 1, mode: str = NOWRITE) -> None: self._put_hooks[key] = {"base": self._count.get(("put", key), 0), "nth": nth, "mode": mode}
    def corrupt_get(self, key: str, nth: int | None, data: bytes) -> None: self._get_hooks[key] = {"base": self._count.get(("get", key), 0), "nth": nth, "kind": "corrupt", "data": data}
    def missing_get(self, key: str, nth: int | None) -> None: self._get_hooks[key] = {"base": self._count.get(("get", key), 0), "nth": nth, "kind": "missing", "data": None}
    def clear_hooks(self) -> None: self._put_hooks.clear(); self._get_hooks.clear()
    def mark(self) -> tuple[int, int]: return len(self.log), len(self.puts)
    def _bump(self, op: str, key: str) -> int: self._count[(op, key)] = self._count.get((op, key), 0) + 1; return self._count[(op, key)]
    @staticmethod
    def _hit(hook: dict | None, n: int) -> bool: return bool(hook) and (hook["nth"] is None or n - hook["base"] == hook["nth"])
    def do_put(self, key: str, data: bytes, ttl) -> str:
        n = self._bump("put", key); self.log.append(("put", key)); self.puts.append((key, ttl)); hook = self._put_hooks.get(key)
        if self._hit(hook, n):
            if hook["mode"] == WRITE_THEN_FAIL: self.store[key] = data; return "FAIL"
            return "NETWORK" if hook["mode"] == NETWORK else "FAIL"
        self.store[key] = data; return "OK"
    def do_get(self, key: str) -> bytes | None:
        n = self._bump("get", key); self.log.append(("get", key)); hook = self._get_hooks.get(key)
        return hook["data"] if self._hit(hook, n) else self.store.get(key)
    def sy_put(self, key, local_path, ttl=None) -> bool: return self.do_put(key, Path(local_path).read_bytes(), ttl) == "OK"
    def sy_get(self, key): raw = self.do_get(key); return None if raw is None else raw.decode("utf-8").rstrip("\r\n")
    rb_get = sy_get
    def rb_put(self, key, body) -> bool: return self.do_put(key, body.encode("utf-8"), None) == "OK"
    def git_run(self, *args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if not (isinstance(argv, list) and len(argv) == 3 and argv[0] == "git" and argv[1] == "ls-files"): return guard(argv)
        self.git_calls.append((tuple(argv), kwargs.get("cwd"))); self.git_kwargs.append(dict(kwargs))
        return subprocess.CompletedProcess(argv, 0, argv[2] + "\n" if argv[2] in self.tracked else "", "")
    @staticmethod
    def _stdout(raw: bytes, kwargs: dict) -> str: return raw.decode(kwargs.get("encoding") or LOCALE_CODEC, kwargs.get("errors") or "strict")
    def fake_run(self, *args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if not is_kv(argv): return self.git_run(*args, **kwargs)
        argv = [str(p) for p in argv]; self.argv_log.append(list(argv)); self.kv_kwargs.append(dict(kwargs)); rest = argv[argv.index("kv") + 1:]
        if len(rest) < 3 or rest[0] != "key" or rest[1] not in ("get", "put"): return subprocess.CompletedProcess(argv, 2, "", "unsupported kv argv")
        op, key = rest[1], rest[2]; opts = {rest[i]: rest[i + 1] for i in range(3, len(rest) - 1) if rest[i] in ("--path", "--ttl")}
        if op == "put":
            st = self.do_put(key, Path(opts["--path"]).read_bytes(), opts.get("--ttl"))
            return subprocess.CompletedProcess(argv, 0, "", "") if st == "OK" else subprocess.CompletedProcess(argv, 1, "", "fetch failed" if st == "NETWORK" else "kv put failed")
        raw = self.do_get(key)
        return subprocess.CompletedProcess(argv, 1, "", "key not found") if raw is None else subprocess.CompletedProcess(argv, 0, self._stdout(raw, kwargs), "")

def store_diff(before: dict, after: dict, names: dict) -> tuple:
    return tuple(sorted((names.get(k, k), "NEW" if k not in before else "DEL" if k not in after else "CHG") for k in set(before) | set(after) if k not in before or k not in after or before[k] != after[k]))
def ops_of(kv: FakeKV, mark: int, names: dict) -> tuple: return tuple((op, names.get(k, k)) for op, k in kv.log[mark:])

class Fixture:
    def __init__(self, run: str = RUN, flavor: str = "sy", s1_body: str | None = None):
        self.run, objs, names = run, {}, {}
        if flavor == "sy":
            bodies = [f"blob-body {run} {i}" for i in (1, 2, 3)]
            for sym, k in zip(("B1", "B2", "B3"), sorted(BLOB_PREFIX + sha(b) for b in bodies)):
                objs[k] = next(b for b in bodies if BLOB_PREFIX + sha(b) == k); names[k] = sym
            objs[f"snapshot:{run}:v213:a:latest"], objs[f"snapshot:{run}:v213:b:latest"] = (s1_body if s1_body is not None else '{"slot":"a"}'), '{"slot":"b"}'
            names[f"snapshot:{run}:v213:a:latest"], names[f"snapshot:{run}:v213:b:latest"] = "S1", "S2"
        else:
            for i in (1, 2, 3): k = f"snapshot:{run}:v213:o{i}:latest"; objs[k] = json.dumps({"run": run, "slot": i}, separators=(",", ":")); names[k] = f"O{i}"
        self.objects, self.names = dict(sorted(objs.items())), {**names, POINTER_KEY: "POINTER"}
        self.key = {v: k for k, v in self.names.items()}
        self.pointer = {"schema_version": 2, "run_id": run, "transaction_id": "txn-" + run, "seal_sha256": "seal-" + run,
                        "public_data_as_of": "2026-10-01T00:00:00Z", "promoted_at": "2026-10-01T01:00:00Z", "provider_scope": "public_only", "owner_watchlist_inherited": False}
        self.ptr_raw = json.dumps(self.pointer, separators=(",", ":"))
    def objects_bytes(self) -> bytes: return json.dumps(self.objects, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    def write_to(self, directory: Path) -> Path:
        d = Path(directory); d.mkdir(parents=True, exist_ok=True)
        (d / "objects.json").write_bytes(self.objects_bytes()); (d / "pointer.raw.json").write_bytes(self.ptr_raw.encode("utf-8")); return d
    def store_bytes(self) -> dict: return {k: b.encode("utf-8") for k, b in self.objects.items()}

def rewrite_objects(directory: Path, objects: dict) -> None: (Path(directory) / "objects.json").write_bytes(json.dumps(objects, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
def rewrite_pointer(directory: Path, pointer: dict) -> None: (Path(directory) / "pointer.raw.json").write_bytes(json.dumps(pointer, separators=(",", ":")).encode("utf-8"))

def make_rb_root(base: Path, fixtures) -> tuple[Path, frozenset]:
    root = Path(base) / "rbroot"; root.mkdir(parents=True, exist_ok=True); tracked = set()
    for fx in fixtures: tracked.add((fx.write_to(root / "state/v213-snapshots" / fx.run) / "pointer.raw.json").relative_to(root).as_posix())
    return root, frozenset(tracked)

def make_cloud(base: Path, version: str = "4.0.0", *, declared: str | None = None, locked: str | None = None, installed: str | None = None, with_cli: bool = True) -> Path:
    cloud = Path(base) / "cloud"; pkg = cloud / "node_modules/wrangler"; (pkg / "bin").mkdir(parents=True, exist_ok=True)
    (cloud / "package.json").write_text(json.dumps({"devDependencies": {"wrangler": declared or version}}), encoding="utf-8")
    (cloud / "package-lock.json").write_text(json.dumps({"packages": {"node_modules/wrangler": {"version": locked or version}}}), encoding="utf-8")
    (pkg / "package.json").write_text(json.dumps({"version": installed or version}), encoding="utf-8")
    if with_cli: (pkg / "bin/wrangler.js").write_text("// synthetic cli placeholder\n", encoding="utf-8")
    return cloud

@contextlib.contextmanager
def cli_environment(node_path: Path):
    with mock.patch.dict(os.environ, {"PROJECT_NODE": str(node_path)}): os.environ.pop("NODE_FOR_RUNNER", None); yield

class _RunObj:
    def __init__(self, **fields): self.__dict__.update(fields)

class SyRun(_RunObj):
    def row(self, *extras: str) -> Row: return Row([*SY_FIELDS, *extras], [*self.values, *(getattr(self, e) for e in extras)])

def parse_marker(stdout: str, marker: str):
    for l in stdout.splitlines():
        if l.startswith(marker + " "):
            try: return json.loads(l[len(marker) + 1:])
            except ValueError: return None
    return None

def run_sy(sy, kv: FakeKV, run_dir: Path, ledger: Path, names: dict, *, seam: str = "A", outcome_path: Path | None = None, real_cli: bool = False) -> SyRun:
    argv = ["sync_sealed_snapshot_kv.py", "--run-dir", str(run_dir)] + (["--outcome-path", str(outcome_path)] if outcome_path is not None else [])
    before, (log_mark, puts_mark), sleeps, out, err, code = dict(kv.store), kv.mark(), [], io.StringIO(), io.StringIO(), None
    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(sys, "argv", argv)); st.enter_context(mock.patch.object(sy, "LEDGER", ledger)); st.enter_context(mock.patch.object(sy.time, "sleep", sleeps.append))
        try: operands = json.loads((Path(run_dir) / "objects.json").read_text(encoding="utf-8"))
        except (OSError, ValueError): operands = None
        if isinstance(operands, dict) and not any(k.endswith(":v213:snapshot-seal:v1") for k in operands): st.enter_context(mock.patch.object(sy, "_discover_last_good", return_value=(None, True)))
        if seam == "A": st.enter_context(mock.patch.object(sy, "client_put", kv.sy_put)); st.enter_context(mock.patch.object(sy, "client_get", kv.sy_get))
        else:
            st.enter_context(mock.patch.object(subprocess, "run", kv.fake_run))
            if not real_cli: st.enter_context(mock.patch.object(sy, "_cli_command", lambda: ["synthetic-cli"]))
        st.enter_context(contextlib.redirect_stdout(out)); st.enter_context(contextlib.redirect_stderr(err))
        try: code = sy.main()
        except (Exception, SystemExit) as e: code = type(e).__name__
    rec = parse_marker(out.getvalue(), "SYNC_OUTCOME")
    outcome = "NO_OUTCOME" if rec is None else (rec.get("status"), rec.get("phase"), rec.get("error_category"), rec.get("pointer_state"))
    counters = None if rec is None else (rec.get("cli_attempts_total"), rec.get("last_cli_attempts"), rec.get("last_cli_exit_code"))
    ops, diff, lw, stage = ops_of(kv, log_mark, names), store_diff(before, kv.store, names), Path(ledger).exists(), (Path(run_dir) / ".kv-stage").exists()
    return SyRun(values=(code, outcome, ops, diff, lw, stage), exit=code, outcome=outcome, ops=ops, diff=diff, ledger=lw, stage=stage, record=rec,
                 stdout=out.getvalue(), stderr=err.getvalue(), sleeps=tuple(sleeps), counters=counters, kv=kv, puts=tuple((names.get(k, k), ttl) for k, ttl in kv.puts[puts_mark:]), argv_log=list(kv.argv_log))

class RbRun(_RunObj): pass

def run_rb(rb, kv: FakeKV, root: Path, tracked, argv: list, names: dict, *, seam: str = "A") -> RbRun:
    before, (log_mark, _), kv.tracked, git_mark, out, err, code = dict(kv.store), kv.mark(), frozenset(tracked), len(kv.git_calls), io.StringIO(), io.StringIO(), None
    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(rb, "ROOT", Path(root))); st.enter_context(mock.patch.object(rb, "SNAP_DIR", Path(root) / "state/v213-snapshots"))
        if seam == "A": st.enter_context(mock.patch.object(rb, "wrangler_kv_get", kv.rb_get)); st.enter_context(mock.patch.object(rb, "wrangler_kv_put", kv.rb_put)); st.enter_context(mock.patch.object(subprocess, "run", kv.git_run))
        else: st.enter_context(mock.patch.object(subprocess, "run", kv.fake_run))
        st.enter_context(contextlib.redirect_stdout(out)); st.enter_context(contextlib.redirect_stderr(err))
        try: code = rb.main(argv)
        except (Exception, SystemExit) as e: code = type(e).__name__
    try: doc = json.loads(out.getvalue())
    except ValueError: doc = None
    outcome = doc.get("status") if (code == 0 and isinstance(doc, dict)) else ("ABORT" if code == 1 else "NO_OUTCOME")
    ops, diff = ops_of(kv, log_mark, names), store_diff(before, kv.store, names)
    return RbRun(row=Row(RB_FIELDS, (code, outcome, ops, diff, False, False)), exit=code, outcome=outcome, ops=ops, diff=diff, document=doc, stdout=out.getvalue(), stderr=err.getvalue(), kv=kv, git_calls=list(kv.git_calls[git_mark:]))

PB_GLOBALS = ("LIVE_NOW", "LIVE_STAMP", "EVALUATED_AT", "GENERATED_AT", "CLAIMED_AT", "PROMOTED_AT", "PUBLISHED_DATA_AS_OF")
class PbRun(_RunObj): pass

def run_pb(pb, snapshot_root: Path) -> PbRun:
    saved, out, err = {n: getattr(pb, n) for n in PB_GLOBALS}, io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try: pb.main(["--snapshot-root", str(snapshot_root)]); code = 0
            except (Exception, SystemExit) as e: code = type(e).__name__
    finally:
        for n, v in saved.items(): setattr(pb, n, v)
    try: summary = json.loads(out.getvalue())
    except ValueError: summary = None
    rid = summary.get("run_id") if isinstance(summary, dict) else None
    return PbRun(exit=code, summary=summary, run_id=rid, run_dir=Path(snapshot_root) / rid if isinstance(rid, str) else None, stdout=out.getvalue(), stderr=err.getvalue())

class WriteBytesRecorder:
    def __init__(self, snapshot_root: Path): self.root, self.records, self._orig = Path(snapshot_root), [], pathlib.Path.write_bytes
    def __enter__(self):
        rec = self
        def wrapper(path, data):
            if path.parent.parent == rec.root: rec.records.append((path.name, (path.parent / "pointer.raw.json").exists()))
            return rec._orig(path, data)
        self._patch = mock.patch.object(pathlib.Path, "write_bytes", wrapper); self._patch.start(); return self
    def __exit__(self, *exc): self._patch.stop(); return False
    @property
    def names(self) -> tuple: return tuple(n for n, _ in self.records)
    def pointer_existed_at(self, name: str): return next((ex for w, ex in self.records if w == name), None)
