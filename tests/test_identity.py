"""Check the active identity across release boundaries."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import git_lab

from scripts import distribution, identity, registry


class Identity(unittest.TestCase):
    def test_source_and_history(self):
        identity.tracked()
        identity.tracked("HEAD")
        self.assertEqual(len(identity.MANIFEST.read_text().splitlines()), 8)

    def test_real_candidates(self):
        prefix = "For"
        name = prefix + "gIA"
        org = "Fucin"
        retired = org + "a-labs"
        script = Path("scripts/identity.py").resolve()
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            git_lab.initialize(root)

            def git(*args):
                git_lab.verify(root)
                return git_lab.git(root, *args)

            def scan(*args):
                git_lab.verify(root)
                return subprocess.run(
                    [sys.executable, "-B", script, *args],
                    cwd=root,
                    env=git_lab.isolated(),
                    capture_output=True,
                    check=False,
                )

            shutil.copytree(identity.FIXTURE, root / identity.FIXTURE)
            (root / "tests").mkdir()
            shutil.copy(identity.MANIFEST, root / identity.MANIFEST)
            git("add", ".")
            self.assertEqual(scan("--index").returncode, 0)
            fixture = identity.FIXTURE / "001_global.sql"
            for filename, payload in (
                (".hidden/" + name + ".txt", b"clean"),
                ("README.md", retired.encode()),
                ("example.go", name.lower().encode()),
                (fixture, name.upper().encode()),
                ("raw.bin", b"\0" + retired.upper().encode()),
                ("scripts/identity.py", name.encode()),
            ):
                with self.subTest(path=filename):
                    path = root / filename
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(payload)
                    git("add", str(filename))
                    path.write_bytes(b"clean")
                    result = scan("--index")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"retired", result.stderr)
                    if filename == "README.md":
                        git(
                            "-c",
                            "user.name=Test",
                            "-c",
                            "user.email=t@example.invalid",
                            "commit",
                            "-qm",
                            "test input",
                        )
                        git("add", ".")
                        self.assertEqual(scan("--index").returncode, 0)
                        result = scan("--commit", "HEAD")
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(b"retired", result.stderr)
                    if filename == fixture:
                        git("add", str(filename))
                        self.assertIn(
                            b"changed migration fixture", scan("--index").stderr
                        )
                        shutil.copy(fixture, path)
                    else:
                        path.unlink()
                    git("add", "-A")
            (root / fixture).unlink()
            git("add", "-A")
            self.assertIn(b"missing or changed", scan("--index").stderr)

    def test_generated_names(self):
        product = b"Forg"
        suffix = b"IA"
        org = b"Fu"
        owner = org + b"cinaLabs"
        name = product + suffix
        for bad in (
            name.upper() + b"_VERSION",
            name.lower() + b"-runner",
            product + b'<span class="accent">' + suffix + b"</span>",
            org + b'cina" + "Labs',
            owner.lower(),
            b"go\x00" + name + b"\x00",
        ):
            with self.assertRaises(ValueError):
                identity.check("generated", bad)
        with self.assertRaises(ValueError):
            identity.check(owner.decode() + "/app", b"Pyewit")
        identity.check("pyewit", b"Pyewit by BeakyLabs")

    def test_publication_boundary(self):
        self.assertEqual(registry.REPO, "BeakyLabs/pyewit")
        self.assertEqual(registry.BRANCH, "develop/0.3.0")
        self.assertEqual(
            distribution.IMAGES,
            ("pyewit-gateway", "pyewit-runner", "pyewit-sandbox-manager", "pyewit"),
        )
        self.assertEqual(
            json.loads(Path("web/package.json").read_text())["name"], "@pyewit/web"
        )
        workflow = Path(".github/workflows/quality.yml").read_text()
        self.assertNotIn("packages:", workflow)
        self.assertNotIn("publish-development", workflow)
        self.assertEqual(workflow.count("github.repository == 'BeakyLabs/pyewit'"), 4)
        self.assertEqual(workflow.count("github.ref == 'refs/heads/develop/0.3.0'"), 4)
        self.assertEqual(workflow.count("github.event.repository.fork == false"), 4)
        self.assertEqual(workflow.count("github.event.deleted == false"), 4)
        sha = "a" * 64
        with patch.object(
            registry, "request", return_value=(200, {}, b'{"token":"fixture"}')
        ) as peer:
            for image in distribution.IMAGES:
                client = registry.Registry(image, "test", "", lambda: None)
                self.assertEqual(client.root, f"/v2/beakylabs/{image}/")
                self.assertEqual(
                    peer.call_args.args[3],
                    f"/token?service=ghcr.io&scope=repository:beakylabs/{image}:pull,push",
                )
                labels = distribution.annotations(sha, image)
                self.assertEqual(
                    labels["org.opencontainers.image.source"],
                    "https://github.com/BeakyLabs/pyewit",
                )
                self.assertEqual(labels["org.opencontainers.image.title"], image)
