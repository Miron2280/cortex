from cortex.business import feeds, memory
from cortex.business.evidence_sources import columns, report_schema
from cortex.business.vocabulary import classify
from cortex.navigator import call
from tests import test_business
from tests.test_local import RepoCase


class Automatic(RepoCase):
    sha: str
    p: object
    commit_files = test_business.Lifecycle.commit_files

    def setUp(self):
        super().setUp()
        self.commit_files(
            **{
                "pricing_wb.py": "def compute(price, fee, cost, rate):\n    g1 = price - fee - cost\n    g2_fact = g1 - rate\n    return g2_fact\n",
                "wb.ts": "export function compute(price,fee,cost,rate) {const g1 = price - fee - cost; const g2Fact = ok ? g1 - rate : null; const g2Norm = g1 - 1; return g2Fact}",
                "size.py": "width = height * 2\ng1 = width * 3\n",
                "test_math.py": "margin = width - height\n",
            }
        )

    def invoke(self, op, **kw):
        return call(self.db, "workbench", "demo", operation="business_" + op, params=kw)

    def details(self):
        return self.invoke("cards", concept="grade2", scope="general_wb_fact")

    def test_auto(self):
        items = self.invoke("cards")["items"]
        self.assertEqual(len(items), 3)
        card = self.details()
        self.assertEqual(card["aliases"], ["g2Fact", "g2_fact"])
        self.assertEqual(card["variations"], 1)
        self.assertTrue(card["draft"])
        self.assertEqual(
            card["depends_on"], [{"concept": "grade1", "scope": "general_wb"}]
        )
        self.assertNotEqual(classify("grade2_percent"), classify("grade2"))
        self.assertEqual(classify("грейд_2"), classify("gp_grade2"))
        self.assertFalse(classify("g1", "graphics"))
        self.assertTrue(
            call(self.db, "context", "demo", task="грейды")["business"][0]["draft"]
        )
        self.assertEqual(
            self.db.execute("select count(*) from biz_log").fetchone()[0], 0
        )
        for op in ("feed", "review", "decide"):
            with self.assertRaises((ValueError, TypeError)):
                self.invoke(op)

    def test_debt(self):
        self.refresh()
        self.assertEqual(self.details()["revision"], 1)
        with self.db:
            memory.review(
                self.db,
                self.p,
                self.sha,
                "grade2",
                "general_wb_fact",
                1,
                "Owner",
                "Distinct variants expected",
            )
        self.assertFalse(self.details()["reasons"])
        self.commit_files(
            **{
                "pricing_wb.py": "def compute(g1,rate):\n    g2_fact = g1 + rate\n    return g2_fact\n"
            }
        )
        self.assertIn("different_formulas", self.details()["reasons"])
        params = {"concept": "grade2", "scope": "general_wb_fact"}
        rows = [{"g1": 4, "rate": 2}]
        with self.assertRaises(ValueError):
            self.invoke("probe", revision=1, rows=rows, **params)
        result = self.invoke("probe", revision=3, rows=rows, **params)
        self.assertEqual(result["different"], 1)
        self.commit_files(**{"pricing_wb.py": None, "wb.ts": None})
        self.assertIn("source_missing", self.details()["reasons"])
        self.assertEqual(len(self.invoke("debt_history", **params)["items"]), 4)
        with self.db:
            memory.review(
                self.db,
                self.p,
                self.sha,
                "grade2",
                "general_wb_fact",
                4,
                "Owner",
                "Retired",
            )
        self.refresh()
        self.assertEqual(self.details()["revision"], 5)

    def test_prompt_discloses_only_categories(self):
        import runpy
        from pathlib import Path

        from cortex.agents.routing import prompt

        path = Path(__file__).resolve().parents[1] / "extensions/dev-system/__init__.py"
        classify_task = runpy.run_path(str(path))["classify"]
        args = classify_task("Сравнить грейды для покупателя Иванова")
        self.assertNotIn("Иванова", str(args))
        message = prompt(
            self.db,
            self.p,
            {"cap": 100, "workers": 1, "task": ""},
            "team",
            "thread",
            args,
            {"used": 0, "measured": 0, "calls": 0},
        )
        self.assertIn("business_cards", message)
        self.assertIn("grade2", message)
        self.assertNotIn("price - fee", message)

    def test_digest_beyond_preview(self):
        self.commit_files(
            **{f"f{i:02}.py": "margin = price - fee\n" for i in range(1, 34)}
        )
        kw = {"concept": "margin", "scope": "general"}
        c = self.invoke("cards", **kw)
        self.assertTrue(c["limited"])
        self.assertEqual(len(c["sources"]), 32)
        with self.db:
            memory.review(
                self.db,
                self.p,
                self.sha,
                "margin",
                "general",
                c["revision"],
                "Owner",
                "Reviewed full index",
            )
        self.commit_files(**{"f33.py": "margin = price + fee\n"})
        changed = self.invoke("cards", **kw)
        self.assertNotEqual(c["fingerprint"], changed["fingerprint"])
        self.assertIn("source_change", changed["reasons"])
        self.assertNotIn("reviewed", changed)
        self.assertTrue(memory.hints(self.db, self.p, question="margin"))

    def test_unavailable_then_removed(self):
        from unittest.mock import patch

        self.commit_files(**{"calc.py": "margin = price - fee\n"})
        kw = {"concept": "margin", "scope": "general"}
        with self.db:
            memory.review(
                self.db, self.p, self.sha, "margin", "general", 1, "Owner", "Recognized"
            )
        with patch(
            "cortex.universal.worker.discover_masked",
            return_value=([], ["parse_failed"]),
        ):
            self.commit_files(**{"calc.py": "margin = price + fee\n"})
        interim = self.invoke("cards", **kw)
        self.assertNotIn("source_missing", interim["reasons"])
        self.assertEqual(interim["status"], "INCOMPLETE")
        self.assertEqual(interim["sources"], [])
        self.assertTrue(memory.hints(self.db, self.p, question="margin"))
        self.refresh()
        self.assertEqual(
            [x["event"] for x in self.invoke("debt_history", **kw)["items"]],
            ["source_change", "reviewed", "discovered"],
        )
        with self.db:
            memory.review(
                self.db,
                self.p,
                self.sha,
                "margin",
                "general",
                3,
                "Owner",
                "Recognized revision",
            )
        self.commit_files(**{"calc.py": None})
        gone = self.invoke("cards", **kw)
        self.assertEqual(gone["event"], "removed")
        self.assertNotIn("reviewed", gone)
        self.assertEqual(
            self.invoke("debt_history", **kw)["items"][1]["card"]["reviewed"]["owner"],
            "Owner",
        )

    def test_skd_title_variants(self):
        from cortex.business.catalog import digest

        def send(a, b):
            previous = self.db.execute(
                "SELECT revision,body,state,checked FROM biz_feed WHERE project='demo' AND provider='1c'"
            ).fetchone()
            rows = report_schema(
                "Report",
                'Факт ("Грейд 2 Факт") = 0\nНорматив ("Грейд 2 Норматив") = 0\n'
                f"Факт = Сумма(База) - Сумма({a})\nНорматив = Сумма(База) - Сумма({b})",
            )
            with self.db:
                feeds.write(
                    self.db,
                    self.p,
                    self.sha,
                    {
                        "provider": "1c",
                        "previous": digest(list(previous)) if previous else "",
                        "revision": digest(rows)[:16],
                        "items": rows,
                        "state": "partial",
                    },
                )

        def norm():
            return self.invoke("cards", concept="grade2", scope="general_wb_norm")

        send("Реклама", "Тариф")
        self.assertEqual(
            [x["name"] for x in self.details()["external"]["items"]], ["Факт"]
        )
        self.assertEqual([x["name"] for x in norm()["external"]["items"]], ["Норматив"])
        for scope in ("general_wb_fact", "general_wb_norm"):
            with self.db:
                memory.review(
                    self.db, self.p, self.sha, "grade2", scope, 2, "Owner", "Verified"
                )
        send("Реклама", "Тариф")
        self.assertEqual((self.details()["revision"], norm()["revision"]), (3, 3))
        send("Реклама", "Ставка")
        self.assertEqual((self.details()["revision"], norm()["revision"]), (3, 4))
        self.assertEqual(norm()["event"], "external_change")
        send("Расход", "Ставка")
        self.assertEqual((self.details()["revision"], norm()["revision"]), (4, 4))
        self.assertEqual(self.details()["event"], "external_change")
        for bad in (["fact", "norm"], ["custom"], "fact", [None], ["fact", "fact"]):
            with self.assertRaises(ValueError):
                feeds._reference(
                    {
                        "concept": "grade2",
                        "name": "Факт",
                        "role": "field",
                        "line": 1,
                        "location": "Report",
                        "dimensions": bad,
                    }
                )

    def test_feed_scopes(self):
        from cortex.business.catalog import digest

        def send(suffix):
            prev = self.db.execute(
                "SELECT revision,body,state,checked FROM biz_feed WHERE project='demo' AND provider='clickhouse'"
            ).fetchone()
            rows = columns(
                [
                    ("finance", "rates", "gp_grade2_fact"),
                    ("finance", "norms_" + suffix, "gp_grade2_norm"),
                    ("finance", "plans", "gp_grade2_plan"),
                ]
            )
            with self.db:
                feeds.write(
                    self.db,
                    self.p,
                    self.sha,
                    {
                        "provider": "clickhouse",
                        "previous": digest(list(prev)) if prev else "",
                        "revision": suffix,
                        "items": rows,
                        "state": "partial",
                    },
                )

        send("a")
        self.assertEqual(
            [x["name"] for x in self.details()["external"]["items"]], ["gp_grade2_fact"]
        )
        for scope in ("general_wb_fact", "general_wb_norm"):
            with self.db:
                memory.review(
                    self.db,
                    self.p,
                    self.sha,
                    "grade2",
                    scope,
                    2,
                    "Owner",
                    "Checked source",
                )
        send("b")
        self.assertEqual(self.details()["revision"], 3)
        norm = self.invoke("cards", concept="grade2", scope="general_wb_norm")
        self.assertEqual(norm["event"], "external_change")
        self.assertEqual(
            [s["location"] for s in norm["external"]["items"]], ["finance.norms_b"]
        )
        self.assertEqual(self.invoke("external", concept="grade2")["total"], 3)

    def test_totals_do_not_truncate(self):
        for gap in ("\n\n ", "\n\t \n", "\n" * 14):
            text = (
                'Ресурс ("Грейд 1") = 0\nРесурс = Сумма(Выручка)'
                + gap
                + "- Сумма(Комиссия)"
            )
            hit = report_schema("Report", text)[0]
            self.assertNotEqual(hit.get("expression"), "sum(Выручка)")
            if "expression" in hit:
                self.assertEqual(hit["expression"], "sum(Выручка) - sum(Комиссия)")

    def test_external(self):
        rows = columns(
            [("finance", "rollup", "gp_grade2"), ("logs", "grid", "px_width")]
        )
        self.assertEqual(len(rows), 1)
        data = {
            "provider": "clickhouse",
            "previous": "",
            "revision": "a",
            "state": "partial",
            "items": rows,
        }
        with self.db:
            feeds.write(self.db, self.p, self.sha, data)
        self.assertEqual(self.details()["external"]["total"], 1)
        self.assertIn("external_change", self.details()["reasons"])
        self.assertEqual(
            self.invoke("external", concept="grade2")["checks"][0]["state"], "partial"
        )
        with self.assertRaises(ValueError):
            feeds.write(self.db, self.p, self.sha, data)
        with self.assertRaises(ValueError):
            feeds.write(
                self.db,
                self.p,
                self.sha,
                dict(data, items=[dict(rows[0], raw="private")]),
            )
        with self.assertRaises(ValueError):
            feeds.write(self.db, self.p, "0" * 40, data)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM biz_feed_log").fetchone()[0], 1
        )

    def test_report_and_filter(self):
        trace = 'Факт ("Валовая Грейд 1") = 0\nФакт = Сумма(Цена)\n - Сумма(Затраты)\n'
        self.assertEqual(
            report_schema("Report", trace)[0]["expression"], "sum(Цена) - sum(Затраты)"
        )
        self.assertNotIn(
            "expression",
            report_schema("Report", trace.replace("Факт =", "Факт = ВЫБОР"))[0],
        )
        self.assertEqual(
            memory._normalized("price / 100.0")["shape"],
            memory._normalized("price/100")["shape"],
        )
        self.assertNotEqual(
            memory._normalized("price*2")["shape"],
            memory._normalized("price*3")["shape"],
        )
        self.assertEqual(self.invoke("cards", concept="missing")["total"], 0)
        with self.assertRaises(ValueError):
            self.invoke("probe", concept="", scope="", revision=1, rows=[])
