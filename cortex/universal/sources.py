"""Read local snapshots without extracting ZIPs, running Git or registering a writable project."""

from collections import Counter
import hashlib
import os
from pathlib import Path
import stat
from zipfile import ZipFile, BadZipFile
from cortex.universal.registry import allowed, suffix
from cortex.universal.store import MAX_BYTES

MAX_TOTAL = 192_000_000
MAX_FILES = 30000


def files(root, rules, unknown, skipped):
    seen = set()
    total = 0

    def accept(path, size):
        nonlocal total
        if path.casefold() in seen or len(seen) >= MAX_FILES:
            raise ValueError('Duplicate path or too many entries')
        seen.add(path.casefold())
        if size > MAX_BYTES or not allowed(path, rules, unknown):
            skipped['filtered'] += 1
            return False
        total += size
        if total > MAX_TOTAL:
            raise ValueError('Snapshot too large')
        return True

    if root.is_dir():

        def fail(exc):
            raise exc

        for folder, dirs, names in os.walk(root, onerror=fail):
            safe = []
            for d in dirs:
                sub = Path(folder) / d
                if (
                    sub.is_symlink()
                    or sub.is_junction()
                    or d in ('.git', '.venv', 'node_modules', 'vendor', 'dist', 'build')
                ):
                    skipped['folders'] += 1
                    continue
                safe.append(d)
            dirs[:] = sorted(safe)
            for name in sorted(names):
                file = Path(folder) / name
                path = file.relative_to(root).as_posix()
                info = file.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or file.resolve() != file:
                    skipped['links'] += 1
                    continue
                if accept(path, info.st_size):
                    with file.open('rb') as stream:
                        if not os.path.samestat(info, os.fstat(stream.fileno())):
                            raise ValueError('Source changed')
                        raw = stream.read(MAX_BYTES + 1)
                    if len(raw) != info.st_size or file.stat().st_mtime_ns != info.st_mtime_ns:
                        raise ValueError('Source changed')
                    yield path, raw
    else:
        if not root.is_file() or root.suffix.lower() != '.zip' or root.stat().st_size > MAX_TOTAL:
            raise ValueError('Choose a directory or a ZIP snapshot')
        try:
            with ZipFile(root) as archive:
                if len(archive.filelist) > MAX_FILES:
                    raise ValueError('Too many entries')
                for item in sorted(archive.filelist, key=lambda i: i.filename):
                    if item.is_dir():
                        continue
                    path = item.filename
                    if (
                        path.startswith('/')
                        or ':' in path
                        or '\\' in path
                        or '..' in path.split('/')
                        or item.flag_bits & 1
                        or stat.S_ISLNK(item.external_attr >> 16)
                    ):
                        raise ValueError('Unsafe archive entry')
                    if accept(path, item.file_size):
                        with archive.open(item) as stream:
                            raw = stream.read(MAX_BYTES + 1)
                        if len(raw) != item.file_size:
                            raise ValueError('Invalid entry size')
                        yield path, raw
        except BadZipFile as err:
            raise ValueError('Invalid ZIP') from err


def scan(source, pack=None, unknown=False, node='', symbol='') -> dict:
    import sqlite3
    from contextlib import closing
    from cortex.index import graph
    from cortex.index.store import category
    from cortex.universal import links, store
    from cortex.universal.registry import validate_pack

    root = Path(source).resolve(strict=True)
    rules = {}
    if pack is not None:
        validate_pack(pack)
        rules[pack['extension']] = pack
    skipped = Counter()
    digest = hashlib.sha256()
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        db.executescript(
            'PRAGMA temp_store=MEMORY; CREATE TABLE files(project,path,oid,kind,PRIMARY KEY(project,path));'
            + graph.SCHEMA
            + store.SCHEMA
        )
        for path, raw in files(root, rules, unknown, skipped):
            oid = hashlib.sha256(raw).hexdigest()
            fid = db.execute(
                'INSERT INTO files VALUES(?,?,?,?)', ('source', path, oid, category(path))
            ).lastrowid
            store.index_file(db, fid, path, raw, rules.get(suffix(path)))
        for path, oid in db.execute('SELECT path,oid FROM files ORDER BY path'):
            digest.update(path.encode() + b'\0' + oid.encode())
        p = dict(name='source', sha=digest.hexdigest())
        result: dict = dict(snapshot=p['sha'], excluded=skipped, **links.depth(db, p))
        result.pop('skipped')
        if node:
            result.update(links.facts(db, p, node=node))
        if symbol:
            result['impact'] = graph.impact(db, p, symbol)
        return result
