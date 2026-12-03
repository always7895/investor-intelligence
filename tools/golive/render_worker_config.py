#!/usr/bin/env python3
"""Render the private v3.4.2 Worker deploy config from the package template and the current live config.

  python render_worker_config.py --template <package cloud/wrangler.v342.production.template.toml> \
      --live <current private live wrangler config> --out <path> [--entry <v342-production-worker.ts>]

Output = the template with: name := live name; each [[kv_namespaces]] id := the live id of the same binding (each of
PUBLIC_CACHE / TENANT_PRIVATE_CACHE / EPHEMERAL_SECURITY_CACHE exactly once in live); [vars]: template wins except
V213_LINE_ACCESS_MODE and V21_SCHEDULED_PUSH_ENABLED (copied from live verbatim, presence or absence) and the CARRY keys
(copied from live when present; this includes V352_UX). Every other live-only var is dropped (names listed). main / compatibility_date / crons /
DO bindings / migrations come from the template.
Refuses: live's LAST migration tag missing from the rendered migrations; a live DO class_name the v342 entry does not export;
all_friends without the V213_FRIEND_QA_GATE binding; --out exists with other bytes; --out inside an install root.
Never prints a value: only key names, binding names, decision codes and the output sha256. Atomic write.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys, tempfile, tomllib
from pathlib import Path

BINDINGS = ("PUBLIC_CACHE", "TENANT_PRIVATE_CACHE", "EPHEMERAL_SECURITY_CACHE")
CRONS = ["0 2 * * *", "0 10 * * *", "0 18 * * *", "40 * * * *"]
LIVE_WINS = ("V213_LINE_ACCESS_MODE", "V21_SCHEDULED_PUSH_ENABLED")
CARRY = ("V21_OWNER_PAIRING_ENABLED", "MAX_WEBHOOK_AGE_SECONDS", "MAX_REQUESTS_PER_MINUTE", "V213_FRIEND_QA_GLOBAL_INFLIGHT",
         "V213_FRIEND_QA_QUEUE_MAX", "V213_FRIEND_QA_ACQUIRE_WAIT_MS", "V213_FRIEND_JOB_WRITES_PER_DAY",
         "PUBLIC_DATA_MAX_AGE_SECONDS", "OPTION_DATA_MAX_AGE_SECONDS",
         "V352_UX")   # v3.5.2 UX flag: the template never sets it, so a render that dropped it would silently switch the live UX off


class Refuse(Exception):
    pass


def load(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        raise Refuse("RENDER_INPUT_UNREADABLE") from None


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    raise Refuse("RENDER_VAR_TYPE_UNSUPPORTED")


def exported_classes(entry: Path) -> set:
    try:
        text = entry.read_text(encoding="utf-8")
    except OSError:
        raise Refuse("RENDER_ENTRY_UNREADABLE") from None
    out = set()
    for m in re.finditer(r"^export\s*\{([^}]*)\}", text, re.M):
        for part in m.group(1).split(","):
            name = part.strip().split(" as ")[-1].strip()
            if name:
                out.add(name)
    for m in re.finditer(r"^export\s+(?:abstract\s+)?class\s+([A-Za-z0-9_]+)", text, re.M):
        out.add(m.group(1))
    return out


def inside_install_root(out: Path) -> bool:
    for p in (out.parent, *out.parent.parents):
        if p.name in ("V213Runtime", "V342State") or (p / "V213Runtime").exists() or (p / "V342State").exists():
            return True
    return False


def render(template: Path, live: Path, entry: Path) -> tuple[str, list, list]:
    t, lv = load(template), load(live)
    if t.get("triggers", {}).get("crons") != CRONS:
        raise Refuse("RENDER_TEMPLATE_CRONS_NOT_THE_FOUR")   # a 3-cron template would drop the heartbeat at every cutover
    live_name = lv.get("name")
    if not isinstance(live_name, str) or not live_name:
        raise Refuse("RENDER_LIVE_NAME_MISSING")
    ids = {}
    for b in BINDINGS:
        rows = [x for x in lv.get("kv_namespaces", []) if isinstance(x, dict) and x.get("binding") == b]
        if len(rows) != 1 or not isinstance(rows[0].get("id"), str) or not rows[0]["id"]:
            raise Refuse("RENDER_LIVE_KV_BINDING_NOT_EXACTLY_ONCE:" + b)
        ids[b] = rows[0]["id"]
    tvars, lvars = dict(t.get("vars", {})), dict(lv.get("vars", {}))
    mig_tags = [m.get("tag") for m in t.get("migrations", [])]
    live_mig = [m.get("tag") for m in lv.get("migrations", [])]
    if live_mig and live_mig[-1] not in mig_tags:
        raise Refuse("RENDER_LIVE_LAST_MIGRATION_NOT_IN_TEMPLATE")
    exported = exported_classes(entry)
    for d in lv.get("durable_objects", {}).get("bindings", []):
        if d.get("class_name") not in exported:
            raise Refuse("RENDER_LIVE_DO_CLASS_NOT_EXPORTED:" + str(d.get("name")))
    rendered_do = [d.get("name") for d in t.get("durable_objects", {}).get("bindings", [])]
    if lvars.get("V213_LINE_ACCESS_MODE") == "all_friends" and "V213_FRIEND_QA_GATE" not in rendered_do:
        raise Refuse("RENDER_ALL_FRIENDS_WITHOUT_FRIEND_GATE")
    # final vars
    final = {k: v for k, v in tvars.items() if k not in LIVE_WINS}
    for k in LIVE_WINS:
        if k in lvars:
            final[k] = lvars[k]
    for k in CARRY:
        if k in lvars:
            final[k] = lvars[k]
    dropped = sorted(k for k in lvars if k not in tvars and k not in CARRY and k not in LIVE_WINS)
    # textual transform of the template (keeps its comments/order)
    out, section, cur_binding, vars_done = [], "", None, False
    for raw in t_lines(template):
        line = raw.rstrip("\r\n")
        m = re.match(r"^\s*\[(\[?)([^\]]+)\]\]?\s*(#.*)?$", line)
        if m:
            if section == "vars" and not vars_done:
                out.extend(var_lines(final))
                vars_done = True
            section = m.group(2).strip()
            cur_binding = None
            if section == "vars":
                out.append(line)
                continue
            out.append(line)
            continue
        if section == "":
            if re.match(r"^name\s*=", line):
                out.append("name = " + toml_value(live_name))
                continue
        elif section == "kv_namespaces":
            mb = re.match(r'^binding\s*=\s*"([^"]+)"', line)
            if mb:
                cur_binding = mb.group(1)
            if re.match(r"^id\s*=", line):
                if cur_binding not in ids:
                    raise Refuse("RENDER_TEMPLATE_UNKNOWN_BINDING")
                out.append("id = " + toml_value(ids[cur_binding]))
                continue
        elif section == "vars":
            continue    # replaced as one block (template comments inside [vars] are dropped; values rendered from `final`)
        out.append(line)
    if section == "vars" and not vars_done:
        out.extend(var_lines(final))
    text = "\n".join(out).rstrip("\n") + "\n"
    check = tomllib.loads(text)
    if check.get("name") != live_name or check.get("vars") != final:
        raise Refuse("RENDER_SELF_CHECK_FAILED")
    return text, dropped, sorted(final)


def t_lines(path: Path):
    return path.read_text(encoding="utf-8").splitlines(keepends=True)


def var_lines(final: dict) -> list:
    return ["%s = %s" % (k, toml_value(v)) for k, v in final.items()] + [""]


def write_atomic(out: Path, data: bytes) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(out.parent), prefix=out.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", type=Path, required=True)
    ap.add_argument("--live", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--entry", type=Path)
    a = ap.parse_args(argv)
    try:
        out = a.out.resolve()
        if inside_install_root(out):
            raise Refuse("RENDER_OUT_INSIDE_INSTALL_ROOT")
        entry = a.entry or (a.template.resolve().parent / "src/v213/v342-production-worker.ts")
        text, dropped, kept = render(a.template, a.live, entry)
        data = text.encode("utf-8")
        if out.exists() and out.read_bytes() != data:
            raise Refuse("RENDER_OUT_EXISTS_DIFFERENT")
        if not out.exists():
            write_atomic(out, data)
        print("RENDER_OK sha256=" + hashlib.sha256(data).hexdigest())
        print("RENDER_VARS_KEPT " + ",".join(kept))
        print("RENDER_VARS_DROPPED " + (",".join(dropped) if dropped else "-"))
        print("RENDER_BINDINGS " + ",".join(BINDINGS))
        return 0
    except Refuse as e:
        print("RENDER_REFUSED " + str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
