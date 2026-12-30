"""Exercise the first registration against real local Git objects and disposable SQLite."""

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from cortex.agents import behavior, continuity
from cortex.index.store import connect, git, project
from cortex.visualization import panel_store
from scripts.public_snapshot import approved

PACKAGE = Path(__file__).resolve().parents[1] / "extensions/cortex-enroll"


def load_worker():
    spec = importlib.util.spec_from_file_location("enroll_test", PACKAGE / "join.py")
    assert spec and spec.loader
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    return worker


class Enrollment(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve(strict=True)
        self.home = home
        self.local = home / "local"
        self.plugin = self.local / "hermes/plugins/cortex-enroll"
        self.plugin.mkdir(parents=True)
        self.config = self.plugin / "roots.json"
        shutil.copyfile(PACKAGE / "roots.example.json", self.config)
        self.db = connect(self.local / "DevSystem")
        self.addCleanup(self.db.close)
        self.worker = load_worker()
        vars(self.worker).update(
            HOME=home, LOCAL=self.local, RUNTIME=home / "dev-system", HERE=self.plugin
        )
        self.root = home / "work/alpha"
        self.create(self.root)

    def create(self, path, commit=True):
        path.mkdir(parents=True)
        self.command(path, "init", "--template=", "-q")
        if commit:
            (path / "code.py").write_text("def initial(): pass\n", encoding="utf-8")
            (path / ".env").write_text("ignored", encoding="utf-8")
            self.command(path, "add", "-f", "code.py", ".env")
            self.command(path, "commit", "-qm", "Initial")

    @staticmethod
    def command(path, *args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=path,
            check=True,
            capture_output=True,
        )

    def enter(self, path):
        worker = self.worker
        cfg = worker.rules()
        root = worker.discover(path, cfg)
        if root is None:
            return {"state": "skipped"}
        return worker.enroll(root, cfg, worker.datastore())

    def test_select_switch_and_refresh(self):
        other = self.home / "work/group/alpha"
        self.create(other)
        self.assertFalse(self.worker.known(self.root))
        inner = self.root / "src"
        inner.mkdir()
        result = self.enter(inner)
        self.assertEqual((result["project"], result["files"], result["panel"]), ("alpha", 1, "off"))
        self.assertTrue(self.worker.known(self.root))
        self.assertFalse(self.worker.known(other))
        self.assertEqual(behavior.policy(self.db, "alpha")["mode"], "guide")
        second = self.enter(other)
        self.assertRegex(second["project"], r"^alpha-[0-9a-f]{12}$")
        self.assertEqual(self.enter(self.root)["state"], "exists")
        (self.root / "code.py").write_text("def changed(): pass\n", encoding="utf-8")
        self.assertEqual(continuity.ensure(self.db, "alpha"), result["sha"])
        self.command(self.root, "commit", "-qam", "Delta")
        self.assertEqual(continuity.ensure(self.db, "alpha"), git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(project(self.db, second["project"])["sha"], second["sha"])
        self.assertEqual(
            [
                tuple(r)
                for r in self.db.execute(
                    "SELECT project,symbol FROM symbols "
                    "JOIN files ON files.rowid=symbols.fid ORDER BY project"
                )
            ],
            [("alpha", "changed"), (second["project"], "initial")],
        )

    def test_manual_choices_survive(self):
        sha = self.enter(self.root)["sha"]
        behavior.configure(self.db, "alpha", "guard", sha, cap=500, workers=0)
        old = behavior.policy(self.db, "alpha")
        self.assertEqual(self.enter(self.root)["state"], "exists")
        self.assertEqual(behavior.policy(self.db, "alpha"), old)
        continuity.configure(self.db, "alpha", "disable", sha)
        self.assertEqual(self.enter(self.root)["state"], "exists")
        self.assertIsNone(continuity.ensure(self.db, "alpha"))

    def test_refusal_and_no_parent_fallback(self):
        for path in (
            "work/archive/denied",
            "projects/group/denied",
            "elsewhere/new",
            "work/private",
        ):
            self.create(self.home / path)
            self.assertEqual(self.enter(self.home / path)["state"], "skipped", path)
        inner = self.root / "child"
        inner.mkdir()
        (inner / ".git").write_text("gitdir: ../.git", encoding="utf-8")
        self.assertEqual(self.enter(inner)["state"], "skipped")
        (self.root / ".cortex-noindex").touch()
        self.assertEqual(self.enter(self.root)["state"], "skipped")
        self.assertEqual(self.enter(self.home)["state"], "skipped")
        empty = self.home / "projects/new"
        self.create(empty, commit=False)
        self.assertEqual(self.enter(empty)["state"], "empty")
        self.command(empty, "config", "--local", "core.fsmonitor", "not-a-command")
        with self.assertRaises(ValueError):
            self.enter(empty)
        self.assertIsNone(self.db.execute("SELECT name FROM projects").fetchone())

    def test_configuration_is_local_and_explicit(self):
        self.config.unlink()
        (self.root / "roots.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.enter(self.root)["state"], "skipped")
        for bad in (".", "../work", "/tmp", "C:/outside", "a/../b", "//remote/share", ""):
            self.config.write_text(
                json.dumps({"trees": [bad], "direct": [], "exclude": [], "panel": False}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                self.worker.rules()
        self.assertTrue(approved("extensions/cortex-enroll/roots.example.json"))
        self.assertFalse(approved("extensions/cortex-enroll/roots.json"))
        self.assertFalse(approved("extensions/cortex-enroll/other.py"))

    def test_atomic_on_failure_and_retry(self):
        self.db.execute(
            "CREATE TRIGGER refuse BEFORE INSERT ON cx_policy BEGIN SELECT RAISE(ABORT,'test'); END"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.enter(self.root)
        for table in ("projects", "files", "follow_head", "cx_policy", "docs", "cx_analysis"):
            self.assertIsNone(self.db.execute("SELECT 1 FROM " + table).fetchone(), table)
        self.db.execute("DROP TRIGGER refuse")
        self.assertEqual(self.enter(self.root)["state"], "ready")

    def test_guard_rechecks_selection(self):
        from cortex.index import graph

        original = graph.update

        def changed(*args):
            (self.root / ".cortex-noindex").touch()
            return original(*args)

        with patch.object(graph, "update", side_effect=changed), self.assertRaises(ValueError):
            self.enter(self.root)
        self.assertFalse(self.worker.known(self.root))

    def test_no_directory_links(self):
        repo = self.home / "projects/sibling"
        self.create(repo)
        link = self.home / "work/linked"
        if os.name == "nt":
            import_module("_winapi").CreateJunction(str(repo), str(link))
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(repo, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.enter(link)
        self.assertFalse(self.worker.known(repo))

    def test_interleaved_registration_never_overwrites(self):
        from cortex.index import store

        original = store.index

        def interleaved(*args, **kwargs):
            original(self.db, "chosen", self.root, "HEAD")
            return original(*args, **kwargs)

        with patch.object(store, "index", side_effect=interleaved):
            self.assertEqual(self.enter(self.root)["state"], "exists")
        self.assertEqual([r[0] for r in self.db.execute("SELECT name FROM projects")], ["chosen"])
        self.assertIsNone(continuity.ensure(self.db, "chosen"))

    def test_guard_does_not_restore_removed_settings(self):
        from cortex.index import graph

        original = graph.update

        def withdrawn(*args):
            self.config.unlink(missing_ok=True)
            return original(*args)

        with patch.object(graph, "update", side_effect=withdrawn), self.assertRaises(ValueError):
            self.enter(self.root)
        self.assertFalse(self.worker.known(self.root))

    def test_panel_is_separate_and_opt_in(self):
        roaming = self.home / "roaming"
        (roaming / "Hermes").mkdir(parents=True)
        cfg = json.loads(self.config.read_text("utf8"))
        self.config.write_text(json.dumps({**cfg, "panel": True}), encoding="utf8")
        with patch.dict(os.environ, LOCALAPPDATA=str(self.local), APPDATA=str(roaming)):
            result = self.enter(self.root)
            self.assertEqual(result["panel"], "ready")
            row = panel_store.status(self.db, "alpha")
            assert row is not None
            self.assertEqual(row["sha"], result["sha"])
            self.assertTrue(
                panel_store.contents(panel_store.location(), panel_store.slot("alpha"), row["seed"])
            )
