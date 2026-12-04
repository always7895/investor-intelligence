#!/usr/bin/env python3
"""Compare two Worker wrangler TOML files; prints only differing key/binding names (never values)."""
from __future__ import annotations
import argparse, re, sys, tomllib
from pathlib import Path

SENSITIVE = re.compile(r"(^|_)(id|token|secret|key|password|credential)s?$|_id$", re.I)
NAME_KEYS = ("binding", "name", "tag")
sensitive = lambda name: bool(SENSITIVE.search(name.rsplit(".", 1)[-1].rsplit("]", 1)[-1].lstrip(".")))

def flatten(node, path: str, out: dict) -> None:
    if isinstance(node, dict):
        for k, v in node.items(): flatten(v, f"{path}.{k}" if path else str(k), out)
    elif isinstance(node, list) and node and all(isinstance(x, dict) for x in node):
        for i, item in enumerate(node): flatten(item, f"{path}[{next((str(item[n]) for n in NAME_KEYS if n in item), str(i))}]", out)
    elif isinstance(node, list): out[path] = tuple(map(repr, node))
    else: out[path] = node

load = lambda p: (lambda out: (flatten(tomllib.loads(Path(p).read_text(encoding="utf-8")), "", out), out)[1])({})

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--a", required=True); ap.add_argument("--b", required=True); args = ap.parse_args(argv)
    try: a, b = load(args.a), load(args.b)
    except Exception as exc: print("ERROR unreadable config: " + type(exc).__name__); return 2
    lines = [f"{'removed' if k not in b else 'added' if k not in a else 'changed'} {k}" for k in sorted(set(a) | set(b)) if k not in b or k not in a or a[k] != b[k]]
    for line in lines: print(line)
    return 1 if lines else 0

if __name__ == "__main__": sys.exit(main())
