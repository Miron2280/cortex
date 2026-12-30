"""Синтетический снимок в памяти: без рабочего дерева, Git и выгрузки файлов."""

import json
import sqlite3
import unittest
from unittest.mock import patch

from cortex.index.graph import SCHEMA as GRAPH
from cortex.universal.store import SCHEMA as UNIVERSAL
from cortex.visualization import atlas


def rule(**changes) -> dict:
    item = dict(
        concept="ratio",
        scope="daily",
        status="CONFLICT",
        variations=2,
        compared=10,
        different=3,
        flips=1,
        sources=[dict(path="calc.py", line=2, name="fraction"), dict(path="guide.md", line=7, name="Доля")],
    )
    item.update(changes)
    return item


class BusinessAtlas(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            GRAPH
            + UNIVERSAL
            + """
            CREATE TABLE files(project TEXT, path TEXT, kind TEXT, oid TEXT);
            INSERT INTO files VALUES ('demo','calc.py','code','a'), ('demo','guide.md','docs','b'),
                                     ('demo','secret.md','docs','c'), ('other','absent.md','docs','d');
            INSERT INTO symbols VALUES (1,'estimate',1,3);
        """
        )
        self.project = dict(name="demo", root=".", sha="a" * 40)
        source = b"def estimate(x, y):\n    fraction = x / y\n    return fraction\n"
        self.enterContext(patch.object(atlas, "blobs", return_value=[source]))

    def build(self, *items, limited=False) -> dict:
        with patch(
            "cortex.business.registry.atlas_rows", return_value=dict(items=list(items), limited=limited)
        ) as rows:
            graph = atlas.build(self.db, self.project)
        rows.assert_called_once_with(self.db, self.project)
        return graph

    def test_empty_registry_and_desktop_base_unchanged(self):
        base = self.build()
        self.assertNotIn("business", base)
        self.assertEqual(self.build(limited=True), base)
        graph = self.build(rule(), limited=True)
        self.assertTrue(graph.pop("business")["limited"])
        self.assertEqual(graph, base)

    def test_symbol_and_file_to_scoped_concepts_to_shared_status(self):
        first = rule()
        first["sources"].append(first["sources"][0])
        graph = self.build(first, rule(scope="weekly"))
        layer = graph["business"]
        self.assertFalse(layer["limited"])
        nodes = graph["nodes"] + layer["nodes"]
        ids = {n["scope"]: i for i, n in enumerate(nodes) if n["kind"] == "concept"}
        self.assertEqual(set(ids), {"daily", "weekly"})
        states = [i for i, n in enumerate(nodes) if n["kind"] == "business_status"]
        self.assertEqual([nodes[i]["status"] for i in states], ["CONFLICT"])
        self.assertEqual(len(layer["edges"]), 6)
        for i in ids.values():
            source = {(nodes[s]["name"], role, line) for s, t, role, line in layer["edges"] if t == i}
            self.assertEqual(source, {("estimate", "source:fraction", 2), ("guide.md", "source:Доля", 7)})
            self.assertIn((i, states[0], "status", 0), layer["edges"])
            self.assertEqual(
                [nodes[i][k] for k in ("name", "variations", "compared", "different", "flips")],
                ["ratio", 2, 10, 3, 1],
            )

    def test_only_safe_identifiers_and_current_project_sources(self):
        item = rule(
            owner="omit_owner",
            task="omit_task",
            note="omit_note",
            expression="omit_x / y",
            examples=[{"left": "omit_sample"}],
            version="omit_version",
        )
        item["sources"][0].update(body="omit_body", expression="omit_other")
        item["sources"].extend(
            [
                dict(path="guide.md", line=True, name="omit_line"),
                dict(path="guide.md", line=9, name="omit_token"),
                dict(path="secret.md", line=1, name="omit_private"),
                dict(path="absent.md", line=3, name="omit_other_project"),
            ]
        )
        graph = self.build(
            item,
            rule(concept="omit_x + y"),
            rule(scope="omit_\u202e"),
            rule(concept="omit_unbound", sources=[dict(path="missing", line=1, name="estimate")]),
        )
        self.assertTrue(graph["business"]["limited"])
        self.assertEqual(len(graph["business"]["edges"]), 3)
        encoded = json.dumps(graph, ensure_ascii=False, allow_nan=False)
        for value in ("omit_", "secret.md", "absent.md", "x / y"):
            self.assertNotIn(value, encoded)

    def test_statuses_and_unknown_counts_are_not_success(self):
        states = ["OBSERVED", "REVIEW", "CONFLICT", "APPROVED", "EXCEPTION", "REGRESSION", "INCOMPLETE"]
        items = [rule(scope=state.lower(), status=state) for state in states]
        items.append(rule(status="</script>", variations=True, compared=None, different=0, flips=-1))
        layer = self.build(*items)["business"]
        concepts = [n for n in layer["nodes"] if n["kind"] == "concept"]
        self.assertEqual([n["status"] for n in concepts], states + ["UNKNOWN"])
        self.assertNotIn("</script>", json.dumps(layer))
        for key in ("variations", "compared", "different", "flips"):
            self.assertIsNone(concepts[-1][key])

    def test_caps_do_not_leave_dangling_links_or_break_the_base(self):
        base = self.build()
        for key in ("nodes", "edges"):
            with self.subTest(key=key), patch.object(atlas, "MAX_" + key.upper(), len(base[key]) + 1):
                graph = self.build(rule())
                self.assertEqual(graph.pop("business"), dict(nodes=[], edges=[], limited=True))
                self.assertEqual(graph, base)
        with patch.object(atlas, "MAX_BUSINESS_EDGES", 2):
            layer = self.build(rule(), rule(scope="weekly"))["business"]
        self.assertTrue(layer["limited"])
        self.assertEqual(len(layer["edges"]), 2)
        self.assertEqual(layer["edges"][0][1], layer["edges"][1][0])
        self.assertEqual(layer["edges"][1][1], len(base["nodes"]) + len(layer["nodes"]) - 1)
