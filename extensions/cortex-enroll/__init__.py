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
            root = discover(ctx.session_cwd(), rules())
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
