"""Offline regressions for the two live Platform checks in Compose preflight."""

import io
import json
import tarfile
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, call, patch

from process import DENIED, path_key
from site_checks import check_platform, verify_sites

import compose

FIRST = "sha256:" + "1" * 64
FINAL = "sha256:" + "2" * 64
FONT = "/assets/font.woff2"
FILES = {"/": b"healthy", FONT: b"font", "/assets/site.js": b"script"}


def tree(directory_mode=0o555):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for path in [Path("web"), *sorted(Path("web").rglob("*"))]:
            entry = tarfile.TarInfo(path.as_posix())
            if path.is_dir():
                entry.type = tarfile.DIRTYPE
                entry.mode = directory_mode if path.name == "assets" else 0o755
                archive.addfile(entry)
            else:
                entry.mode = 0o444
                entry.size = path.stat().st_size
                archive.addfile(entry, io.BytesIO(path.read_bytes()))
    return stream.getvalue()


class Site(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.enterContext(chdir(work.name))
        Path("reports").mkdir()
        Path("web/dist/assets").mkdir(parents=True)
        for url, content in FILES.items():
            Path("web/dist" + (url if url != "/" else "/index.html")).write_bytes(
                content
            )
        self.copy = self.enterContext(
            patch("site_checks.subprocess.check_output", return_value=tree())
        )
        self.http = self.enterContext(patch("process.http.client.HTTPConnection"))

    def check(self, phase, *, font=(200, b"font"), package="full"):
        image, address = (
            (FIRST, "192.0.2.1") if phase == "first" else (FINAL, "192.0.2.2")
        )
        platform = {
            "Id": phase,
            "Image": image,
            "Config": {"User": "10001:10001", "Env": ["private-marker"]},
            "NetworkSettings": {
                "Networks": {
                    "database": {"IPAddress": "192.0.2.99"},
                    "proxy-test": {"IPAddress": address},
                }
            },
        }

        def response():
            method, url = self.http.return_value.request.call_args.args
            self.assertEqual(method, "GET")
            status, body = (
                font
                if url == FONT
                else ((200, FILES[url]) if url in FILES else (404, b"private-marker"))
            )
            result = Mock(status=status)
            result.read.return_value = body
            result.getheader.side_effect = {
                "Content-Security-Policy": "default-src 'self'",
                "X-Content-Type-Options": "nosniff",
            }.get
            return result

        self.http.return_value.getresponse.side_effect = response
        check_platform(package, phase, platform, {"Image": image}, "proxy-test")

    def test_both_images_and_all_packages(self):
        for package in ("full", "platform", "platform-external-db"):
            for phase in ("first", "final"):
                self.check(phase, package=package)
                self.assertEqual(
                    self.copy.call_args.args[0], ["docker", "cp", phase + ":/web", "-"]
                )
        self.assertEqual(
            self.http.call_args_list,
            [call("192.0.2.1", 8080, timeout=4), call("192.0.2.2", 8080, timeout=4)]
            * 3,
        )
        self.assertEqual(
            self.http.return_value.request.call_args_list,
            [call("GET", path) for path in (*FILES, *DENIED)] * 6,
        )
        verify_sites(Path("reports"), FINAL)
        with self.assertRaises(RuntimeError):
            verify_sites(Path("reports"), FIRST)
        Path("reports/site-platform-final.json").unlink()
        with self.assertRaises(FileNotFoundError):
            verify_sites(Path("reports"), FINAL)

    def test_candidate_only_defect_despite_healthy_root(self):
        self.check("first")
        for status in (200, 403):
            with (
                self.subTest(status=status),
                self.assertRaisesRegex(RuntimeError, "font.woff2"),
            ):
                self.check("final", font=(status, b"private-marker"))
            raw = Path("reports/site-full-final.json").read_text()
            self.assertNotIn("private-marker", raw)
            self.assertNotIn("192.0.2.", raw)
            report = json.loads(raw)
            self.assertEqual(report["stage"], "http")
            self.assertEqual(report["http"][path_key("/")]["status"], 200)
            self.assertEqual(report["http"][path_key(FONT)]["status"], status)
            self.http.return_value.close.assert_called()

    def test_unsearchable_fixture_directory(self):
        self.copy.return_value = tree(0o444)
        with self.assertRaisesRegex(RuntimeError, "font.woff2"):
            self.check("first", font=(403, b"private-marker"))
        report = json.loads(Path("reports/site-full-first.json").read_text())
        self.assertEqual(report["entries"]["web/dist/assets"]["mode"], "0o444")
        self.assertEqual(report["entries"][path_key(FONT)]["mode"], "0o444")
        with self.assertRaisesRegex(RuntimeError, "web directory"):
            self.check("first")

    def test_fixture_uses_isolated_export(self):
        def command(*args):
            if args[0] == "git":
                return "100"
            if args[2] == "inspect":
                return (
                    "Driver: docker-container\nBuildKit version: "
                    + compose.images.BUILDKIT
                )
            return ""

        with (
            patch.object(compose.images, "command", side_effect=command) as worker,
            patch.object(compose, "docker", return_value="local-fixture") as docker,
        ):
            builds = {}
            compose.build_fixtures(builds, "localhost/fixture", Path.cwd(), "1" * 64)
        self.assertEqual(set(builds), set(compose.IMAGES) - {compose.MIGRATOR})
        create = worker.call_args_list[1].args
        self.assertIn("image=" + compose.images.WORKER, create)
        name = create[create.index("--name") + 1]
        exports = [
            c.args
            for c in worker.call_args_list
            if c.args[:3] == ("docker", "buildx", "build")
        ]
        self.assertEqual(len(exports), 4)
        for args in exports:
            self.assertEqual(args[args.index("--builder") + 1], name)
            self.assertIn("VERSION=local-fixture", args)
            self.assertIn("--no-cache", args)
            self.assertIn(
                "rewrite-timestamp=true,dest=", args[args.index("--output") + 1]
            )
        self.assertEqual(
            sum(c.args[:2] == ("image", "load") for c in docker.call_args_list), 4
        )
