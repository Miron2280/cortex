import json
import subprocess as sp
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from cortex.business import guard
from cortex.index.store import project
from cortex.navigator import call
from tests.test_local import RepoCase


class Portable(RepoCase):
    def test_export_limit_is_exact_utf8_including_newline(self):
        from io import BytesIO, TextIOWrapper

        from cortex.business.catalog import pack

        data = {"title": "Я" * 10, "items": [{"k": 1, "v": 2}] * 10000, "tail": ""}
        data["tail"] = "x" * (999999 - len(pack(data).encode()))
        payload = guard.export_bytes(data)
        self.assertEqual(len(payload), 1000000)
        with patch("sys.stdin", TextIOWrapper(BytesIO(payload))):
            self.assertEqual(guard._stdin(), data)
        data["tail"] += "x"
        with self.assertRaises(ValueError):
            guard.export_bytes(data)

    def test_isolated_checkout_and_binding(self):
        data = self.repo.parent
        path = self.repo / "sample.py"
        path.write_text("def rate(q, cap): return q / cap * 100\n", encoding="utf-8")
        self.git("commit", "-qam", "update")
        initial = self.refresh()["sha"]
        key = dict(concept="utilization", scope="plan")
        body = dict(
            **key,
            version=0,
            expected_sha=initial,
            definition=dict(title="Capacity usage", purpose="Planning", unit="percent", grain="day"),
            sources=[dict(path="sample.py", name="rate")],
        )
        call(self.db, "workbench", "demo", operation="business_propose", params=body)
        opts: dict = dict(
            **key, version=1, expected_sha=initial, verdict="approve", owner="reviewer", reason="Known base"
        )
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value="no"),
            patch("builtins.print"),
            self.assertRaises(ValueError),
        ):
            guard.decide(self.db, "demo", opts)
        with self.db:
            guard._decision(self.db, project(self.db, "demo"), **opts)
        command = [
            sys.executable,
            "-X",
            "utf8",
            str(Path(__file__).resolve().parents[1] / "dev.py"),
            "--project",
            "demo",
            "--data",
        ]

        def cli(state, *args, raw="", expected=0):
            result = sp.run(
                [*command, str(state), *args], capture_output=True, encoding="utf-8", input=raw, timeout=40
            )
            self.assertEqual(result.returncode, expected, result.stderr)
            return result.stdout

        raw = cli(data, "business-export", initial)
        self.assertEqual(
            raw,
            json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n",
        )
        self.assertNotIn("q / cap", raw)
        self.assertNotIn("reviewer", raw)
        self.assertTrue(json.loads(cli(data, "business-check", initial))["passed"])
        self.assertEqual(
            cli(
                data,
                "business-decide",
                initial,
                "utilization",
                "plan",
                "2",
                "reopen",
                "reviewer",
                "Confirm",
                raw="yes\n",
                expected=2,
            ),
            "",
        )
        isolated = data / "ci"
        cli(isolated, "index", str(self.repo), initial)
        self.assertTrue(
            json.loads(cli(isolated, "business-check", initial, "--baseline", raw=raw))["passed"]
        )
        cli(isolated, "business-check", initial, "--baseline", raw="{}", expected=2)
        path.write_text("def rate(q, cap): return q / cap * 10\n", encoding="utf-8")
        cli(isolated, "business-check", initial, "--baseline", raw=raw, expected=2)
        self.git("commit", "-qam", "unexpected scale")
        sha = json.loads(cli(isolated, "index", str(self.repo), "HEAD"))["sha"]
        fail = json.loads(cli(isolated, "business-check", sha, "--baseline", raw=raw, expected=2))
        self.assertEqual(fail["failures"], [dict(**key, status="REGRESSION")])


if __name__ == "__main__":
    unittest.main()
