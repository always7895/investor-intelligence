#!/usr/bin/env python3
"""Reconstruct the pinned R6 file tree from local base Git objects and postimages."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

BASE_COMMIT = 'ffa65d4eeb51849fb4126247516505ae97b99343'
BASE_TREE = '5a6591ea69f47cf825bf2bfa5426dc949f794473'
TARGET_TREE = 'e3aa51c50e2583ed992f5b14c942a419cc6e3d15'
BASE_COUNT = 1410
FILE_COUNT = 1427
CHANGES = {'A': 17, 'M': 48}
HEX40 = re.compile(rb'[0-9a-f]{40}')
HEX64 = re.compile(r'[0-9a-f]{64}')
DEVICE = re.compile(r'(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])', re.I)


class Reject(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Reject(reason)


def git(repo, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1',
               GIT_ALLOW_PROTOCOL='', GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0',
               GIT_CEILING_DIRECTORIES=str(repo.parent))
    result = subprocess.run(['git', '-C', str(repo), *args], input=data,
                            capture_output=True, env=env)
    require(result.returncode == 0, f'Git {args[0]} failed')
    return result.stdout


def components(path):
    require(isinstance(path, str), 'path is not text')
    parts = path.split('/')
    for part in parts:
        require(part not in ('', '.', '..') and part.casefold() != '.git' and
                not part.endswith(('.', ' ')) and
                not any(c in '\\:<>"|?*' or ord(c) < 32 for c in part) and
                not DEVICE.fullmatch(part.split('.', 1)[0].rstrip(' ')), 'unsafe path')
    return parts


def kind(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not (
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT), 'link or reparse point')
    return info.st_mode


def directory_chain(path):
    for part in (*reversed(path.parents), path):
        require(stat.S_ISDIR(kind(part)), 'expected an ordinary directory')


def inventory(root):
    require(stat.S_ISDIR(kind(root)), 'expected an ordinary tree root')
    files, dirs = set(), set()
    pending = [root]
    while pending:
        for entry in pending.pop().iterdir():
            rel = entry.relative_to(root).as_posix()
            components(rel)
            mode = kind(entry)
            if stat.S_ISDIR(mode):
                dirs.add(rel)
                pending.append(entry)
            else:
                require(stat.S_ISREG(mode), 'non-regular tree entry')
                files.add(rel)
    return files, dirs


def parent_paths(paths):
    dirs = set()
    for path in paths:
        parts = components(path)
        dirs.update('/'.join(parts[:n]) for n in range(1, len(parts)))
    return dirs


def unique_keys(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'duplicate manifest JSON key')
    return result


def read_overlay(root, base):
    manifest_path = root / 'manifest.json'
    require(stat.S_ISREG(kind(manifest_path)), 'manifest is not a regular file')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'), object_pairs_hook=unique_keys)
    require(isinstance(manifest, dict) and set(manifest) == {
        'base_commit', 'target_tree', 'file_count', 'files'}, 'invalid manifest keys')
    require(manifest['base_commit'] == BASE_COMMIT and manifest['target_tree'] == TARGET_TREE and
            type(manifest['file_count']) is int and manifest['file_count'] == FILE_COUNT, 'manifest pin mismatch')
    rows = manifest['files']
    require(isinstance(rows, list) and len(rows) == sum(CHANGES.values()), 'invalid overlay count')
    digests = {}
    counts = dict.fromkeys(CHANGES, 0)
    previous = ''
    for row in rows:
        require(isinstance(row, dict) and set(row) == {'path', 'sha256', 'change'}, 'invalid manifest row')
        path, digest, change = row['path'], row['sha256'], row['change']
        components(path)
        require(previous < path, 'unsorted or duplicate manifest path')
        previous = path
        require(isinstance(digest, str) and HEX64.fullmatch(digest), 'invalid SHA-256')
        require(change == ('M' if path in base else 'A'), 'A/M disagrees with base tree')
        counts[change] += 1
        digests[path] = digest
    require(counts == CHANGES, 'A/M totals disagree with pins')
    files, dirs = inventory(root / 'overlay')
    require(files == digests.keys() and dirs == parent_paths(digests), 'overlay contains missing or extra entries')
    payload = {}
    for path, digest in digests.items():
        data = (root / 'overlay' / path).read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, 'postimage SHA-256 mismatch')
        payload[path] = data
    return payload


def base_files(repo):
    actual = git(repo, 'rev-parse', '--verify', BASE_COMMIT + '^{commit}').strip()
    require(actual == BASE_COMMIT.encode(), 'base commit mismatch')
    tree = git(repo, 'rev-parse', '--verify', BASE_COMMIT + '^{tree}').strip()
    require(tree == BASE_TREE.encode(), 'base tree mismatch')
    paths = {}
    raw = git(repo, 'ls-tree', '-rz', '--full-tree', BASE_TREE)
    require(raw.endswith(b'\0'), 'truncated base inventory')
    for entry in raw[:-1].split(b'\0'):
        head, name = entry.split(b'\t', 1)
        mode, objtype, oid = head.split(b' ')
        require(mode == b'100644' and objtype == b'blob' and HEX40.fullmatch(oid), 'unexpected base entry type')
        path = name.decode('utf-8')
        components(path)
        require(path not in paths, 'duplicate base path')
        paths[path] = oid
    require(len(paths) == BASE_COUNT, 'base file count mismatch')
    return paths


def oid_for(data):
    digest = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0', usedforsecurity=False)
    digest.update(data)
    return digest.hexdigest().encode()


def fetch_blobs(repo, oids):
    requested = sorted(set(oids))
    response = io.BytesIO(git(repo, 'cat-file', '--batch', data=b'\n'.join(requested) + b'\n'))
    blobs = {}
    for oid in requested:
        header = response.readline().rstrip(b'\n').split(b' ')
        require(len(header) == 3 and header[:2] == [oid, b'blob'] and header[2].isdigit(), 'missing base blob')
        size = int(header[2])
        data = response.read(size)
        require(len(data) == size and response.read(1) == b'\n' and oid_for(data) == oid, 'base blob drift')
        blobs[oid] = data
    require(not response.read(1), 'unexpected base blob data')
    return blobs


def git_tree(repo, entries):
    index_info = b''.join(b'100644 ' + oid + b'\t' + path.encode('utf-8') + b'\0'
                          for path, oid in sorted(entries.items()))
    git(repo, 'update-index', '-z', '--index-info', data=index_info)
    return git(repo, 'write-tree', '--missing-ok').strip()


def reconstruct(repo, out, package):
    directory_chain(repo)
    directory_chain(out.parent)
    components(out.name)
    require(not os.path.lexists(out), 'output already exists')
    require(not out.is_relative_to(package / 'overlay') and not out.is_relative_to(repo),
            'output overlaps an input tree')
    require(not any(p.casefold() == '.git' for p in out.parts), 'output is within Git metadata')
    base = base_files(repo)
    postimages = read_overlay(package, base)
    final = dict(base)
    final.update((path, oid_for(data)) for path, data in postimages.items())
    dirs = parent_paths(final)
    require(len(final) == FILE_COUNT and not dirs.intersection(final), 'final inventory mismatch')
    require(len({path.casefold() for path in (*final, *dirs)}) == len(final) + len(dirs), 'case-colliding paths')
    with tempfile.TemporaryDirectory(prefix='r6-tree-', dir=out.parent) as tmp:
        scratch_git = Path(tmp)
        git(scratch_git, 'init', '--bare', '--object-format=sha1', '--template=')
        require(git_tree(scratch_git, final) == TARGET_TREE.encode(), 'Git target tree mismatch')
        blobs = fetch_blobs(repo, (oid for path, oid in base.items() if path not in postimages))
        out.mkdir()
        for path in sorted(dirs):
            (out / path).mkdir()
        for path, oid in final.items():
            dest = out / path
            with dest.open('xb') as handle:
                handle.write(postimages[path] if path in postimages else blobs[oid])
            dest.chmod(0o644)
        files, actual_dirs = inventory(out)
        require(files == final.keys() and actual_dirs == dirs, 'output inventory drift')
        actual = {path: oid_for((out / path).read_bytes()) for path in files}
        require(actual == final and git_tree(scratch_git, actual) == TARGET_TREE.encode(), 'output Git tree drift')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-repo', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        reconstruct(Path(os.path.abspath(args.base_repo)), Path(os.path.abspath(args.out)),
                    Path(__file__).absolute().parent)
    except (OSError, ValueError, Reject) as error:
        parser.exit(1, f'RECONSTRUCT_STOP: {error if isinstance(error, Reject) else type(error).__name__}\n')
    print(f'RECONSTRUCT_VERIFIED tree={TARGET_TREE} files={FILE_COUNT}')


if __name__ == '__main__':
    main()
