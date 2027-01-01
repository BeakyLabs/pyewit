"""The isolated exporter, both image stores and provenance checks fail closed."""

import json
import os
import subprocess
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from test_distribution import SHA, fixture

from scripts import distribution as dist
from scripts import images
from scripts.scan import verify_scanned


class Images(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(chdir(self.root))
        self.enterContext(patch("builtins.print"))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "PYEWIT_IMAGE_PREFIX": "localhost/fixture",
                    "PYEWIT_VERSION": "0.3.0",
                    "PYEWIT_IMAGE_OUTPUT": "",
                },
            )
        )

    def test_isolated_export(self):
        info = {}
        archive = self.root / "build.tar"
        with patch.object(images, "command") as run:
            run.side_effect = [
                "",
                "Driver: docker-container\nBuildKit version: v0.35.1",
                "",
                "",
            ]
            with images.builder(info) as name:
                images.export(name, "platform", "local", archive, SHA, 100, "amd64")
            create, inspect, export, cleanup = [
                call.args for call in run.call_args_list
            ]
        self.assertIn("docker-container", create)
        self.assertNotIn("--use", create)
        self.assertIn("network=none", create)
        self.assertRegex(
            images.WORKER, r"^moby/buildkit:v0\.35\.1@sha256:[0-9a-f]{64}$"
        )
        self.assertIn("image=" + images.WORKER, create)
        self.assertIn("--bootstrap", inspect)
        self.assertEqual(export[export.index("--builder") + 1], name)
        self.assertIn("--no-cache", export)
        self.assertNotIn("--load", export)
        self.assertIn("SOURCE_DATE_EPOCH=100", export)
        output = export[export.index("--output") + 1].split(",")
        for field in ("type=docker", "rewrite-timestamp=true", f"dest={archive}"):
            self.assertIn(field, output)
        self.assertEqual(cleanup, ("docker", "buildx", "rm", name))
        archive.touch()
        with self.assertRaisesRegex(RuntimeError, "stale"):
            images.export(name, "platform", "local", archive, SHA, 100, "arm64")

    def test_wrong_builder_never_runs(self):
        for detail in (
            "Driver: docker\nBuildKit version: v0.35.1",
            "Driver: docker-container\nBuildKit version: v0.20.2",
        ):
            with patch.object(images, "command", side_effect=["", detail, ""]) as run:
                with (
                    self.assertRaisesRegex(RuntimeError, "unexpected builder"),
                    images.builder({}),
                ):
                    self.fail("untrusted builder")
                self.assertEqual(run.call_args.args[2], "rm")

    def simulate(self, fail_on=0):
        events = []
        Path("bin").mkdir()
        for role in images.ROLES:
            Path("bin", role).write_bytes(b"fixture")
        Path("web/dist").mkdir(parents=True)
        for file in ("Dockerfile", ".dockerignore"):
            Path(file).touch()

        def run(*args):
            if args[0] == "git":
                return SHA if args[1] == "rev-parse" else "100"
            if args[0] == "scripts/build.sh":
                events.append("compile")
            elif args[2] == "inspect" and args[1] == "buildx":
                return "Driver: docker-container\nBuildKit version: v0.35.1"
            elif args[2] == "build":
                events.append("export")
                if events.count("export") == fail_on:
                    raise subprocess.CalledProcessError(
                        1, "private-value", stderr="private-value"
                    )
                folder = Path(args[args.index("--output") + 1].split("dest=")[1]).parent
                image = args[-2].split("/")[-1].split(":")[0]
                fixture(folder, "arm64", image)
            elif args[2] == "load":
                events.append("load")
            elif args[2] == "inspect":
                events.append("inspect")
                image = args[-1].split("/")[-1].split(":")[0]
                return json.loads(
                    Path(str(events.count("compile")), image + ".json").read_bytes()
                )["id"]
            return ""

        with (
            patch.object(
                images, "environment", lambda d: d.update(architecture="arm64")
            ),
            patch.object(images, "command", run),
        ):
            if fail_on:
                with self.assertRaisesRegex(SystemExit, "export pyewit") as error:
                    images.run(True, self.root)
                self.assertNotIn("private-value", str(error.exception))
            else:
                images.run(True, self.root)
        return events

    def test_failed_second_export_does_not_use_previous_tag(self):
        events = self.simulate(5)
        self.assertEqual(
            events,
            ["compile"] + ["export", "load", "inspect"] * 4 + ["compile", "export"],
        )
        first, second = [Path(f"reports/images-{n}.json").read_text() for n in (1, 2)]
        self.assertNotIn("private-value", first + second)
        self.assertEqual(json.loads(first)["stage"], "complete")
        self.assertEqual(json.loads(second)["failure"], "CalledProcessError")
        self.assertEqual(set(json.loads(second)["images"]), set(dist.IMAGES))
        with self.assertRaisesRegex(RuntimeError, "unverified rebuild"):
            dist.checked_images(SHA)

    def test_first_export_failure(self):
        self.assertEqual(self.simulate(1), ["compile", "export"])
        self.assertEqual(
            json.loads(Path("reports/images-2.json").read_text())["stage"], "pending"
        )

    def test_two_builds_store_identity_and_tag_change(self):
        self.assertEqual(
            self.simulate(), (["compile"] + ["export", "load", "inspect"] * 4) * 2
        )
        ids = json.loads(Path("reports/tested-ids.json").read_text())
        with (
            patch.object(dist, "snapshot", return_value=ids),
            patch.object(dist, "native_arch", return_value="arm64"),
        ):
            tested = dist.checked_images(SHA)
            dist.pack(Path("2"), SHA)
            fixture(Path("2"), "arm64", "pyewit", content=b"other")
            with self.assertRaisesRegex(RuntimeError, "unexpected image ID"):
                dist.pack(Path("2"), SHA)
            ids["pyewit"] = dist.digest(b"replacement")
            with self.assertRaisesRegex(RuntimeError, "changed during preflight"):
                dist.checked_images(SHA)
        for image, record in tested.items():
            data, blobs = dist.native(Path("1", image + ".tar"), SHA, "arm64", image)
            for key in ("config", "manifest"):
                dist.verify_id(record[key], data, blobs)
            metadata = {"DiffIDs": record["diff_ids"], "ImageID": record["id"]}
            report = {
                "ArtifactName": f"localhost/fixture/{image}:0.3.0",
                "Metadata": metadata,
            }
            verify_scanned(report, record)
            for key in metadata:
                with self.assertRaises(ValueError):
                    verify_scanned(
                        report | {"Metadata": metadata | {key: None}}, record
                    )

    def test_layer_content_or_parent_timestamp_changes(self):
        def read(**kwargs):
            path = fixture(self.root, "arm64", "pyewit", **kwargs)
            record = {}
            dist.native(path, SHA, "arm64", "pyewit", epoch=100, evidence=record)
            return {"inputs": {}, "images": {"pyewit": record}}

        original = read()
        for changed in (read(content=b"other"), read(mtime=2)):
            with self.assertRaisesRegex(RuntimeError, "image changed.*diff_ids"):
                images.compare(original, changed)
        with self.assertRaisesRegex(RuntimeError, "timestamp"):
            read(mtime=101)
