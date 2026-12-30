"""Local, opt-in first registration. Never import code or settings from the workspace."""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path, PureWindowsPath

HERE = Path(__file__).resolve().parent
HOME = Path.home()
RUNTIME = HOME / "dev-system"
LOCAL = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData/Local"))
SKIP = re.compile(
    r"(?i)node_modules|__pycache__|vendor|build|dist|target|venv|cache|tmp|temp|archives?|"
    r"backups?|onedrive.*|appdata|downloads|desktop|documents|secrets?|credentials?|private|vault|ssh|keys?"
)
PRIVATE = re.compile(r"(?i)secret|credent|vault|password|token|api[_-]?key|private|finance|bank")


def require(ok):
    if not ok:
        raise ValueError("Not a trusted local project")


def plain(path):
    attrs = getattr(path.lstat(), "st_file_attributes", 0)
    return not path.is_symlink() and not (attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def chain(path):
    """Reject links and junctions component by component before following a path."""
    require(path.is_absolute() and path.is_relative_to(HOME) and ".." not in path.parts)
    require(not str(HOME).startswith(("\\", "//")) and HOME.resolve(strict=True) == HOME)
    cursor = HOME
    for part in path.relative_to(HOME).parts:
        require(":" not in part and not part.endswith((" ", ".")))
        cursor /= part
        require(plain(cursor))
    require(path.resolve(strict=True) == path)
    return path


def regular(path):
    info = chain(path).stat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return path


def engine():
    return chain(RUNTIME / ".venv/Scripts/python.exe")


def datastore():
    return regular(LOCAL / "DevSystem/local.db")


def rules():
    path = HERE / "roots.json"
    if not os.path.lexists(path):
        return None
    require(regular(path).stat().st_size <= 16384)
    data = json.loads(path.read_text("utf-8-sig"))
    require(type(data) is dict and set(data) == {"trees", "direct", "exclude", "panel"})
    require(type(data["panel"]) is bool)
    for key in ("trees", "direct", "exclude"):
        require(type(data[key]) is list)
        paths = []
        for entry in data[key]:
            require(type(entry) is str and entry and entry == entry.strip())
            require(not PureWindowsPath(entry).anchor and "\\" not in entry and ":" not in entry)
            require(
                all(
                    p not in ("", ".", "..") and not p.endswith((" ", "."))
                    for p in entry.split("/")
                )
            )
            paths.append(HOME / entry)
        data[key] = paths
    return data


def discover(cwd, config):
    # The session directory is the only signal. Never search siblings or parse prompts.
    if not config or not cwd or str(cwd).startswith(("\\", "//")):
        return None
    cur = Path(cwd)
    if not cur.is_absolute() or cur == HOME or not cur.is_relative_to(HOME):
        return None
    if any(p.startswith(".") or SKIP.fullmatch(p) for p in cur.relative_to(HOME).parts):
        return None
    if any(cur.is_relative_to(p) for p in [*config["exclude"], RUNTIME, LOCAL, HERE]):
        return None
    parents = config["trees"] + config["direct"]
    if not any(cur.is_relative_to(p) and cur != p for p in parents) or not chain(cur).is_dir():
        return None
    for root in (cur, *cur.parents):
        if root == HOME or root in parents or os.path.lexists(root / ".cortex-noindex"):
            return None
        meta = root / ".git"
        if not os.path.lexists(meta):
            continue
        # Never fall through a worktree/submodule or a denied inner repo to a parent.
        if not plain(meta) or not meta.is_dir() or PRIVATE.search(root.name):
            return None
        if root.parent in config["direct"] or any(root.is_relative_to(p) for p in config["trees"]):
            return root
        return None
    return None


def registered(db, root):
    return any(Path(p) == root for (p,) in db.execute("SELECT root FROM projects"))


def known(root):
    with closing(sqlite3.connect(datastore().as_uri() + "?mode=ro", uri=True, timeout=0.4)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        return registered(db, root)


def panel_available(db):
    from cortex.visualization import panel_store

    if not os.environ.get("APPDATA") or not panel_store.installed(db):
        return False
    try:
        panel_store.location()
    except (ValueError, RuntimeError, OSError):
        return False
    return True


def safe_git(root):
    folder = chain(root / ".git")
    for sub in ("objects", "refs", "objects/info", "info"):
        if os.path.lexists(folder / sub):
            require(chain(folder / sub).is_dir())
    regular(folder / "HEAD")
    for sub in (
        "commondir",
        "config.worktree",
        "objects/info/alternates",
        "objects/info/http-alternates",
        "info/grafts",
    ):
        require(not os.path.lexists(folder / sub))
    source = regular(folder / "config")
    require(source.stat().st_size <= 262144)
    raw = source.read_bytes()
    # Decode keys with Git, without processing include directives. Use an allowlist, not a command blacklist.
    names = (
        subprocess.check_output(
            [
                "git",
                "--no-pager",
                "config",
                "--file",
                "-",
                "--no-includes",
                "--name-only",
                "--null",
                "--list",
            ],
            input=raw,
            timeout=4,
            stderr=subprocess.DEVNULL,
        )
        .decode()
        .lower()
        .split("\0")
    )
    for name in filter(None, names):
        require(
            re.fullmatch(
                r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|autocrlf|"
                r"precomposeunicode|eol|safecrlf|longpaths|protectntfs|protecthfs)|user\.(name|email)|"
                r"remote\..+\.(url|fetch|pushurl|tagopt)|branch\..+\.(remote|merge|rebase|pushremote)|"
                r"extensions\.objectformat|credential\..+\.username|pull\.rebase|push\.default",
                name,
            )
        )
    return hashlib.sha256(raw).digest()


def defaults(db, root, name, stamp, panel):
    # Match the exact path spelling persisted by the indexer, even for an upper-case alias.
    from cortex.index.store import project
    from cortex.workflow.workspaces import enrolled

    indexed = project(db, name)["root"]
    require(Path(indexed) == root)
    root = Path(indexed)
    enrolled(db, root, name)
    # INSERT only. All three rows and the entire snapshot commit or roll back together.
    db.execute(
        "INSERT INTO follow_head(project,root,identity) VALUES(?,?,?)",
        (name, str(root), stamp),
    )
    db.execute(
        "INSERT INTO cx_policy(project,mode,cap,workers,task,epoch) VALUES(?,?,?,?,?,?)",
        (name, "guide", 30000, 1, "", secrets.token_hex(10)),
    )
    if panel:
        db.execute("INSERT INTO desktop_panels(project,focus) VALUES(?,?)", (name, ""))


def enroll(root, config, file):
    from cortex.agents import continuity
    from cortex.index.store import git, index
    from cortex.visualization import panel_store

    with closing(sqlite3.connect(file.as_uri() + "?mode=rw", uri=True, timeout=8)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        if registered(db, root):
            return {"state": "exists"}
        # Directory names can contain customer data. Only the local registry needs the path.
        name = "repo-" + secrets.token_hex(8)
        stamp = continuity.identity(str(root))
        mark = safe_git(root)
        require(Path(git(root, "rev-parse", "--show-toplevel")) == root)
        if git(root, "rev-parse", "--show-superproject-working-tree"):
            return {"state": "skipped"}
        try:
            sha = git(root, "rev-parse", "--verify", "HEAD^{commit}")
        except subprocess.CalledProcessError:
            return {"state": "empty"}
        require(re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", sha))
        panel = config["panel"] and panel_available(db)

        def fresh():
            # Called twice under the indexer's BEGIN IMMEDIATE; race losers never change a policy.
            require(not registered(db, root))
            require(not git(root, "rev-parse", "--show-superproject-working-tree"))
            require(config == rules() and discover(root, config) == root and file == datastore())
            require(stamp == continuity.identity(str(root)) and mark == safe_git(root))
            require(git(root, "rev-parse", "--verify", "HEAD") == sha)

        try:
            result = index(
                db,
                name,
                root,
                sha,
                guard=fresh,
                initialize=lambda: defaults(db, root, name, stamp, panel),
            )
        except ValueError:
            if registered(db, root):
                return {"state": "exists"}
            raise
        state = "unavailable" if config["panel"] else "off"
        if panel:
            state = "pending"
            try:
                if panel_store.build(db, name, True):
                    state = "ready"
            except (ValueError, RuntimeError, sqlite3.Error, OSError, subprocess.SubprocessError):
                pass  # The regular dev-system hook retries the optional projection.
        return {
            "state": "ready",
            "project": name,
            "sha": sha,
            "panel": state,
            "files": result["files"],
        }


def run(cwd):
    config = rules()
    root = discover(cwd, config)
    if root is None:
        return {"state": "skipped"}
    if known(root):
        return {"state": "exists"}
    require(sys.flags.isolated and Path(sys.executable) == engine() and Path.cwd() == RUNTIME)
    sys.path.insert(0, str(RUNTIME))
    return enroll(root, config, datastore())


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2)
        print(json.dumps(run(sys.argv[1])))
    except (
        ValueError,
        TypeError,
        RuntimeError,
        ImportError,
        OSError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ):
        sys.exit(1)
