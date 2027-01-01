"""Offline publication policy. All artifacts, events and registries are local fixtures."""

import gzip
import io
import json
import re
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import distribution as dist
from scripts import registry
from scripts.scan import IMAGES

SHA = "1" * 64
TAG = "0.3.0-dev." + SHA


def fixture(root, arch, image, layer=None, *, content=b"test", mtime=1):
    root.mkdir(exist_ok=True)
    tag = f"localhost/fixture/{image}:0.3.0"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as data:
        file = tarfile.TarInfo("pyewit")
        file.size = len(content)
        file.mtime = mtime
        data.addfile(file, io.BytesIO(content))
    config = dist.encode(
        {
            "os": "linux",
            "architecture": arch,
            "history": [{"created_by": "fixture"}],
            "rootfs": {"diff_ids": [dist.digest(raw.getvalue())]},
            "config": {
                "User": "65532:65532",
                "Entrypoint": ["/pyewit"],
                "Cmd": ["serve"],
                "Labels": dist.annotations(SHA, image),
            },
        }
    )
    compressed = gzip.compress(layer or raw.getvalue(), mtime=0)
    manifest = dist.encode(
        {
            "schemaVersion": 2,
            "mediaType": dist.MANIFEST,
            "config": dist.descriptor(config, dist.OCI + "config.v1+json"),
            "layers": [dist.descriptor(compressed, dist.OCI + "layer.v1.tar+gzip")],
        }
    )
    index = {"manifests": [dist.descriptor(manifest, dist.MANIFEST)]}
    index["manifests"][0]["annotations"] = {"io.containerd.image.name": tag}
    cfg = dist.blobpath(dist.digest(config))
    path_layer = dist.blobpath(dist.digest(compressed))
    row = {"RepoTags": [tag], "Config": cfg, "Layers": [path_layer]}
    path = root / (image + ".tar")
    with tarfile.open(path, "w") as archive:
        for name, value in [
            ("manifest.json", dist.encode([row])),
            ("index.json", dist.encode(index)),
            (dist.blobpath(dist.digest(manifest)), manifest),
            (cfg, config),
            (path_layer, compressed),
        ]:
            info = tarfile.TarInfo(name)
            info.size = len(value)
            archive.addfile(info, io.BytesIO(value))
    (root / (image + ".json")).write_bytes(
        dist.encode(
            {
                "id": dist.digest(config),
                "archive": dist.digest(path.read_bytes()),
                "manifest": dist.digest(manifest),
            }
        )
    )
    return path


class Memory:
    def __init__(self):
        self.items = {}
        self.writes = []
        self.fail = None

    def read(self, ref):
        return self.items.get(ref)

    def put(self, ref, data, media):
        if ref == self.fail:
            raise RuntimeError("interrupted")
        self.writes.append(ref)
        self.items[ref] = data

    def blob(self, data):
        self.items[dist.digest(data)] = data


class Publication(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        for image in dist.IMAGES:
            for arch in dist.ARCHES:
                fixture(self.root / arch, arch, image)
        self.images = dist.bundle(self.root, SHA)
        self.clients = {image: Memory() for image in dist.IMAGES}

    def publish(self, check=lambda: None):
        with patch("builtins.print"):
            dist.promote(self.images, SHA, self.clients, check)

    def test_complete_replay_and_conflict(self):
        self.publish()
        self.publish()
        self.assertEqual(set(dist.IMAGES), set(IMAGES))
        for client in self.clients.values():
            self.assertEqual(client.writes[2:], [TAG, "develop"])
            index = json.loads(client.items[TAG])
            self.assertEqual(
                index["annotations"]["org.opencontainers.image.revision"], SHA
            )
            self.assertEqual(
                [m["platform"]["architecture"] for m in index["manifests"]],
                list(dist.ARCHES),
            )
            self.assertEqual(client.items[TAG], client.items["develop"])
        self.clients["pyewit"].items[TAG] = b"different"
        with self.assertRaisesRegex(RuntimeError, "conflict"):
            self.publish()
        self.assertEqual(self.clients["pyewit"].items[TAG], b"different")

    def test_interruption_then_retry(self):
        client = self.clients["pyewit"]
        client.fail = TAG
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.publish()
        self.assertFalse(any(c.read("develop") for c in self.clients.values()))
        client.fail = "develop"
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.publish()
        self.assertTrue(all(c.read(TAG) for c in self.clients.values()))
        client.fail = None
        self.publish()
        self.assertTrue(
            all(
                c.writes.count(TAG) == 1 and c.writes.count("develop") == 1
                for c in self.clients.values()
            )
        )

    def test_newer_push(self):
        def changed():
            if self.clients["pyewit"].read(TAG):
                raise RuntimeError("superseded")

        with self.assertRaisesRegex(RuntimeError, "superseded"):
            self.publish(changed)
        self.assertFalse(any(c.read("develop") for c in self.clients.values()))
        with (
            patch(
                "scripts.registry.request",
                return_value=(
                    200,
                    {},
                    dist.encode(
                        {
                            "ref": "refs/heads/" + dist.BRANCH,
                            "object": {"sha": "2" * 64},
                        }
                    ),
                ),
            ),
            self.assertRaisesRegex(RuntimeError, "superseded"),
        ):
            registry.current("", SHA)

    def test_invalid_builds(self):
        with self.assertRaisesRegex(RuntimeError, "metadata"):
            dist.bundle(self.root, "2" * 64)
        root = self.root / "arm64"
        fixture(root, "amd64", "pyewit")
        with self.assertRaisesRegex(RuntimeError, "platform"):
            dist.bundle(self.root, SHA)
        fixture(root, "arm64", "pyewit", b"modified")
        with self.assertRaisesRegex(RuntimeError, "layer"):
            dist.bundle(self.root, SHA)
        path = root / "pyewit.tar"
        path.write_bytes(b"bad")
        with self.assertRaisesRegex(RuntimeError, "archive"):
            dist.bundle(self.root, SHA)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            dist.bundle(self.root, SHA)
        del self.images["pyewit"]
        with self.assertRaisesRegex(RuntimeError, "missing"):
            self.publish()

    def test_event(self):
        env = {
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REPOSITORY": dist.REPO,
            "GITHUB_REF": "refs/heads/" + dist.BRANCH,
            "GITHUB_SHA": SHA,
        }
        event = {
            "after": SHA,
            "deleted": False,
            "repository": {"fork": False, "full_name": dist.REPO},
        }
        self.assertTrue(dist.trusted(env, event, SHA))
        for name in (
            "schedule",
            "workflow_dispatch",
            "pull_request",
            "pull_request_target",
        ):
            self.assertFalse(
                dist.trusted(env | {"GITHUB_EVENT_NAME": name}, event, SHA)
            )
        for key in ("GITHUB_REPOSITORY", "GITHUB_REF", "GITHUB_SHA"):
            self.assertFalse(dist.trusted(env | {key: "other"}, event, SHA))
        for change in (
            {"after": "other"},
            {"deleted": True},
            {"repository": {"fork": True, "full_name": dist.REPO}},
            {"repository": {"fork": False, "full_name": "other/pyewit"}},
            {"repository": {"fork": False, "full_name": "BeakyLabs/other"}},
        ):
            self.assertFalse(dist.trusted(env, event | change, SHA))

    def test_no_redirect_or_false_confirmation(self):
        with patch("scripts.registry.request", return_value=(200, {}, b'{"token":""}')):
            client = registry.Registry("pyewit", "", "", lambda: None)
        with (
            patch.object(
                client,
                "call",
                side_effect=[
                    (404, {}, b""),
                    (202, {"Location": "https://other.invalid/uploads/1"}, b""),
                ],
            ),
            self.assertRaisesRegex(RuntimeError, "location"),
        ):
            client.blob(b"probe")
        with (
            patch.object(
                client,
                "call",
                return_value=(200, {"Docker-Content-Digest": "invalid"}, b""),
            ),
            self.assertRaisesRegex(RuntimeError, "digest"),
        ):
            client.read(TAG)

    def test_workflow(self):
        flow = Path(".github/workflows/quality.yml").read_text()
        verify, publish = flow.split("\n  publish-development:")
        self.assertNotIn(": write", verify)
        self.assertEqual(flow.count(": write"), 1)
        self.assertIn("packages: write", publish)
        self.assertNotIn("secrets.", publish)
        self.assertEqual(
            flow.count("persist-credentials: false"), flow.count("actions/checkout@")
        )
        for ref in re.findall(r"uses: (\S+)", flow):
            self.assertRegex(
                ref,
                r"^actions/(checkout|download-artifact|upload-artifact)@[a-f0-9]{40}$",
            )
        self.assertIn('["amd64","arm64"]', verify)
        self.assertIn("ubuntu-24.04-arm", verify)
        for condition in [
            "!cancelled()",
            "github.event_name == 'push'",
            "github.repository == 'BeakyLabs/pyewit'",
            "github.ref == 'refs/heads/develop/0.3.0'",
            "github.event.repository.fork == false",
            "github.event.deleted == false",
            "needs.verify.result == 'success'",
            "needs.select-cold.result == 'success'",
            "needs.select-cold.outputs.run == 'true' && needs.cold-setup-amd64.result == 'success'",
            "needs.select-cold.outputs.run == 'false' && needs.cold-setup-amd64.result == 'skipped'",
            "group: pyewit-ghcr-development",
            "cancel-in-progress: false",
        ]:
            self.assertIn(condition, publish)
