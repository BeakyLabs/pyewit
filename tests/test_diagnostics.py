"""Public failure records must remain useful without copying subprocess output."""

import json
import secrets
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path

import environment
import git_lab
import merge_scan
import negative
from diagnostics import capture


class Diagnostics(unittest.TestCase):
    def test_persistence_and_redaction(self):
        token = secrets.token_hex(18)
        marker = "PYEWIT_TEST_MARKER_" + "Z" * 24
        with tempfile.TemporaryDirectory() as output, chdir(output):
            with tempfile.TemporaryDirectory() as tree:
                root = Path(tree)
                script = root / "quality.sh"
                script.write_text(
                    '#!/bin/sh\necho "$1 $HOME"\necho "no leaks found"\necho "pyewit-stage=lint" >&2\n'
                    'echo "parallel golangci-lint is running" >&2\n'
                    + "echo "
                    + marker
                    + " >&2\nexit 9\n"
                )
                script.chmod(0o755)
                for case, call in (
                    ("negative", lambda: negative.command(root, script, token)),
                    (
                        "clean-merge-preflight",
                        lambda: merge_scan.scan(
                            root,
                            "outgoing",
                            {},
                            script,
                            token,
                            case="clean-merge-preflight",
                        ),
                    ),
                    (
                        "environment",
                        lambda: environment.command(root, root, script, token),
                    ),
                ):
                    with self.assertRaises(RuntimeError) as error:
                        call()
                    record = json.loads(str(error.exception))
                    self.assertEqual(record["test"], case)
                    self.assertEqual(record["exit_code"], 9)
                    self.assertEqual(record["tool"], "quality.sh")
                    self.assertEqual(record["stage"], "lint")
                    self.assertEqual(
                        "parallel golangci-lint is running", record["excerpt"]
                    )
                    self.assertLessEqual(len(record["excerpt"]), 200)
                    self.assertGreaterEqual(record["elapsed_ms"], 0)
                    self.assertTrue(record["run"] and record["sha"])
                with self.assertRaises(RuntimeError):
                    capture(root, [root / token], case="negative")
            data = next(Path("reports").glob("failure-*.jsonl")).read_text()
            self.assertEqual(len(data.splitlines()), 4)
            for hidden in (token, marker, tree, "HOME"):
                self.assertNotIn(hidden, data)

    def test_git_fixture_failure(self):
        with tempfile.TemporaryDirectory() as output, chdir(output):
            root = Path(output)
            git_lab.initialize(root)
            missing = "refs/heads/synthetic-missing-reference"
            with self.assertRaises(RuntimeError) as error:
                git_lab.git(root, "rev-parse", "--verify", missing)
            data = next(Path("reports").glob("failure-*.jsonl")).read_text()
            self.assertEqual(json.loads(data), json.loads(str(error.exception)))
            self.assertEqual(json.loads(data)["tool"], "git")
            for hidden in (missing, output):
                self.assertNotIn(hidden, data)

    def test_no_failure_output_on_success(self):
        self.assertEqual(
            capture(Path.cwd(), ["python3", "-c", "print(42)"], case="negative"), "42\n"
        )
