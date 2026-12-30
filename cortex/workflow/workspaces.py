"""Local-only workspace metadata. A match is a route, never permission to write."""

import hashlib
import os
import re
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_catalog(
 ref TEXT PRIMARY KEY, root TEXT UNIQUE NOT NULL, stamp TEXT NOT NULL, kind TEXT NOT NULL,
 label TEXT NOT NULL, summary TEXT NOT NULL, sessions INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS workspace_terms(
 term TEXT NOT NULL, ref TEXT NOT NULL, PRIMARY KEY(term,ref));
CREATE TABLE IF NOT EXISTS workspace_scan(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), rules TEXT NOT NULL);
"""


def clean_words(value):
    return " ".join(re.findall(r"[a-zа-я0-9]+", value.casefold().replace("ё", "е")))


def check(ok):
    if not ok:
        raise ValueError("Проверьте папку и обновите локальный реестр проектов")


def identity(path):
    # Never resolve a candidate through a link/redirect. No files are opened here.
    if not path.is_absolute() or ".." in path.parts or str(path).startswith(("\\", "//")):
        return ""
    for node in (*reversed(path.parents), path):
        info = node.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            return ""
        if os.path.lexists(node / ".cortex-noindex"):
            return ""
    info = path.stat()
    stamp = f"{info.st_dev}:{info.st_ino}"
    meta = path / ".git"
    if os.path.lexists(meta):
        git = meta.lstat()
        if not stat.S_ISDIR(git.st_mode) or getattr(git, "st_file_attributes", 0) & 1024:
            return ""
        stamp += f":{git.st_dev}:{git.st_ino}"
    return stamp


def by_root(db, root):
    # Path equality uses the platform's normalization; SQLite NOCASE is ASCII only.
    return next(
        (
            (ref, stamp)
            for ref, folder, stamp in db.execute(
                "SELECT ref,root,stamp FROM workspace_catalog ORDER BY ref"
            )
            if Path(folder) == root
        ),
        None,
    )


def available(db, target):
    check(not any(Path(folder) == target for (folder,) in db.execute("SELECT root FROM projects")))


def record(db, root, kind, label, summary, aliases, sessions=0, *, previous=None, expected=None):
    stamp = identity(root)
    check(stamp and (expected is None or stamp == expected) and kind in ("git", "files"))
    old = previous.get(root) if previous is not None else by_root(db, root)
    if old:
        check(old[1] == stamp or (old[1].count(":") == 1 and stamp.startswith(old[1] + ":")))
    ref = old[0] if old else "ws-" + secrets.token_hex(8)
    db.execute(
        "INSERT INTO workspace_catalog VALUES(?,?,?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET root=excluded.root,"
        "stamp=excluded.stamp,kind=excluded.kind,label=excluded.label,summary=excluded.summary,sessions=excluded.sessions",
        (ref, str(root), stamp, kind, label, summary, sessions),
    )
    db.execute("DELETE FROM workspace_terms WHERE ref=?", (ref,))
    generic = {
        "project",
        "repo",
        "work",
        "app",
        "src",
        "test",
        "demo",
        "dev",
        "проект",
        "приложение",
        "игра",
    }
    terms = {clean_words(word) for word in (root.name, label, *aliases)}
    db.executemany(
        "INSERT INTO workspace_terms VALUES(?,?)",
        [(("=" + t if t in generic else t), ref) for t in sorted(terms) if 2 <= len(t) <= 96],
    )
    return ref


def enabled(db):
    return bool(
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workspace_scan'"
        ).fetchone()
        and db.execute("SELECT 1 FROM workspace_scan").fetchone()
    )


def policy_digest(db):
    """Fingerprint an opaque, operator-owned policy beside the main DB, never a path from SQL."""
    filename = next(path for _, name, path in db.execute("PRAGMA database_list") if name == "main")
    check(filename and Path(filename).is_absolute())
    settings = Path(filename).with_name("workspace-policy.json")
    try:
        info = settings.lstat()
        check(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & 1024
            and 0 < info.st_size <= 16384
            and settings.resolve(strict=True) == settings
        )
        with settings.open("rb") as stream:
            check(os.path.samestat(info, os.fstat(stream.fileno())))
            raw = stream.read(16385)
        check(len(raw) == info.st_size)
        return hashlib.sha256(raw).hexdigest()
    except (OSError, RuntimeError) as error:
        raise ValueError("Проверьте политику реестра проектов") from error


def current(db):
    try:
        row = db.execute("SELECT rules FROM workspace_scan WHERE singleton=1").fetchone()
        return bool(row and row[0] == policy_digest(db))
    except ValueError:
        return False


@dataclass(frozen=True)
class Entry:
    root: Path
    stamp: str
    label: str
    summary: str = ""
    aliases: tuple[str, ...] = ()
    sessions: int | None = None  # Omission preserves the previous count.


def replace_catalog(db, entries, *, policy):
    """Trusted Python API. Consume the complete iterable under the writer lock, never scan for roots."""
    check(not db.in_transaction)
    # Python connection context managers do nothing in autocommit mode.
    db.execute("BEGIN IMMEDIATE")
    try:
        check(policy_digest(db) == policy)
        incoming = {}
        for entry in entries:
            check(isinstance(entry, Entry) and isinstance(entry.root, Path))
            check(
                entry.root not in incoming and entry.stamp and identity(entry.root) == entry.stamp
            )
            check(entry.sessions is None or (type(entry.sessions) is int and entry.sessions >= 0))
            check(isinstance(entry.aliases, tuple))
            check(all(isinstance(alias, str) for alias in entry.aliases))
            incoming[entry.root] = entry

        previous = list(
            db.execute("SELECT root,ref,stamp,sessions FROM workspace_catalog ORDER BY ref")
        )
        # Prefer the spelling observed on disk. Drop obsolete case variants before changing
        # a UNIQUE text key, in this same transaction. Never combine unrelated identities.
        before = {}
        for raw, ref, stamp, n in previous:
            path = Path(raw)
            if path in incoming and (path not in before or raw == str(incoming[path].root)):
                before[path] = (ref, stamp, n)
        retained = {entry[0] for entry in before.values()}
        for _, ref, _, _ in previous:
            if ref not in retained:
                db.execute("DELETE FROM workspace_terms WHERE ref=?", (ref,))
                db.execute("DELETE FROM workspace_catalog WHERE ref=?", (ref,))
        for path, entry in incoming.items():
            count = (
                entry.sessions if entry.sessions is not None else before.get(path, ("", "", 0))[2]
            )
            kind = "git" if entry.stamp.count(":") == 3 else "files"
            record(
                db,
                path,
                kind,
                entry.label,
                entry.summary,
                entry.aliases,
                count,
                previous=before,
                expected=entry.stamp,
            )
        check(policy_digest(db) == policy)
        db.execute("INSERT OR REPLACE INTO workspace_scan(singleton,rules) VALUES(1,?)", (policy,))
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return len(incoming)


def enrolled(db, root, name):
    # Called inside the same transaction as the first snapshot. Never rewrite a curated entry.
    if not enabled(db) or not current(db):
        return
    row = by_root(db, root)
    if row:
        stamp = identity(root)
        check(row[1] == stamp or (row[1].count(":") == 1 and stamp.startswith(row[1] + ":")))
        db.execute("UPDATE workspace_catalog SET stamp=?,kind='git' WHERE ref=?", (stamp, row[0]))
    else:
        record(db, root, "git", root.name, "Git", [name])


def describe(db, ref):
    row = db.execute("SELECT root,stamp,kind FROM workspace_catalog WHERE ref=?", (ref,)).fetchone()
    check(row and re.fullmatch("ws-[a-f0-9]{16}", ref))
    root, stamp, kind = row
    result = {"ref": ref, "action": "check"}
    try:
        if not stamp or identity(Path(root)) != stamp:
            return result
    except (OSError, ValueError):
        return result
    projects = [
        (name, old)
        for name, folder, old in db.execute(
            "SELECT p.name,p.root,f.identity FROM projects p LEFT JOIN follow_head f ON p.name=f.project"
        )
        if Path(folder) == Path(root)
    ]
    if not projects:
        return {"ref": ref, "action": "open" if kind == "git" else "files"}
    if len(projects) == 1:
        name, old = projects[0]
        if (
            kind == "git"
            and re.fullmatch("[a-zA-Z0-9_-]{1,60}", name)
            and (not old or stamp.endswith(":" + old))
        ):
            return {"ref": ref, "action": "resume", "project": name}
    return result


def lookup(db, text=""):
    if not isinstance(text, str) or not text.strip() or len(text) > 3000:
        raise ValueError("Нужно короткое название проекта")
    if not enabled(db):
        return {"action": "unconfigured", "items": []}
    if not current(db):
        return {"action": "refresh", "items": []}
    words = " " + clean_words(text) + " "
    refs = db.execute(
        "SELECT DISTINCT ref FROM workspace_terms WHERE instr(?, ' '||term||' ')>0 OR term=? ORDER BY ref LIMIT 11",
        (words, "=" + words.strip()),
    ).fetchall()
    items = [describe(db, r[0]) for r in refs[:10]]
    action = "none" if not items else "ask" if len(items) > 1 else items[0]["action"]
    return {"action": action, "items": items, "more": len(refs) > 10}


def unique(db, key, text):
    # Unknown or stale matches must be resolved explicitly, not treated as an empty result.
    if not enabled(db):
        return
    check(current(db))
    occupied = any(
        clean_words(Path(path).name) == clean_words(key)
        for (path,) in db.execute("SELECT root FROM workspace_catalog")
    )
    if occupied or lookup(db, key)["items"] or lookup(db, text)["items"]:
        raise ValueError(
            "Есть совпадение в локальном реестре. Уточните проект через workspace_lookup до создания."
        )
