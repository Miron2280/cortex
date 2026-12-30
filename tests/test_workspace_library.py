"""Standalone registry: explicit inputs, no client installation or automatic discovery."""

import json
import os
import sqlite3
import unittest
from contextlib import closing

from cortex.agents import continuity
from cortex.index.store import git, index
from cortex.navigator import call
from cortex.release.bootstrap import materialize
from cortex.workflow import workspaces as ws
from tests.test_greenfield import ANSWERS
from tests.test_local import RepoCase


class Catalog(RepoCase):
    def setUp(self):
        super().setUp()
        self.folder = self.repo.parent
        self.policy = self.folder / "workspace-policy.json"
        self.policy.write_bytes(b'{"version":1}')
        self.digest = ws.policy_digest(self.db)
        self.other = self.folder / "sailing"
        self.other.mkdir()
        self.old = ws.Entry(self.other, ws.identity(self.other), "Harbor", "Notes", ("port",), 3)
        self.item = ws.Entry(self.repo, ws.identity(self.repo), "Lantern", "Code", ("beacon",))

    def op(self, key, **params):
        return call(self.db, "workbench", "", operation=key, params=params)

    def find(self, text):
        return self.op("workspace_lookup", text=text)

    def put(self, *items):
        return ws.replace_catalog(self.db, items, policy=self.digest)

    def test_explicit_input_only_and_private_result(self):
        self.assertEqual(self.find("lantern")["action"], "unconfigured")
        self.assertEqual(self.put(self.item), 1)
        self.assertEqual(self.find("sailing")["action"], "none")
        before = self.db.total_changes
        result = self.find("Back to Beacon")
        ref = result["items"][0]["ref"]
        self.assertRegex(ref, "^ws-[a-f0-9]{16}$")
        self.assertEqual(
            result,
            {
                "action": "resume",
                "more": False,
                "items": [{"action": "resume", "project": "demo", "ref": ref}],
            },
        )
        self.assertEqual(self.find("beaconry")["action"], "none")
        self.assertEqual(before, self.db.total_changes)
        self.put(self.item, self.old)
        self.assertEqual(self.find("lantern")["items"][0]["ref"], ref)
        self.assertEqual(self.find("port")["action"], "files")
        self.assertEqual(self.find("port or lantern")["action"], "ask")
        self.put(self.old)
        self.assertEqual(self.find("lantern")["action"], "none")
        self.assertEqual(self.db.execute("SELECT count(*) FROM projects").fetchone()[0], 1)

    def test_policy_change_removal_and_legacy_scan_fail_closed(self):
        self.put(self.old)
        for raw in (b'{"version":2}', b"X" * 16385, b"", None):
            if raw is None:
                self.policy.unlink()
            else:
                self.policy.write_bytes(raw)
            self.assertEqual(self.find("sailing"), {"action": "refresh", "items": []})
            with self.assertRaises(ValueError):
                self.put(self.item)
            with self.assertRaises(ValueError):
                ws.unique(self.db, "new", "new")
        self.policy.write_bytes(b'{"version":1}')
        self.assertEqual(self.find("harbor")["action"], "files")
        self.assertEqual(self.find("lantern")["action"], "none")

    def test_policy_redirect_and_multiple_links_are_not_valid(self):
        self.put(self.old)
        alias = self.folder / "copy"
        try:
            os.link(self.policy, alias)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertEqual(self.find("port")["action"], "refresh")
        self.policy.unlink()
        try:
            self.policy.symlink_to(alias)
        except OSError:
            return  # Windows may disallow symlinks.
        self.assertEqual(self.find("port")["action"], "refresh")

    def test_replacement_is_atomic_and_rechecks_policy(self):
        self.put(self.old)
        old = self.find("harbor")

        def changed():
            with closing(sqlite3.connect(self.folder / "local.db", timeout=0.1)) as rival:
                self.assertEqual(ws.lookup(rival, "harbor"), old)
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    rival.execute("BEGIN IMMEDIATE")
            yield self.item
            self.policy.write_bytes(b"{}")

        with self.assertRaises(ValueError):
            ws.replace_catalog(self.db, changed(), policy=self.digest)
        self.policy.write_bytes(b'{"version":1}')
        self.assertEqual(self.find("harbor"), old)
        with self.assertRaises(ValueError):
            self.put(self.item, self.item)
        self.assertEqual(self.find("harbor"), old)
        self.assertEqual(self.find("lantern")["action"], "none")
        self.assertFalse(self.db.in_transaction)

    def test_autocommit_success_and_rollback_visible_to_other_connections(self):
        self.db.autocommit = True
        with closing(sqlite3.connect(self.folder / "local.db", timeout=0.1)) as rival:
            self.assertEqual(self.put(self.old), 1)
            self.assertFalse(self.db.in_transaction)
            saved = ws.lookup(rival, "port")
            self.assertEqual(saved["action"], "files")

            def changed():
                yield self.item
                self.policy.write_bytes(b"{}")

            with self.assertRaises(ValueError):
                ws.replace_catalog(self.db, changed(), policy=self.digest)
            self.assertFalse(self.db.in_transaction)
            self.policy.write_bytes(b'{"version":1}')
            self.assertEqual(ws.lookup(rival, "port"), saved)
            self.assertEqual(ws.lookup(self.db, "lantern")["action"], "none")
            rival.execute("BEGIN IMMEDIATE")
            rival.rollback()
            self.db.close()
            self.assertEqual(ws.lookup(rival, "port"), saved)

    def test_wrong_alias_type_leaves_previous_catalog_intact(self):
        self.put(self.old)
        saved = self.find("port")
        for aliases in (json.loads('"beacon"'), ("ok", json.loads("4")), json.loads("null")):
            with self.assertRaises(ValueError):
                self.put(ws.Entry(self.repo, self.item.stamp, "Lantern", aliases=aliases))
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.find("port"), saved)

    def test_replaced_directory_and_opt_out(self):
        self.put(self.old)
        (self.other / ".cortex-noindex").touch()
        self.assertEqual(self.find("port")["action"], "check")
        self.other.rename(self.folder / "original")
        self.other.mkdir()
        with self.assertRaises(ValueError):
            self.put(ws.Entry(self.other, ws.identity(self.other), "Other"))
        self.assertEqual(self.find("port")["action"], "check")

    def test_explicit_git_transition_keeps_ref_and_metadata(self):
        self.put(self.old)
        ref = self.find("harbor")["items"][0]["ref"]
        (self.other / ".git").mkdir()
        self.assertEqual(self.find("port")["action"], "check")
        self.put(ws.Entry(self.other, ws.identity(self.other), "Harbor", aliases=("port",)))
        self.assertEqual(self.find("port")["items"], [{"action": "open", "ref": ref}])
        row = self.db.execute(
            "SELECT sessions FROM workspace_catalog WHERE ref=?", (ref,)
        ).fetchone()
        self.assertEqual(row[0], 3)

    def test_registration_initializer_rolls_back_with_snapshot(self):
        self.put(self.old)
        root = self.folder / "additional"
        self.repo.rename(root)

        def abort():
            ws.enrolled(self.db, root, "extra")
            self.assertEqual(ws.lookup(self.db, "additional")["action"], "resume")
            raise ValueError("abort")

        with self.assertRaisesRegex(ValueError, "abort"):
            index(self.db, "extra", root, "HEAD", initialize=abort)
        self.assertEqual(self.find("additional")["action"], "none")
        self.assertIsNone(self.db.execute("SELECT 1 FROM projects WHERE name='extra'").fetchone())
        with self.assertRaises(ValueError):
            index(self.db, "extra", root, "HEAD", initialize=abort, locked=True)

    def test_no_blind_duplicate_before_proposal_or_creation(self):
        (self.other / "notes").write_bytes(b"keep")
        idea = "Создай новый продукт Sailing"
        self.put(self.old)
        self.assertEqual(self.op("preview", text=idea)["route"], "resolve_workspace")
        with self.assertRaisesRegex(ValueError, "workspace_lookup"):
            self.op("propose", id="seas", text=idea)
        self.assertFalse(self.op("portfolio")["items"])
        self.op("propose", id="fleet", text="Создай новый продукт для диспетчера")
        fp = self.op("refine", id="fleet", version=1, answers=ANSWERS)["fingerprint"]
        self.put(ws.Entry(self.other, ws.identity(self.other), "Fleet"))
        with self.assertRaisesRegex(ValueError, "workspace_lookup"):
            materialize(self.folder, "", "fleet", fp, self.folder)
        self.assertFalse((self.folder / "fleet").exists())
        self.assertEqual(self.op("idea", id="fleet")["state"], "ready")
        self.assertFalse((self.other / ".git").exists())
        self.assertEqual((self.other / "notes").read_bytes(), b"keep")

    @unittest.skipUnless(os.name == "nt", "Windows path aliases")
    def test_case_duplicates_keep_the_exact_ref(self):
        self.put(self.old)
        ref = self.find("port")["items"][0]["ref"]
        for char in ("0", "f"):
            other = "ws-" + char * 16
            with self.db:
                self.db.execute(
                    "INSERT INTO workspace_catalog SELECT ?,?,stamp,kind,label,summary,sessions "
                    "FROM workspace_catalog WHERE ref=?",
                    (other, str(self.other.with_name("SAILING")), ref),
                )
                self.db.execute("INSERT INTO workspace_terms VALUES(?,?)", ("stale", other))
            self.put(self.old)
            self.assertEqual(self.find("port")["items"][0]["ref"], ref)
            self.assertEqual(self.find("stale")["action"], "none")

    @unittest.skipUnless(os.name == "nt", "Windows path aliases")
    def test_follow_survives_case_change_not_replacement(self):
        head = git(self.repo, "rev-parse", "HEAD")
        continuity.configure(self.db, "demo", "enable", head)
        upper = self.folder / "REPO"
        self.repo.rename(upper)
        self.repo = upper
        self.git("commit", "--allow-empty", "-qm", "next")
        self.assertEqual(continuity.ensure(self.db, "demo"), git(upper, "rev-parse", "HEAD"))
        self.assertEqual(continuity.ensure(self.db, "demo"), git(upper, "rev-parse", "HEAD"))
        upper.rename(self.folder / "moved")
        upper.mkdir()
        self.git("init", "-q")
        with self.assertRaises(ValueError):
            continuity.ensure(self.db, "demo")
