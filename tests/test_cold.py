"""Exercise the actual selector in a disposable non-shallow Git history."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import git_lab


class ColdJob(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        git_lab.initialize(self.root)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")

    def git(self, *args):
        git_lab.verify(self.root)
        return git_lab.git(self.root, *args)

    def change(self, name):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("a") as out:
            out.write("change\n")
        return self.commit()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "test")
        return self.git("rev-parse", "HEAD")

    def decision(self, event, base="", tip="", manual=False):
        data = {
            "before": base,
            "after": tip,
            "pull_request": {"base": {"sha": base}, "head": {"sha": tip}},
        }
        work = self.root / ".git"
        payload, output = work / "event", work / "output"
        payload.write_text(json.dumps(data))
        output.write_text("")
        subprocess.run(
            ["python3", "-B", Path("scripts/cold.py").resolve()],
            cwd=self.root,
            env=dict(
                git_lab.isolated(),
                GITHUB_EVENT_NAME=event,
                GITHUB_EVENT_PATH=str(payload),
                GITHUB_OUTPUT=str(output),
                GITHUB_SHA=tip,
                COLD_REQUEST=str(manual).lower(),
            ),
            check=True,
            stdout=subprocess.PIPE,
        )
        return dict(line.split("=") for line in output.read_text().splitlines())

    def test_ranges(self):
        a = self.change("docs/read me")
        b = self.change("scripts/setup.sh")
        c = self.change("scripts/setup.sh")
        self.git("mv", "scripts/setup.sh", "docs/old\nname")
        d = self.commit()
        e = self.change("docs/other")
        f = self.change(".githooks/pre-push")
        (self.root / ".githooks/pre-push").unlink()
        g = self.commit()
        for event in ("push", "pull_request"):
            for start, end in ((a, b), (b, c), (c, d), (f, g), (e, g), (a, e)):
                with self.subTest(event=event, start=start, end=end):
                    self.assertEqual(
                        self.decision(event, start, end)["reason"],
                        "setup-or-hook-dependency",
                    )
            self.assertEqual(self.decision(event, d, e)["run"], "false")
            for missing in ("0" * len(a), "1" * len(a), ""):
                self.assertEqual(
                    self.decision(event, missing, e),
                    {"run": "true", "reason": "unavailable-range"},
                )
        self.assertEqual(self.decision("push", g, b)["run"], "true")
        self.assertEqual(self.decision("workflow_dispatch", d, e, True)["run"], "true")
        self.assertEqual(self.decision("workflow_dispatch", a, b)["run"], "false")
        self.assertEqual(self.decision("schedule", a, b, True)["run"], "false")

    def test_workflow_routing(self):
        flow = Path(".github/workflows/quality.yml").read_text()
        ordinary, extra = flow.split("\n  select-cold:")
        self.assertIn("  verify:\n    runs-on:", ordinary)
        self.assertIn(
            "if: github.event_name == 'schedule'\n        run: scripts/secrets.sh history",
            ordinary,
        )
        self.assertIn(
            "Preflight including negative fixtures\n        if: github.event_name != 'schedule'",
            ordinary,
        )
        self.assertIn('scripts/quality.sh preflight "$base"', ordinary)
        self.assertNotIn("paths:", ordinary)
        self.assertNotIn("needs:", ordinary)
        self.assertIn("default: false", ordinary)
        self.assertIn("if: github.event_name != 'schedule'", extra)
        self.assertIn("!cancelled() && github.event_name != 'schedule'", extra)
        self.assertIn(
            "needs.select-cold.result != 'success' || needs.select-cold.outputs.run != 'false'",
            extra,
        )
        self.assertIn("selector-unavailable", extra)
        self.assertIn("python3 -B tests/environment.py --cold", extra)
        self.assertNotIn("continue-on-error", extra)
