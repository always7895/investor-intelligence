"""Independent product publication over one immutable, atomically promoted seal."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
from core_primitives import parse_utc_iso, sha256_hex
import ranking_write_policy as writes

SEAL_KEY, PIPELINE_KEY, CORE_PERIOD_SECONDS = "v213:snapshot-seal:v1", "last_successful_pipeline_timestamp", 12 * 3600
RANKING_KEYS = frozenset({"v213:bottleneck-top20:v3", "v213:revenue-guidance-binding:v1"})
PERIOD_SECONDS, MAX_AGE_SECONDS = {"market": 2 * 3600, "prices": 3 * 3600, "identity": 7 * 86400}, {"market": 6 * 3600, "prices": 4 * 86400, "identity": 8 * 86400}
encoded = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
digest = lambda body: sha256_hex(body.encode("utf-8"))
stamp = lambda now: now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def instant(raw: str) -> datetime:
    if not isinstance(raw, str): raise ValueError("PRODUCT_CLOCK_INVALID")
    if (val := parse_utc_iso(raw)).tzinfo is None or val.utcoffset().total_seconds() != 0: raise ValueError("PRODUCT_CLOCK_INVALID")
    return val.astimezone(timezone.utc)
def product(logical: str) -> str | None:
    if logical.startswith("v213:identity:v2:"): return "identity"
    if logical.startswith("v213:prices:v1:"): return "prices"
    return "market" if logical in {"v213:quotes:v1", "v213:options:v1", "v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options:v2:s3", "v213:options:v2:s4", "v213:options-coverage:v1"} else None

is_market_partition_blob = lambda logical: product(logical) is not None or logical.startswith(("v213:vm:", "v213:13f:", "v213:scorecard:", "v213:estimates:"))
def core_keys() -> tuple[str, ...]: from publish_sealed_snapshot import MACRO_KEY, OBJECT_KEYS; return (*OBJECT_KEYS, MACRO_KEY)

def parts(objects: dict[str, str], pointer: dict) -> dict:
    import top20_carry_forward as carry; run = pointer.get("run_id")
    if not isinstance(run, str) or not carry.RUN_ID.fullmatch(run): raise ValueError("PRODUCT_RUN_INVALID")
    raw = objects[f"snapshot:{run}:{SEAL_KEY}"]
    if digest(raw) != pointer.get("seal_sha256"): raise ValueError("PRODUCT_SEAL_DIGEST")
    if (man := json.loads(raw)).get("run_id") != run or not isinstance(man.get("objects"), dict): raise ValueError("PRODUCT_SEAL_INVALID")
    if (reused_core := "core_run_id" in man) != ("ranking_persisted_at" in man): raise ValueError("PRODUCT_CORE_METADATA")
    if not isinstance(core_run := man.get("core_run_id", run), str) or not carry.RUN_ID.fullmatch(core_run): raise ValueError("PRODUCT_CORE_METADATA")
    gen, ek = instant(man["generated_at"]), core_keys()
    if instant(man.get("ranking_persisted_at", man["generated_at"])) > gen: raise ValueError("PRODUCT_CLOCK_INVALID")
    clocks = man.get("product_persisted_at", {})
    if not isinstance(clocks, dict) or not set(clocks) <= set(PERIOD_SECONDS) or any(instant(v) > gen for v in clocks.values()): raise ValueError("PRODUCT_CLOCK_INVALID")
    eager, lazy, phys = {}, {}, {}
    for logical, entry in man["objects"].items():
        if not isinstance(entry, dict): raise ValueError("PRODUCT_OBJECT_INVALID")
        key = f"snapshot:{run if reused_core and logical == PIPELINE_KEY else core_run}:{logical}" if logical in ek else "blob:v1:" + entry["sha256"]
        body = objects[key]
        if digest(body) != entry.get("sha256") or len(body.encode("utf-8")) != entry.get("utf8_bytes"): raise ValueError("PRODUCT_OBJECT_DIGEST")
        (eager if logical in ek else lazy)[logical] = body; phys[key] = logical
    if reused_core:
        if set(objects) != set(phys) | {f"snapshot:{run}:{SEAL_KEY}"} or set(eager) != set(ek): raise ValueError("PRODUCT_OBJECT_NAMESPACE")
        if instant(eager[PIPELINE_KEY]) != gen: raise ValueError("PRODUCT_PIPELINE_CLOCK")
    return {"core": eager, "lazy": lazy, "manifest": man, "pointer": pointer, "core_run_id": core_run, "physical": phys}

def write_plan(objects: dict[str, str], pointer: dict, ledger: dict[str, float], now: datetime, attempts: int = 3, reuse_seconds: int = 20 * 86400) -> dict:
    ek, run = core_keys(), pointer["run_id"]; seal_key = f"snapshot:{run}:{SEAL_KEY}"
    detail = parts(objects, pointer) if seal_key in objects else None
    ranking_root = detail and instant(detail["manifest"].get("ranking_persisted_at", detail["manifest"]["generated_at"])) == instant(detail["manifest"]["generated_at"])
    ctrl = "ranking" if not detail or ranking_root else "market"; reused, assign = set(), {}
    for k in objects:
        logical = detail["physical"].get(k) if detail else None
        assign[k] = ctrl if (k == seal_key or logical == PIPELINE_KEY) else ("market" if logical and is_market_partition_blob(logical) else "ranking")
        if logical in ek and logical != PIPELINE_KEY and detail and detail["core_run_id"] != run: reused.add(k)
        elif k.startswith("blob:v1:") and 0 <= now.timestamp() - ledger.get(k[8:], 0.0) < reuse_seconds: reused.add(k)
    assign["snapshot:current"] = ctrl; counts = {"ranking": 0, "market": 0}
    for k, b in assign.items():
        if k not in reused: counts[b] += attempts
    return {"counts": counts, "reused": reused, "assignment": assign}

def _healthy(groups: dict[str, str], now: datetime) -> dict[str, str]:
    res, id_times, id_ok = {}, [], True
    for body in (v for k, v in groups.items() if product(k) == "identity"):
        try:
            if not isinstance(doc := json.loads(body), dict) or "generated_at" not in doc: raise ValueError("IDENTITY_CLOCK_UNAVAILABLE")
            id_times.append(instant(doc["generated_at"]))
        except (ValueError, TypeError, KeyError): id_ok = False; break
    id_ok = id_ok and bool(id_times) and all(-300 <= (now - v).total_seconds() <= MAX_AGE_SECONDS["identity"] for v in id_times)
    for k, body in groups.items():
        if (kind := product(k)) == "identity":
            if id_ok: res[k] = body
        elif kind is not None:
            try:
                if -300 <= (now - instant(json.loads(body)["generated_at"])).total_seconds() <= MAX_AGE_SECONDS[kind]: res[k] = body
            except (ValueError, KeyError, TypeError): pass
    return res

def choose_products(old: dict[str, str], fresh: dict[str, str], clocks: dict, now: datetime, fallback_clock: str) -> tuple[dict[str, str], dict]:
    h_old, h_fresh, sel, sel_clks = _healthy(old, now), _healthy(fresh, now), {}, dict(clocks)
    for kind, period in PERIOD_SECONDS.items():
        prior, newer = {k: v for k, v in h_old.items() if product(k) == kind}, {k: v for k, v in h_fresh.items() if product(k) == kind}
        last = clocks.get(kind, fallback_clock if prior else None)
        if last is not None and now < instant(last): raise ValueError("PRODUCT_CLOCK_IN_FUTURE")
        due = last is None or (now - instant(last)).total_seconds() >= period
        cand = newer if (kind == "identity" and due and newer) else ({**prior, **newer} if due else prior)
        if kind == "market" and due and cand != prior:
            from publish_sealed_snapshot import lazy_options_coverage_body
            cand.pop("v213:options-coverage:v1", None); cand.update(lazy_options_coverage_body(cand.get("v213:options:v2"), now))
        if cand != prior: sel_clks[kind] = stamp(now)
        sel.update(cand)
    return sel, sel_clks
def _assemble(base: dict, ranking_lazy: dict[str, str], products: dict[str, str], clocks: dict, now: datetime, *, new_core: bool, ranking_clock: str) -> tuple[dict[str, str], str]:
    old, lazy = base["manifest"], {**ranking_lazy, **products}; core_run, tx, eager = base["core_run_id"], old["transaction_id"], dict(base["core"])
    run = old["run_id"] if new_core else f"{now:%Y%m%dT%H%M%SZ}-" + digest(encoded({"core": core_run, "at": stamp(now), "ranking_at": ranking_clock, "lazy": {k: digest(b) for k, b in sorted(lazy.items())}}))[:12]
    eager[PIPELINE_KEY] = stamp(now); entries = {k: {"sha256": digest(b), "utf8_bytes": len(b.encode("utf-8"))} for k, b in [*eager.items(), *lazy.items()]}
    seal_text = encoded({**old, "run_id": run, "transaction_id": tx, "generated_at": stamp(now), "core_run_id": core_run, "ranking_persisted_at": ranking_clock, "product_persisted_at": clocks, "objects": entries})
    objects = {**{f"snapshot:{run if k == PIPELINE_KEY else core_run}:{k}": b for k, b in eager.items()}, **{"blob:v1:" + digest(b): b for b in lazy.values()}, f"snapshot:{run}:{SEAL_KEY}": seal_text}
    return objects, encoded({**base["pointer"], "run_id": run, "transaction_id": tx, "promoted_at": stamp(now), "seal_sha256": digest(seal_text)})

def prepare_publication(snapshot_root: Path, objects: dict[str, str], pointer_text: str, now: datetime, *, previous: dict | None = None, fresh_products: dict[str, str] | None = None, confirmed_only: bool = False, reconcile: bool = False, allow_confirmed_heartbeat: bool = True) -> dict:
    import sync_sealed_snapshot_kv as sync, top20_carry_forward as carry; root = carry.plain_path(snapshot_root)
    if previous is None:
        try: previous = carry.confirmed_snapshot(root)
        except (OSError, ValueError, KeyError, TypeError): previous = None
        if previous is None and reconcile: previous = sync.reconcile_confirmed_snapshot(root)
    pointer = json.loads(pointer_text); candidate, cand_rank = parts(objects, pointer), carry.ranking_from_objects(objects, pointer)
    if previous is None:
        if confirmed_only or (cand_rank is None and reconcile): raise ValueError("BOOTSTRAP_REQUIRED")
        if cand_rank is None: return {"objects": objects, "pointer": pointer_text}
    old = parts(previous["objects"], previous["pointer"]) if previous else None
    due = "CANDIDATE_UNAVAILABLE" if cand_rank is None else writes.publication_due(previous["ranking"] if previous else None, cand_rank, now)
    ranking_due = (allow_confirmed_heartbeat and (now - instant(old["manifest"].get("ranking_persisted_at", old["manifest"]["generated_at"]))).total_seconds() >= writes.HEARTBEAT_SECONDS) if confirmed_only else (due not in {"NO_CHANGE", "CANDIDATE_UNAVAILABLE"})
    old_lazy = old["lazy"] if old else {}
    prods, clocks = choose_products(old_lazy, fresh_products if fresh_products is not None else candidate["lazy"], old["manifest"].get("product_persisted_at", {}) if old else {}, now, old["manifest"]["generated_at"] if old else stamp(now))
    ledger, budget = sync.load_ledger(), writes.PublicationWriteBudget(sync.LEDGER.with_name("ranking-kv-write-budget.json"))
    reason = "CANDIDATE_UNAVAILABLE" if cand_rank is None else "NO_CHANGE"
    for allow_r, allow_p in (((ranking_due, True), (False, True), (ranking_due, False)) if ranking_due else ((False, True),)):
        if old is None and not allow_r: continue
        r_base = candidate if allow_r and not confirmed_only else old
        refresh_core = allow_r and not confirmed_only and (old is None or (candidate["core_run_id"] != old["core_run_id"] and (now - datetime.strptime(old["core_run_id"][:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)).total_seconds() >= CORE_PERIOD_SECONDS))
        if (base := r_base if refresh_core else old) is None: continue
        ch_prods = {k: v for k, v in (prods if allow_p else _healthy(old_lazy, now)).items() if product(k)}
        ch_clks = clocks if allow_p else (dict(old["manifest"].get("product_persisted_at", {})) if old else {})
        r_lazy, old_prods = {k: v for k, v in r_base["lazy"].items() if k in RANKING_KEYS}, {k: v for k, v in old_lazy.items() if product(k)}
        if not allow_r and ch_prods == old_prods: continue
        sel, sel_ptr = _assemble(base, r_lazy, ch_prods, ch_clks, now, new_core=refresh_core, ranking_clock=(stamp(now) if allow_r else old["manifest"].get("ranking_persisted_at", old["manifest"]["generated_at"])))
        plan = write_plan(sel, json.loads(sel_ptr), ledger, now, sync.ATTEMPTS, sync.BLOB_REUSE_SECONDS)
        if old is None or budget.can_reserve(plan["counts"], now):
            return {"objects": sel, "pointer": sel_ptr, "ranking_status": "PERSISTED" if allow_r else "REUSED", "ranking_reason": due if allow_r or not ranking_due else "WRITE_BUDGET", "writes_by_product": plan["counts"]}
        reason = "WRITE_BUDGET"
    if previous is None: raise ValueError("BOOTSTRAP_REQUIRED")
    return {"retained": carry.retained_snapshot(root, reason)}
