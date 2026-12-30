"""Exercise the complete rule lifecycle against real commits; all numbers are synthetic."""

import json
from io import StringIO
from unittest.mock import patch

from cortex.business import guard, registry
from cortex.index.store import project
from cortex.navigator import call
from tests.test_local import RepoCase

PLAN = "def yield_rate(output, capacity):\n    return output / capacity * 100\n"
ACTUAL = "def yield_rate(output, capacity, downtime):\n    return output / (capacity - downtime) * 100\n"
DEFINITION = dict(title="Output rate", purpose="Capacity review", unit="percent", grain="station per shift")
REFS = [dict(path=path, name="yield_rate") for path in ("plan.py", "actual.py")]
KEY: dict = dict(concept="yield_rate", scope="shift")
ROWS = [
    dict(output=72, capacity=100, downtime=20),
    dict(output=15, capacity=30, downtime=0),
    dict(output=20, capacity=20, downtime=20),
    dict(output=32),
]


class Lifecycle(RepoCase):
    def commit_files(self, **files):
        for path, data in files.items():
            target = self.repo / path
            if data is None:
                target.unlink()
            else:
                target.write_text(data, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "example change")
        self.sha = self.refresh()["sha"]
        self.p = project(self.db, "demo")

    def setUp(self):
        super().setUp()
        self.commit_files(**{"plan.py": PLAN, "actual.py": ACTUAL})

    def op(self, op, **args):
        return call(self.db, "workbench", "demo", operation="business" + op, params=args)

    def propose(self, **kw):
        args = dict(**KEY, version=0, expected_sha=self.sha, definition=DEFINITION, sources=REFS, task="S2")
        return self.op("_propose", **{**args, **kw})

    def review(self, verdict, version):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return guard._decision(
                self.db,
                self.p,
                **KEY,
                version=version,
                expected_sha=self.sha,
                verdict=verdict,
                owner="Reviewer",
                reason="Different capacity baselines",
            )

    def test_alias_does_not_change_exponent_or_function(self):
        self.commit_files(
            **{
                "plan.py": "def rate(e3): return e3 + 1.e3\n",
                "actual.py": "def rate(e4): return e4 + 1.e4\n",
            }
        )
        refs = [dict(path="plan.py", name="rate", rename={"e3": "e4"}), dict(path="actual.py", name="rate")]
        self.assertEqual(self.propose(sources=refs)["status"], "REVIEW")
        sample = self.op("_diff", **KEY, rows=[dict(e4=0)], threshold="5000")
        self.assertEqual((sample["different"], sample["flips"], sample["max_abs_delta"]), (1, 1, "9000"))
        self.assertEqual(self.review("approve", 1)["status"], "REGRESSION")
        self.assertFalse(guard.check(self.db, self.p)["passed"])

    def test_stale_worker_snapshot_and_missing_binding_cannot_be_approved(self):
        self.propose(sources=REFS[:1])
        self.review("approve", 1)
        baseline = guard.export(self.db, self.p)
        fid = self.db.execute("SELECT rowid FROM files WHERE project='demo' AND path='plan.py'").fetchone()[
            0
        ]
        for statement in [
            "UPDATE cx_analysis SET version=6 WHERE fid=?",
            "UPDATE files SET oid='unrelated' WHERE rowid=?",
        ]:
            with self.db:
                self.db.execute(statement, (fid,))
            self.assertEqual(self.op("", **KEY)["status"], "INCOMPLETE")
            self.assertFalse(self.op("_candidates", path="plan.py")["candidates"])
            self.assertFalse(self.op("_suggestions")["items"])
            self.assertFalse(guard.check(self.db, self.p, baseline)["passed"])
            with self.assertRaises(ValueError):
                self.review("approve", 2)
            self.assertEqual(self.refresh()["reindexed"], 1)
            self.assertTrue(guard.check(self.db, self.p)["passed"])
            fid = self.db.execute(
                "SELECT rowid FROM files WHERE project='demo' AND path='plan.py'"
            ).fetchone()[0]

    def test_temporary_provider_failure_retries_without_false_removal(self):
        self.propose(sources=REFS[:1])
        self.review("approve", 1)
        with patch("cortex.universal.worker.discover_masked", return_value=([], ["parse_failed"])):
            self.commit_files(**{"plan.py": PLAN.replace("100", "110")})
        self.assertEqual(self.op("", **KEY)["status"], "INCOMPLETE")
        self.assertNotEqual(self.op("_history", concept="yield_rate")["history"][0]["kind"], "removed")
        self.assertEqual(self.refresh()["reindexed"], 1)
        self.assertEqual(self.op("", **KEY)["status"], "REGRESSION")
        self.assertEqual(self.refresh()["reindexed"], 0)
        with patch("cortex.universal.worker.discover_masked", return_value=([], ["parse_failed"])):
            self.commit_files(**{"actual.py": ACTUAL.replace("100", "120")})
        self.commit_files(**{"unrelated.md": "# documentation"})
        self.assertIn("120", self.op("_candidates", path="actual.py")["candidates"][0]["expression"])

    def test_measurement_snapshot_is_separate_from_reviewed_reference(self):
        self.propose()
        self.review("exception", 1)
        self.commit_files(**{"plan.py": PLAN.replace("100", "110")})
        with self.db:
            registry.record_sample(self.db, self.p, **KEY, expected_sha=self.sha, version=2, rows=ROWS)
        event = self.op("_history", **KEY)["history"][0]["event"]
        self.assertEqual(registry.digest(event["observed"]), event["sample"]["signature"])
        self.assertIn("110", event["observed"][0]["expression"])
        self.assertIn("100", self.op("", **KEY)["reference"]["expression"])
        self.assertEqual(self.op("", **KEY)["status"], "REGRESSION")

    def test_living_history_and_scopes(self):
        initial = self.sha
        self.assertEqual(self.op("")["total"], 0)
        self.assertEqual(self.op("_suggestions")["items"][0]["variations"], 2)
        self.assertEqual(self.refresh()["reindexed"], 0)
        hints = registry.review_hints(self.db, self.p, question="inspect capacity", paths=["plan.py"])
        self.assertEqual(hints[0]["next"], "business_candidates")
        self.assertEqual(hints[0]["concept"], "yield_rate")
        evidence = self.op("_history", concept="Yield_Rate")["history"]
        self.assertEqual(len(evidence), 2)
        self.assertEqual({r["sha"] for r in evidence}, {self.sha})
        self.assertEqual(len(self.op("_candidates", path="plan.py")["candidates"]), 1)
        self.assertEqual(self.propose()["status"], "REVIEW")
        self.assertEqual(self.propose(scope="budget", sources=REFS[:1])["status"], "OBSERVED")
        self.assertEqual(self.op("")["total"], 2)
        self.assertEqual(self.op("", **KEY)["version"], 1)
        with self.assertRaises(ValueError):
            self.propose()
        self.commit_files(**{"actual.py": PLAN})
        self.assertEqual(self.op("", **KEY)["status"], "OBSERVED")
        evidence = self.op("_history", concept="yield_rate")["history"]
        self.assertEqual([r["kind"] for r in evidence[:2]], ["observed", "removed"])
        self.assertEqual(self.op("_history", **KEY)["history"][0]["sha"], initial)
        self.assertNotEqual(initial, self.sha)
        self.assertEqual(self.review("approve", 1)["status"], "APPROVED")
        self.assertFalse(guard.check(self.db, self.p)["passed"])  # second scope is still a draft
        self.commit_files(**{"actual.py": None})
        self.assertEqual(self.op("", **KEY)["status"], "INCOMPLETE")
        self.assertEqual(self.op("", concept="yield_rate", scope="budget")["status"], "OBSERVED")
        self.assertEqual(self.op("_history", concept="yield_rate")["history"][0]["kind"], "removed")

    def test_decision_turnover_and_incomplete_cohort(self):
        self.propose()
        cases = [dict(key="case_a", weight="500.30", inputs=ROWS[0]),
                 dict(key="case_b", weight="1.7", inputs=dict(output=82, capacity=100, downtime=-10)),
                 dict(key="case_c", weight="30", inputs=ROWS[2]),
                 dict(key="case_d", weight="0", inputs=ROWS[1])]
        opts: dict = dict(**KEY, rows=cases, threshold=80, exposure_unit="units")
        self.assertEqual(self.op("")["items"][0]["measurement"], "none")
        report = self.op("_diff", **opts)
        self.assertEqual(report["movement"], self.op("_diff", **{**opts, "rows": cases[::-1]})["movement"])
        self.assertEqual((report["flips"], report["movement"]["net"]), (2, 0))
        self.assertEqual(report["movement"]["exposure"], dict(unit="units", total="532", compared="502",
                         entered="500.3", exited="1.7", switched="502", above="0", below="0", unknown="30"))
        with self.db:
            registry.record_sample(self.db, self.p, expected_sha=self.sha, version=1, **opts)
        row = self.op("")["items"][0]
        self.assertEqual((row["measurement"], row["missing"], row["movement"]), ("partial", 1, report["movement"]))
        self.assertEqual((row["left_index"], row["right_index"]), (0, 1))
        self.assertNotIn("case_a", str(self.op("_history", **KEY)))
        self.assertNotIn("movement", str(registry.atlas_rows(self.db, self.p)))
        self.commit_files(**{"actual.py": PLAN})
        row = self.op("")["items"][0]
        self.assertEqual(row["measurement"], "stale")
        self.assertNotIn("movement", row)

    def test_reject_ambiguous_exposure(self):
        self.propose()
        case = dict(key="case_a", weight="0", inputs=ROWS[0])
        for rows in ([case, case], [dict(case, weight=-1)], [dict(case, weight=True)],
                     [dict(case, key=" ")], [dict(case, weight=None)], [ROWS[0]], [42]):
            with self.assertRaises(ValueError):
                self.op("_diff", **KEY, rows=rows, threshold=80, exposure_unit="units")
        with self.assertRaises(ValueError):
            self.op("_diff", **KEY, rows=[case], exposure_unit="units")
        with self.assertRaises(ValueError), self.db:
            registry.record_sample(self.db, self.p, **KEY, expected_sha=self.sha, version=1,
                                   rows=[case, case], threshold=80, exposure_unit="units")
        self.assertEqual(self.op("", **KEY)["version"], 1)

    def test_inputs_delta_and_recording(self):
        self.propose()
        result = self.op("_diff", **KEY, rows=ROWS, threshold="80")
        self.assertEqual(
            [result[k] for k in ("total", "compared", "missing", "different", "flips")], [4, 2, 2, 1, 1]
        )
        self.assertEqual(self.op("", **KEY)["version"], 1)
        with self.db:
            registry.record_sample(
                self.db, self.p, **KEY, expected_sha=self.sha, version=1, rows=ROWS, threshold="80"
            )
        result = self.op("", **KEY)
        self.assertEqual(result["status"], "CONFLICT")
        self.assertEqual(result["input_difference"], ["downtime"])
        self.assertNotIn("examples", result["impact"])
        self.assertEqual(registry.atlas_rows(self.db, self.p)["items"][0]["flips"], 1)
        self.assertNotIn(
            '"output":72', self.db.execute("SELECT body FROM biz_log WHERE version=2").fetchone()[0]
        )
        self.assertEqual(self.review("approve", 2)["status"], "REGRESSION")
        self.assertFalse(guard.check(self.db, self.p)["passed"])
        self.commit_files(**{"actual.py": PLAN})
        result = self.op("", **KEY)
        self.assertTrue(result["stale_sample"])
        self.assertIsNone(result["impact"])
        self.assertEqual(result["status"], "REGRESSION")
        self.assertEqual(self.review("approve", 3)["status"], "APPROVED")
        self.assertTrue(guard.check(self.db, self.p)["passed"])

    def test_exception_is_pinned_and_does_not_authorize_edits(self):
        self.propose()
        self.assertEqual(self.review("exception", 1)["status"], "EXCEPTION")
        baseline = guard.export(self.db, self.p)
        self.assertNotIn("Reviewer", str(baseline))
        self.assertTrue(guard.check(self.db, self.p, baseline)["passed"])
        with self.assertRaises(ValueError):
            self.propose(version=2, sources=REFS[:1])
        self.commit_files(**{"README.md": "unrelated"})
        self.assertTrue(guard.check(self.db, self.p, baseline)["passed"])
        self.commit_files(**{"actual.py": ACTUAL.replace("100", "110")})
        self.assertFalse(guard.check(self.db, self.p, baseline)["passed"])
        self.assertEqual(self.op("", **KEY)["status"], "REGRESSION")
        hint = self.op("", only_open=True)["items"][0]
        self.assertEqual(hint["status"], "REGRESSION")
        self.assertEqual(self.review("reopen", 2)["status"], "REVIEW")
        self.assertEqual(self.propose(version=3, sources=REFS[:1])["status"], "OBSERVED")
        history = self.op("_history", **KEY)["history"]
        self.assertEqual([e["kind"] for e in history], ["propose", "reopen", "exception", "propose"])

    def test_context_and_review_report_pinned_drift(self):
        self.propose()
        self.review("exception", 1)
        self.commit_files(**{"actual.py": ACTUAL.replace("100", "105")})
        result = call(self.db, "context", "demo", task="Inspect yield_rate", budget=4000)
        self.assertEqual(result["business"][0]["status"], "REGRESSION")
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))), 4000)
        review = call(self.db, "workbench", "demo", operation="review", params={"path": "actual.py"})
        self.assertEqual(review["change"]["business_snapshot"][0]["status"], "REGRESSION")
        (self.repo / "plan.py").write_text("pass\n", encoding="utf-8")
        result = call(self.db, "context", "demo", task="Inspect yield_rate", mode="overlay")
        self.assertEqual(result["business"][0]["status"], "INCOMPLETE")
        self.assertEqual(self.op("", **KEY)["status"], "REGRESSION")

    def test_aliases_and_external_evidence(self):
        self.commit_files(**{"usage.py": "def utilization(q, cap):\n    return q / cap * 100\n"})
        mapped = dict(path="usage.py", name="utilization", rename=dict(q="output", cap="capacity"))
        self.assertEqual(self.propose(sources=[REFS[0], mapped])["variations"], 1)
        other = dict(
            external="Legacy report section 3", revision="rev-1", expression="output / capacity * 100"
        )
        self.assertEqual(self.propose(sources=[REFS[0], other], version=1)["status"], "OBSERVED")
        self.review("approve", 2)
        self.assertFalse(guard.check(self.db, self.p)["passed"])
        with self.assertRaises(ValueError):
            guard.export(self.db, self.p)

    def test_unreliable_discovery_does_not_authorize_a_binding(self):
        tail = "".join(f"def rate{i}(x): return x + {i}\n" for i in range(90))
        self.commit_files(**{"plan.py": PLAN + tail})
        with self.assertRaises(ValueError):
            self.propose()

    def test_denials_and_privacy(self):
        for args in [
            dict(sources=[REFS[0], REFS[0]]),
            dict(expected_sha="HEAD"),
            dict(version=True),
            dict(sources=[dict(path="absent.py", name="yield_rate")]),
            dict(definition={}),
            dict(definition=dict(DEFINITION, purpose="api_key: sample")),
            dict(sources=[dict(REFS[0], rename=dict(output="capacity"))]),
        ]:
            with self.assertRaises(ValueError):
                self.propose(**args)
        with self.assertRaises(ValueError):
            guard.check(self.db, self.p)
        self.propose()
        with patch("sys.stdin", StringIO("yes\n")), self.assertRaises(ValueError):
            guard.decide(self.db, "demo", {})
        for suffix in ("_approve", "_decide", "_record", "_sample"):
            with self.assertRaises(ValueError):
                self.op(suffix)
        for baseline in (
            {},
            dict(format="business-v1", project="demo", rules=[]),
            dict(format="business-v1", project="other", rules=[{}]),
        ):
            with self.assertRaises(ValueError):
                guard.check(self.db, self.p, baseline)
        (self.repo / "plan.py").write_text(PLAN + "\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.propose(version=1)
        with self.assertRaises(ValueError):
            self.review("exception", 1)
        self.assertEqual(self.op("", **KEY)["version"], 1)
        self.commit_files(
            **{
                "example.md": "credentials:\n  -\n    value: |\n      @metric marker = numerator / denominator\n"
            }
        )
        self.assertFalse(self.op("_candidates", concept="marker")["candidates"])
        self.assertFalse(self.op("_history", concept="marker")["history"])
