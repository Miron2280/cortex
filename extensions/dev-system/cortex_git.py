"""Только локальные метаданные. Не запускаем Git, фильтры, хуки или fsmonitor."""
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import time

from cortex.index import store

OID = re.compile(r'[a-f0-9]{40}(?:[a-f0-9]{24})?')
REF = re.compile(r'refs/heads/([\w.-]+(?:/[\w.-]+){0,7})')
UNAVAILABLE = (ValueError, OSError, struct.error, OverflowError)


def require(ok):
    if not ok:
        raise ValueError('unsupported')


def reserved(part):
    return os.path.isreserved(part) if os.name == 'nt' else False


def checked(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400)
    return info


def local(root):
    # Не разрешаем UNC, устройства, ADS, переходы по ссылкам и junction.
    require(isinstance(root, str) and not root.startswith(('\\', '//')))
    path = Path(root)
    require(path.is_absolute() and path.parent != path and '..' not in path.parts)
    if os.name == 'nt':
        import ctypes
        require(re.fullmatch('[a-zA-Z]:', path.drive) and not os.path.isreserved(root))
        require(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 3)  # фиксированный диск
    for folder in (*reversed(path.parents), path, path / '.git'):
        require(stat.S_ISDIR(checked(folder).st_mode))
    return path


def metadata(folder, key, limit):
    parts = key.split('/')
    for part in parts:
        require(part and not part.endswith('.') and not reserved(part))
    for part in parts[:-1]:
        folder /= part
        require(stat.S_ISDIR(checked(folder).st_mode))
    folder /= parts[-1]
    info = checked(folder)
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit)
    with folder.open('rb') as stream:
        data = stream.read(limit + 1)
    require(len(data) == info.st_size)
    return data


def head(folder):
    ref = metadata(folder, 'HEAD', 512).decode().rstrip('\r\n')
    if OID.fullmatch(ref):
        return ref, None
    require(ref.startswith('ref: '))
    key = ref[5:]
    match = REF.fullmatch(key)
    if not match or '..' in key or '/.' in key or key.endswith('.lock'):
        raise ValueError('unsupported')
    try:
        sha = metadata(folder, key, 100).decode().rstrip('\r\n')
    except FileNotFoundError:
        packed = metadata(folder, 'packed-refs', 2_000_000)
        sha, = [line.split(b' ')[0].decode() for line in packed.splitlines()
                if line.partition(b' ')[2] == key.encode()]
    require(OID.fullmatch(sha))
    return sha, match[1]


def entries(data, width):
    # DIRC v2/v3: не угадываем состав split/sparse или сжатого индекса.
    magic, version, count = struct.unpack_from('>4sII', data)
    require(magic == b'DIRC' and version in (2, 3) and count <= 30000)
    digest = hashlib.sha1 if width == 20 else hashlib.sha256
    require(digest(data[:-width]).digest() == data[-width:])
    pos = 12
    result = {}
    for _ in range(count):
        sec, ns, _, _, mode, _, _, size = struct.unpack_from('>8I', data, pos + 8)
        flagpos = pos + 40 + width
        flags, = struct.unpack_from('>H', data, flagpos)
        require(not flags & 0xc000 and stat.S_ISREG(mode))
        start = flagpos + 2
        end = data.index(b'\0', start, start + 1025)
        name = data[start:end].decode()
        require(name not in result and name and '\\' not in name and ':' not in name and
                all(p and p not in ('.', '..') and p.lower() != '.git' and not reserved(p)
                    for p in name.split('/')))
        result[name] = (data[pos+40:flagpos].hex(), size, sec * 10**9 + ns, mode, flags & 0x3000)
        pos += ((end - pos + 8) // 8) * 8
    while pos < len(data) - width:
        tag, length = struct.unpack_from('>4sI', data, pos)
        require(65 <= tag[0] <= 90)  # опциональные расширения
        pos += 8 + length
    require(pos == len(data) - width)
    return result


def eligible(name):
    return len(name) <= 300 and name.rsplit('.', 1)[-1] in store.EXT and not store.PRIVATE.search(name)


def new_files(root, dirs, index, until):
    extra = set()
    # Новые файлы в известных каталогах — отдельный сигнал, без интерпретации .gitignore.
    budget = 40000
    for folder in dirs:
        with os.scandir(folder) as listing:
            for item in listing:
                budget -= 1
                require(budget >= 0 and time.monotonic() < until)
                if item.name.startswith('.') or not item.is_file(follow_symlinks=False):
                    continue
                name = (folder / item.name).relative_to(root).as_posix()
                if name not in index and eligible(name):
                    extra.add(name)
    return extra


def changes(root, index, files):
    # Сравниваем только stat, не открываем рабочие файлы. Невозможно доказать чистоту.
    until = time.monotonic() + 1.2
    changed, missing = set(), set()
    dirs = {root}
    for name, (_, size, stamp, mode, conflict) in index.items():
        require(time.monotonic() < until)
        path = root / name
        try:
            if path.parent not in dirs:
                for part in reversed(path.parents):
                    if part.is_relative_to(root) and part not in dirs:
                        require(stat.S_ISDIR(checked(part).st_mode))
                        dirs.add(part)
            info = checked(path)
        except FileNotFoundError:
            missing.add(name)
            continue
        require(stat.S_ISREG(info.st_mode))
        if (conflict or size != info.st_size or stamp != info.st_mtime_ns or
                (os.name != 'nt' and (mode ^ info.st_mode) & 0o100)):
            changed.add(name)
    extra = new_files(root, dirs, index, until)
    diff = {name for name, oid in files.items() if name not in index or index[name][0] != oid}
    added = {n for n, (_, size, *_) in index.items() if n not in files and eligible(n) and size <= 600000}
    touched = changed | missing | diff | added | extra
    kinds = {key: 0 for key in ('code', 'docs', 'test', 'other')}
    for name in touched:
        kinds[store.category(name) if eligible(name) else 'other'] += 1
    return dict(modified=len(changed), missing=len(missing), outside=len(extra),
                delta=len(diff), added=len(added), total=len(touched), kinds=kinds)


def inspect(db, project, public) -> dict:
    result: dict = dict(state='unavailable', head=None, branch=None, detached=False, changes=None)
    try:
        root = local(project['root'])
        folder = root / '.git'
        sha, branch = head(folder)
        visible = branch and len(branch) <= 60 and all(public(part) for part in branch.split('/'))
        result.update(head=sha[:10], detached=branch is None, branch=branch if visible else None)
        if not isinstance(project['sha'], str) or not OID.fullmatch(project['sha']):
            return result
        result['state'] = 'unknown' if sha == project['sha'] else 'different_head'
        before = checked(folder / 'index')
        data = metadata(folder, 'index', 8_000_000)
        index = entries(data, len(sha) // 2)
        files = dict(db.execute('SELECT path,oid FROM files WHERE project=?', (project['name'],)))
        delta = changes(root, index, files)
        after = checked(folder / 'index')
        if (sha, branch) != head(folder) or before.st_ino != after.st_ino or before.st_mtime_ns != after.st_mtime_ns:
            return dict(state='unavailable', head=None, branch=None, detached=False, changes=None)
        result['changes'] = delta
        if sha == project['sha']:
            result['state'] = 'dirty' if delta['total'] else 'matches'
    except UNAVAILABLE:
        pass
    return result
