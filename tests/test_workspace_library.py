"""Exercise local discovery, ambiguous routing and explicit creation without touching a real profile."""

import importlib.util
import json
import os
import runpy
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cortex.agents import behavior, continuity
from cortex.index.store import connect, git
from cortex.navigator import call
from cortex.release.bootstrap import materialize
from scripts.public_snapshot import approved
from tests import test_enrollment as enrollment
from tests.test_greenfield import ANSWERS


class Library(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve(strict=True)
        self.local = self.home / "local"
        self.plugin = self.local / "hermes/plugins/cortex-enroll"
        self.plugin.mkdir(parents=True)
        self.config = self.plugin / "roots.json"
        shutil.copyfile(enrollment.PACKAGE / "roots.example.json", self.config)
        self.db = connect(self.local / "DevSystem")
        self.addCleanup(self.db.close)
        self.lib = SimpleNamespace(**runpy.run_path(str(enrollment.PACKAGE / "library.py")))
        self.w = enrollment.load_worker()
        vars(self.w).update(
            HOME=self.home, LOCAL=self.local, RUNTIME=self.home / "dev-system", HERE=self.plugin
        )
        self.root = self.home / "work/beacon"
        self.command = enrollment.Enrollment.command
        enrollment.Enrollment().create(self.root)
        self.labels = self.plugin / "library.local.json"
        self.labels.write_text(
            json.dumps(
                {
                    "work/beacon": {
                        "label": "Lantern",
                        "summary": "Local notebook",
                        "aliases": ["маячок", "маячка"],
                    }
                }
            ),
            encoding="utf8",
        )

    def op(self, key, **kwargs):
        return call(self.db, "workbench", "", operation=key, params=kwargs)

    def scan(self, sessions=False):
        return self.lib.refresh(self.db, self.w, sessions=sessions)

    def find(self, text):
        return self.op("workspace_lookup", text=text)

    def test_scoped_inventory_reuse_and_ambiguous_names(self):
        self.assertEqual(self.find("beacon")["action"], "unconfigured")
        self.assertEqual(self.scan()["total"], 1)
        entry = self.find("Давай продолжим разработку маячка")
        self.assertEqual(entry["action"], "open")
        ref = entry["items"][0]["ref"]
        private = self.lib.show(self.db, self.w, ref)[0]
        for field in ("label", "summary", "root"):
            self.assertNotIn(private[field], json.dumps(entry))
        self.assertEqual(self.scan()["total"], 1)
        self.assertEqual(self.find("BEACON")["items"][0]["ref"], ref)
        self.assertEqual(self.find("beaconry")["action"], "none")
        self.assertFalse(self.w.known(self.root))
        details = self.w.enroll(self.root, self.w.rules(), self.w.datastore())
        name = details["project"]
        self.assertEqual(
            self.find("маячок")["items"], [{"action": "resume", "ref": ref, "project": name}]
        )
        continuity.configure(self.db, name, "disable", details["sha"])
        enrollment.Enrollment().create(self.home / "work/group/beacon")
        self.assertEqual(self.scan()["total"], 2)
        self.assertEqual(self.find("Вернёмся к Beacon")["action"], "ask")
        self.assertEqual(self.find("lantern")["action"], "resume")
        self.assertIsNone(continuity.ensure(self.db, name))
        self.assertEqual(behavior.policy(self.db, name)["mode"], "off")

    def test_old_non_git_not_initialized_and_no_blind_duplicate(self):
        old = self.home / "projects/sailing"
        old.mkdir(parents=True)
        file = old / "main.py"
        file.write_bytes(b"local only")
        self.assertEqual(self.scan()["files"], 1)
        self.assertEqual(self.find("sailing")["action"], "files")
        idea = "Создай новый продукт Sailing"
        self.assertEqual(self.op("preview", text=idea)["route"], "resolve_workspace")
        with self.assertRaisesRegex(ValueError, "lookup"):
            self.op("propose", id="seas", text=idea)
        self.assertEqual(list(old.iterdir()), [file])
        self.assertEqual(file.read_bytes(), b"local only")
        self.assertFalse(self.op("portfolio")["items"])

    def test_history_only_attaches_to_live_candidates(self):
        state = self.local / "hermes/state.db"
        with closing(sqlite3.connect(state)) as db:
            db.executescript("""CREATE TABLE sessions (id TEXT,cwd TEXT,git_repo_root TEXT,source TEXT,profile_name TEXT,hidden INT);
             CREATE TABLE messages(session_id TEXT,role TEXT,content TEXT,tool_calls TEXT);""")
            with db:
                db.executemany(
                    "INSERT INTO sessions VALUES (?,?,?,?,?,?)",
                    [
                        ("a", str(self.root), str(self.root), "local", "default", 0),
                        ("b", str(self.home), None, "gui", "default", 0),
                        ("c", str(self.root), None, "local", "other", 0),
                        ("d", str(self.root), None, "subagent", None, 0),
                        ("e", str(self.root), None, "cli", "default", 1),
                        ("f", str(self.home), None, "local", "default", 0),
                    ],
                )

                def op(name, **args):
                    return {"function": {"name": name, "arguments": json.dumps(args)}}

                tools = [
                    op("terminal", workdir=str(self.root), command="NEVER_COPY"),
                    op("read_file", path=str(self.root / "code.py")),
                ]
                db.executemany(
                    "INSERT INTO messages VALUES (?,?,?,?)",
                    [
                        ("b", "assistant", "NEVER_COPY", json.dumps(tools)),
                        ("b", "assistant", None, "not json"),
                        (
                            "f",
                            "assistant",
                            str(self.root),
                            json.dumps(
                                [
                                    op("terminal", command=str(self.root)),
                                    op("read_file", path=str(self.home / "outside")),
                                ]
                            ),
                        ),
                    ],
                )
        self.assertEqual(self.scan(True)["from_sessions"], 1)
        self.assertEqual(self.lib.show(self.db, self.w)[0]["sessions"], 2)
        self.assertEqual(self.scan()["total"], 1)
        self.assertEqual(self.lib.show(self.db, self.w)[0]["sessions"], 2)
        self.assertNotIn("NEVER_COPY", "".join(self.db.iterdump()))
        self.assertFalse(self.w.known(self.root))

    def test_skips_vetoes_redirects_and_worktrees(self):
        for item in (
            "work/archive/skip",
            "projects/too/deep",
            "work/.hidden",
            "work/private",
            "work/nope",
        ):
            path = self.home / item
            path.mkdir(parents=True)
            (path / "main.py").touch()
        (self.home / "work/nope/.cortex-noindex").touch()
        other = self.home / "work/linked"
        other.mkdir()
        (other / ".git").write_text("gitdir: ../beacon/.git", encoding="utf8")
        (other / "README.md").touch()
        path = self.home / "work/redirect"
        if os.name == "nt":
            import_module("_winapi").CreateJunction(str(self.root), str(path))
            self.addCleanup(path.rmdir)
        else:
            path.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(self.scan()["total"], 1)
        (self.root / ".cortex-noindex").touch()
        self.assertEqual(self.find("beacon")["action"], "check")
        self.assertEqual(self.scan()["total"], 0)
        self.assertEqual(self.find("beacon")["action"], "none")

    def test_replacement_and_invalid_settings_fail_closed(self):
        self.scan()
        self.root.rename(self.home / "work/other")
        enrollment.Enrollment().create(self.root)
        with self.assertRaises(ValueError):
            self.scan()
        self.assertEqual(self.find("beacon")["action"], "check")
        self.assertEqual(self.find("other")["action"], "none")
        self.labels.write_text('{"../bad":{}}', encoding="utf8")
        with self.assertRaises(ValueError):
            self.scan()
        self.assertFalse(approved("extensions/cortex-enroll/library.local.json"))

    def ready(self):
        self.op("propose", id="fleet", text="Создай новый продукт для диспетчера")
        return self.op("refine", id="fleet", version=1, answers=ANSWERS)["fingerprint"]

    def test_confirm_new_once_and_follow_head(self):
        fingerprint = self.ready()
        with self.assertRaises(ValueError):
            self.lib.create(self.db, self.w, "fleet", "wrong")
        self.assertFalse((self.home / "projects").exists())
        result = self.lib.create(self.db, self.w, "fleet", fingerprint)
        target = self.home / "projects/fleet"
        self.assertEqual(result["sha"], git(target, "rev-parse", "HEAD"))
        self.assertEqual(self.find("fleet")["action"], "resume")
        self.assertEqual(behavior.policy(self.db, "fleet")["mode"], "guide")
        self.assertEqual(continuity.ensure(self.db, "fleet"), result["sha"])
        with self.assertRaises(ValueError):
            self.lib.create(self.db, self.w, "fleet", fingerprint)
        self.assertEqual(git(target, "rev-list", "--count", "HEAD"), "1")

    def test_rereads_before_creating(self):
        fingerprint = self.ready()
        old = self.home / "work/fleet"
        old.mkdir()
        (old / "index.html").touch()
        with self.assertRaisesRegex(ValueError, "lookup"):
            self.lib.create(self.db, self.w, "fleet", fingerprint)
        with self.assertRaisesRegex(ValueError, "lookup"):
            materialize(self.local / "DevSystem", "", "fleet", fingerprint, self.home)
        self.assertFalse((self.home / "projects").exists())
        self.assertEqual(self.op("idea", id="fleet")["state"], "ready")

    def test_denies_unsafe_location_and_rechecks_selected_root(self):
        fingerprint = self.ready()
        self.config.write_text(
            json.dumps({"trees": ["work"], "direct": [], "exclude": [], "panel": False}),
            encoding="utf8",
        )
        with self.assertRaises(ValueError):
            self.lib.create(self.db, self.w, "fleet", fingerprint)
        self.assertFalse((self.home / "projects").exists())
        self.assertFalse(self.w.known(self.root))
        self.assertEqual(self.op("idea", id="fleet")["state"], "ready")

    def test_preserves_ref_after_manual_init(self):
        old = self.home / "work/notes"
        old.mkdir()
        (old / "README.md").touch()
        self.scan()
        existing = self.find("notes")["items"][0]
        self.command(old, "init", "--template=", "-q")
        self.command(old, "add", "README.md")
        self.command(old, "commit", "-qm", "First")
        self.assertEqual(self.find("notes")["action"], "check")
        self.w.enroll(old, self.w.rules(), self.w.datastore())
        self.assertEqual(self.find("notes")["items"][0]["ref"], existing["ref"])
        self.assertEqual(self.find("notes")["action"], "resume")

    def test_home_hint_is_local_and_non_mutating(self):
        self.scan()
        spec = importlib.util.spec_from_file_location(
            "enroll_adapter_test", enrollment.PACKAGE / "__init__.py"
        )
        assert spec and spec.loader
        addon = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: addon, spec.name + ".join": self.w}):
            spec.loader.exec_module(addon)
            before = self.db.total_changes
            text = addon.home_hint("Продолжим работу над проектом маячок")["context"]
            self.assertIn(self.find("lantern")["items"][0]["ref"], text)
            for private in (str(self.home), "beacon", "маячок", "Lantern"):
                self.assertNotIn(private, text)
            self.assertIsNone(addon.home_hint("Hello"))
            self.config.write_text("{}", encoding="utf8")
            self.assertNotIn("ws-", addon.home_hint("beacon")["context"])
            self.assertEqual(self.find("beacon")["action"], "refresh")
            self.assertEqual(before, self.db.total_changes)

    def test_scanner_keeps_repos_under_a_folder_with_readme(self):
        fp = self.ready()
        parent = self.home / "work/team"
        path = parent / "fleet"
        enrollment.Enrollment().create(path)
        project = self.w.enroll(path, self.w.rules(), self.w.datastore())["project"]
        self.scan()
        before = self.find("fleet")
        (parent / "README.md").touch()
        self.scan()
        self.assertEqual(self.find("fleet"), before)
        self.assertEqual(before["items"][0]["project"], project)
        with self.assertRaisesRegex(ValueError, "lookup"):
            self.lib.create(self.db, self.w, "fleet", fp)
        self.assertFalse((self.home / "projects").exists())

    def test_target_is_reserved_container(self):
        fp = self.ready()
        self.config.write_text(
            json.dumps(
                {
                    "trees": ["work", "projects/fleet"],
                    "direct": ["projects"],
                    "exclude": [],
                    "panel": False,
                }
            ),
            encoding="utf8",
        )
        with self.assertRaises(ValueError):
            self.lib.create(self.db, self.w, "fleet", fp)
        self.assertFalse((self.home / "projects").exists())
        self.assertEqual(self.op("idea", id="fleet")["state"], "ready")

    def test_registered_target_stays_reserved_after_move(self):
        fp = self.ready()
        path = self.home / "projects/fleet"
        enrollment.Enrollment().create(path)
        project = self.w.enroll(path, self.w.rules(), self.w.datastore())["project"]
        path.rename(self.home / "away")
        self.scan()
        with self.assertRaises(ValueError):
            self.lib.create(self.db, self.w, "fleet", fp)
        self.assertFalse(path.exists())
        self.assertEqual(self.op("idea", id="fleet")["state"], "ready")
        self.assertEqual(self.db.execute("SELECT name FROM projects").fetchone()[0], project)

    def test_not_visible_to_refresh_half_registered(self):
        from cortex.release import bootstrap

        fp = self.ready()
        original = bootstrap.index
        observed = []

        def interleaved(*args, **kwargs):
            with closing(sqlite3.connect(self.local / "DevSystem/local.db", timeout=0.1)) as rival:
                try:
                    self.lib.refresh(rival, self.w)
                except sqlite3.OperationalError as err:
                    self.assertIn("locked", str(err))
                    observed.append("busy")
                else:
                    observed.append("seen")
            return original(*args, **kwargs)

        with patch.object(bootstrap, "index", side_effect=interleaved):
            result = self.lib.create(self.db, self.w, "fleet", fp)
        self.assertEqual(observed, ["busy"])
        self.scan()
        self.assertEqual(self.find("fleet")["action"], "resume")
        self.assertEqual(self.op("idea", id="fleet")["state"], "linked")
        self.assertEqual(continuity.ensure(self.db, "fleet"), result["sha"])

    @unittest.skipUnless(os.name == "nt", "Windows case alias")
    def test_case_alias_and_exclusion_in_one_pass(self):
        self.scan()
        first = self.find("beacon")["items"][0]["ref"]
        upper = self.root.with_name("BEACON")
        self.w.enroll(upper, self.w.rules(), self.w.datastore())
        hit = self.find("beacon")
        self.assertEqual(hit["action"], "resume")
        self.assertEqual(hit["items"][0]["ref"], first)
        name = hit["items"][0]["project"]
        pair = self.db.execute(
            "SELECT p.root,f.root FROM projects p JOIN follow_head f ON f.project=p.name WHERE p.name=?",
            (name,),
        ).fetchone()
        self.assertEqual(pair[0], pair[1])
        self.assertEqual(
            call(self.db, "workbench", name, operation="depth", params={})["sha"],
            git(upper, "rev-parse", "HEAD"),
        )
        self.command(upper, "commit", "--allow-empty", "-qm", "New HEAD")
        self.assertEqual(continuity.ensure(self.db, name), git(upper, "rev-parse", "HEAD"))
        self.assertEqual(continuity.ensure(self.db, name), git(upper, "rev-parse", "HEAD"))
        cfg = json.loads(self.config.read_text("utf8"))
        cfg["exclude"].append("work/BEACON")
        self.config.write_text(json.dumps(cfg), encoding="utf8")
        self.assertEqual(self.scan()["total"], 0)
        self.assertEqual(self.lib.show(self.db, self.w), [])
        self.assertEqual(self.find("beacon")["action"], "none")

    def test_excluded_history_and_exact_generic_title(self):
        cfg = json.loads(self.config.read_text("utf8"))
        cfg["exclude"].append("work/beacon/denied")
        self.config.write_text(json.dumps(cfg), encoding="utf8")
        for branch in ("denied", "ignored"):
            (self.root / branch).mkdir()
        (self.root / "ignored/.cortex-noindex").touch()
        values = {str(self.root / "denied/file.txt"): {"a"}, str(self.root / "ignored"): {"b"}}
        with patch.dict(self.lib.refresh.__globals__, {"history": lambda _: values}):
            self.assertEqual(self.scan(True)["from_sessions"], 0)
        enrollment.Enrollment().create(self.home / "work/demo")
        self.scan()
        self.assertEqual(self.find("demo")["action"], "open")
        self.assertEqual(self.find("show a demo")["action"], "none")

    @unittest.skipUnless(os.name == "nt", "Windows existing case variants")
    def test_existing_case_duplicates_removed_before_upsert(self):
        self.scan()
        original = self.find("beacon")["items"][0]["ref"]
        for suffix in ("f", "0"):
            with self.db:
                duplicate = "ws-" + suffix * 16
                self.db.execute(
                    "INSERT INTO workspace_catalog SELECT ?,?,stamp,kind,label,summary,sessions FROM workspace_catalog WHERE ref=?",
                    (duplicate, str(self.root.with_name("BEACON")), original),
                )
                self.db.execute("INSERT INTO workspace_terms VALUES(?,?)", ("stale", duplicate))
            self.assertEqual(self.scan()["total"], 1)
            self.assertEqual(self.find("beacon")["items"][0]["ref"], original)
            self.assertEqual(self.find("stale")["action"], "none")
            self.assertEqual(len(self.lib.show(self.db, self.w)), 1)

    @unittest.skipUnless(os.name == "nt", "Windows working tree rename")
    def test_follow_survives_case_only_rename_but_rejects_replacement(self):
        name = self.w.enroll(self.root, self.w.rules(), self.w.datastore())["project"]
        upper = self.root.with_name("BEACON")
        self.root.rename(upper)
        self.command(upper, "commit", "--allow-empty", "-qm", "Case rename")
        self.assertEqual(continuity.ensure(self.db, name), git(upper, "rev-parse", "HEAD"))
        self.assertEqual(continuity.ensure(self.db, name), git(upper, "rev-parse", "HEAD"))
        upper.rename(self.home / "away")
        enrollment.Enrollment().create(upper)
        with self.assertRaises(ValueError):
            continuity.ensure(self.db, name)
