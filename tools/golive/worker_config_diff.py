#!/usr/bin/env python3
"""Compare two Worker wrangler TOML files. Prints ONLY key names / binding names that differ (never any value, cron string included).

Usage: python worker_config_diff.py --a A.toml --b B.toml
No value is ever printed: lines are "added|removed|changed <key path>".
Exit 0: no difference. Exit 1: differences. Exit 2: unreadable input.
"""
from __future__ import annotations
import argparse, re, sys, tomllib
from pathlib import Path

SENSITIVE = re.compile(r"(^|_)(id|token|secret|key|password|credential)s?$|_id$", re.I)
NAME_KEYS = ("binding", "name", "tag")


def sensitive(name: str) -> bool:
    return bool(SENSITIVE.search(name.rsplit(".", 1)[-1].rsplit("]", 1)[-1].lstrip(".")))


def flatten(node, path: str, out: dict) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            flatten(v, f"{path}.{k}" if path else str(k), out)
    elif isinstance(node, list):
        if node and all(isinstance(x, dict) for x in node):
            for i, item in enumerate(node):
                label = next((str(item[n]) for n in NAME_KEYS if n in item), str(i))
                flatten(item, f"{path}[{label}]", out)
        else:
            out[path] = tuple(map(repr, node))
    else:
        out[path] = node


def load(p: str) -> dict:
    out: dict = {}
    flatten(tomllib.loads(Path(p).read_text(encoding="utf-8")), "", out)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    args = ap.parse_args(argv)
    try:
        a, b = load(args.a), load(args.b)
    except Exception as exc:                          # noqa: BLE001
        print("ERROR unreadable config: " + type(exc).__name__)
        return 2
    lines = []
    for k in sorted(set(a) | set(b)):
        if k not in b:
            lines.append(f"removed {k}")
        elif k not in a:
            lines.append(f"added {k}")
        elif a[k] != b[k]:
            lines.append(f"changed {k}")
    for line in lines:
        print(line)
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
