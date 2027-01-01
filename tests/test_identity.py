"""Check the active identity across release boundaries."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import distribution, identity, registry


class Identity(unittest.TestCase):
    def test_source_and_history(self):
        identity.tracked()
        for name in identity.ARCHIVE:
            path = identity.FIXTURE / name
            with self.assertRaises(ValueError):
                identity.check(str(path), path.read_bytes() + b"\n")
        adapter = "internal/platform/preview_test.go"
        with self.assertRaises(ValueError):
            identity.check(adapter, Path(adapter).read_bytes() * 2)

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
        predicate = (
            "github.event_name == 'push' && github.repository == 'BeakyLabs/pyewit' && "
            "github.ref == 'refs/heads/develop/0.3.0' && github.event.repository.fork == false "
            "&& github.event.deleted == false"
        )
        self.assertEqual(workflow.count(predicate), 4)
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
