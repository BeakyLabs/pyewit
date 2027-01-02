"""Counterexamples for host and container path confusion."""

import unittest

from storage import host_mount


class Origins(unittest.TestCase):
    def test_only_the_expected_host_bind_passes(self):
        mount = {"type": "bind", "source": "/host", "target": "/data"}
        host_mount({"volumes": [mount]}, "/data", "/host")
        for patch in (
            {"type": "volume"},
            {"source": "/other", "target": "/host"},
            {"source": "/test/wrong"},
            {"target": "/test/wrong"},
            {"read_only": True},
        ):
            with (
                self.subTest(patch=patch),
                self.assertRaisesRegex(RuntimeError, "host bind"),
            ):
                host_mount({"volumes": [mount | patch]}, "/data", "/host")
        for mounts in ([], [mount, mount]):
            with self.assertRaises(RuntimeError):
                host_mount({"volumes": mounts}, "/data", "/host")
