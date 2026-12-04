#!/usr/bin/env python3
from __future__ import annotations
import re, subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit
ROOT, INDEX = Path(__file__).resolve().parents[1], "README.md"; BUDGETS = {"AGENTS.md": 6000, "skills/serenity-public-research/SKILL.md": 4000, "state/STATUS.md": 6000, "README.md": 5000, "RUNBOOK.md": 40000}; REQUIRED = ("README.md", "RUNBOOK.md", "CHANGELOG.md", "AGENTS.md", "CLAUDE.md", "SECURITY.md", "state/STATUS.md"); RETIRED, USER_DOCS = ("RUNBOOK-V342.md", "README.zh-TW.md"), ("README.md", "RUNBOOK.md", "SECURITY.md", "state/STATUS.md"); LEGACY_TERMS, EXCLUDED = re.compile(r"monopoly|2Y CAGR|(?<!非)目標價|成長分|機會分|評分|爆發力", re.I), {"_workspace", "_archive", ".git", "node_modules"}; INLINE, REFERENCE = re.compile(r'!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^\s)]+)(?:\s+"[^"\n]*")?\s*\)'), re.compile(r'^ {0,3}\[[^\]\n]+\]:\s*(<[^>\n]+>|\S+)', re.M)
def prose(text: str) -> str:
    lines, fence = [], None
    for line in text.splitlines():
        m = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        if fence:
            if m and m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip(): fence = None
            continue
        if m: fence = m[1]; continue
        lines.append(re.sub(r'(`+).*?\1', '', line))
    return '\n'.join(lines)
link_targets = lambda text: [m[1].strip('<>') for p in (INLINE, REFERENCE) for m in p.finditer(prose(text))]
def local_target(root: Path, source: str, target: str) -> Path | None:
    if target.startswith(('#', '//')): return None
    url = urlsplit(target)
    if url.scheme:
        if url.scheme not in {'http', 'https', 'mailto'}: raise ValueError('unsupported link scheme')
        return None
    if not (name := unquote(url.path)): return None
    if '\\' in name: raise ValueError('backslash in file link')
    path = (root / name.lstrip('/') if name.startswith('/') else root / Path(source).parent / name).resolve()
    if not path.is_relative_to(root.resolve()): raise ValueError('file link escapes repository')
    if any(part in EXCLUDED for part in path.relative_to(root.resolve()).parts): raise ValueError('file link enters excluded workspace')
    return path
def markdown_paths(root: Path) -> list[str]:
    out = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--cached', '--others', '--exclude-standard', '-z', '--', '*.md'], stderr=subprocess.DEVNULL)
    if not (paths := sorted({p.decode('utf-8') for p in out.split(b'\0') if p})): raise ValueError('Markdown inventory is empty')
    return paths
def audit(root: Path = ROOT) -> tuple[list[str], dict[str, int]]:
    findings, documents, sizes = [], {}, {}
    for name in markdown_paths(root):
        path = root / name
        if any(part in EXCLUDED for part in Path(name).parts) or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()): findings.append(f'{name}: unsafe document path'); continue
        try: raw = path.read_bytes(); documents[name], sizes[name] = raw.decode('utf-8-sig'), len(raw)
        except (OSError, UnicodeError): findings.append(f'{name}: missing/unreadable UTF-8 document')
    for name, maximum in BUDGETS.items():
        if name not in documents: findings.append(f'{name}: required entrypoint missing')
        elif sizes[name] > maximum: findings.append(f'{name}: {sizes[name]} bytes exceeds {maximum}')
    indexed = {INDEX}
    for name, text in documents.items():
        if not text.strip(): findings.append(f'{name}: empty document')
        for target in link_targets(text):
            try:
                if (path := local_target(root, name, target)) is None: continue
                if not path.exists(): findings.append(f'{name}: missing local file link {target}')
                if name == INDEX: indexed.add(path.relative_to(root.resolve()).as_posix())
            except ValueError: findings.append(f'{name}: unsafe/malformed link')
    findings.extend(f'{n}: required document missing' for n in REQUIRED if n not in documents); findings.extend(f'{n}: retired document present' for n in RETIRED if n in documents or (root / n).exists()); findings.extend(f'{n}: legacy term {t!r}' for n in USER_DOCS for t in sorted({m[0] for m in LEGACY_TERMS.finditer(documents.get(n, ''))}))
    if INDEX not in documents: findings.append(f'{INDEX}: documentation index missing')
    findings.extend(f'{n}: not linked from {INDEX}' for n in sorted(set(documents) - indexed)); return findings, {'markdown_files': len(documents), 'markdown_bytes': sum(sizes.values())}
def main() -> int:
    try: findings, stats = audit()
    except (OSError, ValueError, subprocess.CalledProcessError): print('DOCUMENTATION STRUCTURE FAILED: Git inventory unavailable'); return 1
    print(f"DOCUMENTATION STRUCTURE: {stats['markdown_files']} Markdown files / {stats['markdown_bytes']} bytes"); [print(f'- {f}') for f in findings]; print('DOCUMENTATION STRUCTURE ' + ('FAILED' if findings else 'PASSED (offline file targets; not semantic certification)')); return int(bool(findings))
if __name__ == '__main__': raise SystemExit(main())
