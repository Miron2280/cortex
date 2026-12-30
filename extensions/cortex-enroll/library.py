"""Explicit, profile-local inventory. Do not copy chats, parse commands or execute project code."""

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

MARKERS = {
    "pyproject.toml": "Python",
    "requirements.txt": "Python",
    "main.py": "Python",
    "package.json": "JS/TS",
    "project.godot": "Godot",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "pom.xml": "Java",
    "CMakeLists.txt": "C++",
    "index.html": "HTML",
    "pubspec.yaml": "Dart",
    "build.gradle": "Gradle",
    "composer.json": "PHP",
    "README.md": "README",
    "docker-compose.yml": "Compose",
    "compose.yaml": "Compose",
}


def metadata(plugin):
    file = plugin.HERE / "library.local.json"
    if not os.path.lexists(file):
        return {}
    plugin.require(plugin.regular(file).stat().st_size <= 262144)
    data = json.loads(file.read_text("utf-8-sig"))
    plugin.require(type(data) is dict)
    result = {}
    for key, item in data.items():
        plugin.require(
            key
            and "\\" not in key
            and ":" not in key
            and all(x not in ("", ".", "..") for x in key.split("/"))
        )
        plugin.require(type(item) is dict and set(item) == {"label", "summary", "aliases"})
        if (
            not isinstance(item, dict)
            or not isinstance(item["aliases"], list)
            or len(item["aliases"]) > 32
        ):
            raise ValueError("Invalid local aliases")
        plugin.require(
            all(
                type(s) is str and s.isprintable() and 0 < len(s.strip()) <= 180
                for s in [item["label"], item["summary"], *item["aliases"]]
            )
        )
        result[plugin.HOME / key] = item
    return result


def history(plugin):
    """Use stored folder metadata and structured path arguments, never message text or shell input."""
    profile = plugin.HERE.parents[1]
    found = {}
    file = profile / "state.db"
    if os.path.lexists(file):
        with closing(sqlite3.connect(plugin.regular(file).as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            scope = """WITH selected AS (SELECT id,cwd,git_repo_root FROM sessions
                      WHERE source IN ('gui','local','desktop','cli','tui')
                      AND coalesce(profile_name,'default') IN ('','default') AND coalesce(hidden,0)=0) """
            for sid, cwd, root in db.execute(scope + "SELECT * FROM selected"):
                for path in (cwd, root):
                    if path:
                        found.setdefault(path, set()).add(sid)
            sql = (
                scope
                + """SELECT DISTINCT s.id,
                 CASE json_extract(t.value,'$.function.name')
                 WHEN 'terminal' THEN json_extract(t.value,'$.function.arguments') ->> '$.workdir'
                 ELSE json_extract(t.value,'$.function.arguments') ->> '$.path' END
                 FROM selected s JOIN messages m ON m.session_id=s.id,
                 json_each(CASE WHEN json_valid(m.tool_calls) THEN m.tool_calls ELSE '[]' END) t
                 WHERE m.role='assistant' AND t.type='object'
                 AND json_extract(t.value,'$.function.name') IN ('terminal','read_file','write_file','patch','search_files','desktop_project')
                 AND json_valid(json_extract(t.value,'$.function.arguments'))"""
            )
            for sid, path in db.execute(sql):
                if isinstance(path, str) and 1 <= len(path) <= 1024:
                    found.setdefault(path, set()).add(sid)
    # Paths from history only annotate candidates already found on disk. Never walk one.
    return found


def candidates(plugin, config, known=()):
    home = plugin.HOME
    blocked = [*config["exclude"], plugin.HERE, plugin.LOCAL]
    if plugin.RUNTIME not in known:
        blocked.append(plugin.RUNTIME)

    def allowed(path):
        return (
            path != home
            and path.is_relative_to(home)
            and not any(path.is_relative_to(x) for x in blocked)
            and not any(
                part.startswith(".")
                or plugin.SKIP.fullmatch(part)
                or plugin.PRIVATE.search(part)
                or not part.isprintable()
                or ":" in part
                or part.endswith((" ", "."))
                for part in path.relative_to(home).parts
            )
        )

    parents = set(config["trees"] + config["direct"])
    todo = []
    for base in parents:
        if base != home:
            if not allowed(base):
                continue
            cursor = home
            for segment in base.relative_to(home).parts:
                cursor /= segment
                if (
                    not os.path.lexists(cursor)
                    or not plugin.plain(cursor)
                    or not cursor.is_dir()
                    or os.path.lexists(cursor / ".git")
                    or os.path.lexists(cursor / ".cortex-noindex")
                ):
                    break
            else:
                todo.append((base, base in config["trees"]))
        else:
            plugin.require(home not in config["trees"])
            todo.append((home, False))
    seen = set()
    while todo:
        base, deep = todo.pop()
        for path in plugin.chain(base).iterdir():
            if (
                path in seen
                or path in parents
                or not allowed(path)
                or not plugin.plain(path)
                or not path.is_dir()
            ):
                continue
            seen.add(path)
            plugin.require(len(seen) <= 15000)
            if os.path.lexists(path / ".cortex-noindex"):
                continue
            git = path / ".git"
            repo = os.path.lexists(git)
            if repo and (
                not plugin.plain(git)
                or not git.is_dir()
                or not (git / "HEAD").is_file()
                or not plugin.plain(git / "HEAD")
            ):
                continue  # Worktrees, redirects and broken repositories are not independent projects.
            marks = {
                kind
                for key, kind in MARKERS.items()
                if os.path.lexists(path / key)
                and plugin.plain(path / key)
                and (path / key).is_file()
            }
            if repo or marks:
                yield path, "git" if repo else "files", ", ".join(sorted(marks)) or "Git"
            if deep and not repo:
                todo.append((path, True))


def allowed_history(plugin, config, owner, path):
    if any(path.is_relative_to(blocked) for blocked in config["exclude"]):
        return False
    current = owner
    for part in path.relative_to(owner).parts:
        if (
            part.startswith(".")
            or plugin.PRIVATE.search(part)
            or plugin.SKIP.fullmatch(part)
            or not part.isprintable()
            or ":" in part
            or part.endswith((" ", "."))
        ):
            return False
        current /= part
        if not os.path.lexists(current):
            continue
        if not plugin.plain(current):
            return False
        if current.is_dir() and any(
            os.path.lexists(current / name) for name in (".git", ".cortex-noindex")
        ):
            return False
    return True


def fingerprint(plugin):
    return hashlib.sha256(plugin.regular(plugin.HERE / "roots.json").read_bytes()).hexdigest()


def refresh(db, plugin, *, sessions=False):
    from cortex.workflow import workspaces as store

    digest = fingerprint(plugin)
    cfg = plugin.rules()
    details = metadata(plugin)
    paths = history(plugin) if sessions else {}
    with db:
        db.execute("BEGIN IMMEDIATE")
        known = {
            Path(folder): name for name, folder in db.execute("SELECT name,root FROM projects")
        }
        folders = {
            path: (kind, summary, store.identity(path))
            for path, kind, summary in candidates(plugin, cfg, known)
        }
        counts = {path: set() for path in folders}
        if sessions:
            for raw, sids in paths.items():
                path = Path(raw)
                if (
                    not path.is_absolute()
                    or ".." in path.parts
                    or not path.is_relative_to(plugin.HOME)
                ):
                    continue
                for owner in (path, *path.parents):
                    if owner in counts:
                        if allowed_history(plugin, cfg, owner, path):
                            counts[owner].update(sids)
                        break
        plugin.require(fingerprint(plugin) == digest and metadata(plugin) == details)
        previous = list(
            db.execute("SELECT root,ref,stamp,sessions FROM workspace_catalog ORDER BY ref")
        )
        # Prefer the spelling observed on disk. Remove obsolete case variants before changing
        # a UNIQUE text key, in this same transaction. Never combine unrelated identities.
        spelling = {path: str(path) for path in folders}
        before = {}
        for raw, ref, stamp, n in previous:
            path = Path(raw)
            if path in folders and (path not in before or raw == spelling[path]):
                before[path] = (ref, stamp, n)
        retained = {entry[0] for entry in before.values()}
        for _, ref, _, _ in previous:
            if ref not in retained:
                db.execute("DELETE FROM workspace_terms WHERE ref=?", (ref,))
                db.execute("DELETE FROM workspace_catalog WHERE ref=?", (ref,))
        for path, (kind, description, stamp) in folders.items():
            plugin.require(stamp and store.identity(path) == stamp)
            info = details.get(path, {})
            n = len(counts[path]) if sessions else before.get(path, ("", "", 0))[2]
            aliases = list(info.get("aliases", []))
            if path in known:
                aliases.append(known[path])
            store.record(
                db,
                path,
                kind,
                info.get("label", path.name),
                info.get("summary", description),
                aliases,
                n,
                previous=before,
            )
        db.execute("INSERT OR REPLACE INTO workspace_scan VALUES(1,?)", (digest,))
    return {
        "total": len(folders),
        "registered": len(folders.keys() & known.keys()),
        "files": sum(k == "files" for k, _, _ in folders.values()),
        "from_sessions": sum(bool(x) for x in counts.values()) if sessions else None,
        "unused_labels": len(details.keys() - folders.keys()),
    }


def show(db, plugin, ref=None):
    from cortex.workflow import workspaces as store

    row = db.execute("SELECT rules FROM workspace_scan").fetchone()
    plugin.require(row and row[0] == fingerprint(plugin))
    result = []
    for name, path, label, summary, n in db.execute(
        "SELECT ref,root,label,summary,sessions FROM workspace_catalog ORDER BY root"
    ):
        if ref is None or ref == name:
            result.append(
                dict(
                    **store.describe(db, name), root=path, label=label, summary=summary, sessions=n
                )
            )
    plugin.require(not ref or len(result) == 1)
    return result


def create(db, plugin, key, approval):
    """The only creating command. The existing blueprint and its approval remain mandatory."""
    from cortex.agents.continuity import identity
    from cortex.release.bootstrap import materialize
    from cortex.visualization import panel_store
    from cortex.workflow import products, workspaces

    products.validate_id(key)
    plan = products.idea(db, key)
    plugin.require(plan["state"] == "ready" and plan["fingerprint"] == approval)
    cfg = plugin.rules()
    parent = plugin.HOME / "projects"
    target = parent / key
    plugin.require(parent in cfg["trees"] or parent in cfg["direct"])
    plugin.require(target not in cfg["trees"] + cfg["direct"] and target != plugin.RUNTIME)
    workspaces.available(db, target)
    plugin.require(not any(target.is_relative_to(p) for p in cfg["exclude"]))
    plugin.require(not plugin.SKIP.fullmatch(key) and not plugin.PRIVATE.search(key))
    if os.path.lexists(parent):
        plugin.require(plugin.chain(parent).is_dir())
    plugin.require(not os.path.lexists(target) and not os.path.lexists(parent / ".cortex-noindex"))
    plugin.require(not any(os.path.lexists(d / ".git") for d in [parent, *parent.parents]))
    refresh(db, plugin)
    workspaces.unique(db, key, plan["body"]["idea"])
    panel = cfg["panel"] and plugin.panel_available(db)
    parent.mkdir(exist_ok=True)
    plugin.chain(parent)

    def activate(connection, root, name):
        plugin.require(cfg == plugin.rules() and plugin.discover(root, cfg) == root)
        plugin.defaults(connection, root, name, identity(str(root)), panel)

    result = materialize(plugin.datastore().parent, "", key, approval, parent, activate=activate)
    result["panel"] = "unavailable" if cfg["panel"] else "off"
    if panel:
        result["panel"] = "pending"
        try:
            if panel_store.build(db, key, True):
                result["panel"] = "ready"
        except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError):
            pass
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("refresh").add_argument("--sessions", action="store_true")
    commands.add_parser("list")
    commands.add_parser("show").add_argument("ref")
    new = commands.add_parser("new")
    new.add_argument("key")
    new.add_argument("approval")
    args = parser.parse_args()
    if (
        not sys.flags.isolated
        or Path(__file__).resolve().parent
        != Path(os.environ["LOCALAPPDATA"]) / "hermes/plugins/cortex-enroll"
    ):
        parser.error("Use the installed plugin and isolated interpreter")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import join

    join.require(
        Path(sys.executable) == join.engine() and Path.cwd() == join.RUNTIME and join.rules()
    )
    file = join.datastore()
    sys.path.insert(0, str(join.RUNTIME))
    from cortex.index.store import connect

    if args.operation in ("refresh", "new"):
        with closing(connect(file.parent)) as db:
            if args.operation == "new":
                result = create(db, join, args.key, args.approval)
            else:
                result = refresh(db, join, sessions=args.sessions)
    else:
        with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            result = show(db, join, getattr(args, "ref", None))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
