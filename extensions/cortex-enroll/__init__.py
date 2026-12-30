"""First-turn adapter. No chat text, session IDs, credentials or user PATH go to the worker."""

import json
import os
import sqlite3
import subprocess
import threading
from importlib import import_module
from pathlib import Path

from .join import HERE, LOCAL, RUNTIME, chain, discover, engine, known, regular, rules


def start(root):
    # Match the existing Windows Desktop adapter, never resolve executables from the selected project.
    python = engine()
    entry = regular(HERE / "join.py")
    system = Path(os.environ["SystemRoot"]) / "System32"
    programs = Path(os.environ["ProgramFiles"])
    options = (LOCAL / "Programs/Git/cmd", programs / "Git/cmd")
    git = next((p for p in options if (p / "git.exe").is_file()), None)
    if not git or not system.is_absolute() or not programs.is_absolute():
        raise ValueError("Missing standard Windows tools")
    if git == options[0]:
        chain(git / "git.exe")
    scratch = LOCAL / "hermes/cache/scratch"
    safe = {
        k: os.environ[k]
        for k in ("SystemRoot", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH")
        if k in os.environ
    }
    safe.update(
        TEMP=str(scratch),
        TMP=str(scratch),
        TMPDIR=str(scratch),
        PATH=os.pathsep.join(map(str, (git, system, programs / "nodejs"))),
    )
    return subprocess.Popen(
        [str(python), "-IB", "-X", "utf8", str(entry), str(root)],
        cwd=RUNTIME,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env=safe,
    )


def home_hint(message):
    """Only compare terms locally. Never send text, paths or untrusted labels to a worker."""
    import hashlib
    import re
    from contextlib import closing

    from .join import datastore

    if not isinstance(message, str) or not message.strip() or len(message) > 3000:
        return None
    words = " " + " ".join(re.findall(r"[a-zа-я0-9]+", message.casefold().replace("ё", "е"))) + " "
    with closing(sqlite3.connect(datastore().as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workspace_scan'"
        ).fetchone():
            return None
        scan = db.execute("SELECT rules FROM workspace_scan").fetchone()
        if not scan:
            return None
        if scan[0] != hashlib.sha256(regular(HERE / "roots.json").read_bytes()).hexdigest():
            return {
                "context": "Cortex: изменились доверенные папки. До выбора проекта обнови локальный реестр."
            }
        refs = db.execute(
            "SELECT DISTINCT ref FROM workspace_terms WHERE instr(?, ' '||term||' ')>0 OR term=? ORDER BY ref LIMIT 2",
            (words, "=" + words.strip()),
        ).fetchall()
        if not refs:
            if re.search(r"\b(создай|создадим|начнем|сделаем|разработай|create|start)\b", words):
                return {
                    "context": "Cortex: сначала refresh и workspace_lookup, затем portfolio и preview. Без подтверждения blueprint не создавай репозиторий."
                }
            return None
        if len(refs) > 1:
            return {
                "context": "Cortex: несколько проектов. Проверь workbench workspace_lookup по названию и уточни выбор. Не переключайся и не создавай копию."
            }
        ref = refs[0][0]
        if not re.fullmatch("ws-[a-f0-9]{16}", ref):
            return None
        return {
            "context": "Cortex: совпадение "
            + ref
            + ". Проверь workbench workspace_lookup по названию и локальный library.py show по ref. Если проект подтверждён, продолжай в существующей папке. Не создавай копию или Git в старой папке."
        }


def register(ctx):
    get_hermes_home = import_module("hermes_constants").get_hermes_home

    default_profile = (
        os.name == "nt"
        and LOCAL.is_absolute()
        and Path(get_hermes_home()).resolve() == LOCAL / "hermes"
        and HERE == LOCAL / "hermes/plugins/cortex-enroll"
    )
    running = set()
    lock = threading.Lock()

    def before(*, platform="", parent_session_id="", session_id="", turn_id="", **_):
        if not default_profile:
            return None
        if platform == "local":
            platform = ctx.session_surface()
        if (
            platform not in ("desktop", "cli")
            or parent_session_id
            or not session_id
            or not turn_id
            or ctx.turn_origin()
            or ctx.fork_origin()
            or ctx.in_delegated_child()
        ):
            return None
        try:
            cwd = ctx.session_cwd()
            config = rules()
            if config and cwd and Path(cwd) == Path.home():
                return home_hint(_.get("user_message"))
            root = discover(cwd, config)
            if not root or known(root):
                return None  # dev-system owns all registered projects, including opt-outs
            with lock:
                if root in running:
                    return {
                        "context": "Cortex: идёт первичная индексация. Проверь workbench health и HEAD."
                    }
                proc = start(root)
                running.add(root)
            done = threading.Event()
            result = {}

            def finish():
                try:
                    try:
                        msg = proc.communicate(timeout=240)[0]
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.communicate()
                        return
                    if proc.returncode == 0:
                        result.update(json.loads(msg))
                except (ValueError, OSError):
                    pass
                finally:
                    with lock:
                        running.discard(root)
                    done.set()

            threading.Thread(target=finish, daemon=True).start()
            if not done.wait(timeout=4):
                return {
                    "context": "Cortex: начата первичная индексация. Проверь workbench health и HEAD до использования."
                }
            if result.get("state") == "empty":
                return {
                    "context": "Cortex: нет доступного коммита HEAD. Не создавай коммит для индекса."
                }
            if result.get("state") in ("exists", "skipped"):
                return None
            if result.get("state") == "ready":
                text = (
                    "Cortex: новый проект "
                    + result["project"]
                    + ", HEAD "
                    + result["sha"][:10]
                    + ". Сверь workbench health и незакоммиченные правки."
                )
                if result["panel"] == "pending":
                    text += " Панель пока не готова."
                elif result["panel"] == "unavailable":
                    text += " Desktop недоступен. Панель не включена."
                return {"context": text}
        except (
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            subprocess.SubprocessError,
            sqlite3.Error,
        ):
            pass
        return {"context": "Cortex: подключение не подтверждено. Проверь workbench health и Git."}

    ctx.register_hook("pre_llm_call", before)
