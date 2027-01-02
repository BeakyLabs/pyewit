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


class Named(unittest.TestCase):
    def test_scoped_mounts(self):
        from copy import deepcopy

        from host_paths import ROLES, model, verify_model

        for package in ROLES:
            doc = model(package)
            verify_model(package, doc, "sample")
            for key in doc["volumes"]:
                for update in (
                    {"name": "global"},
                    {"external": True},
                    {"driver_opts": {"o": "bind"}},
                ):
                    bad = deepcopy(doc)
                    bad["volumes"][key].update(update)
                    with self.assertRaises(RuntimeError):
                        verify_model(package, bad, "sample")
            for role, service in doc["services"].items():
                for index, mount in enumerate(service["volumes"]):
                    changes = [
                        {"target": "/wrong"},
                        {"read_only": not mount.get("read_only", False)},
                    ]
                    if mount["type"] == "volume":
                        changes.extend(
                            (
                                {"type": "bind"},
                                {"source": "foreign"},
                                {"volume": {"nocopy": False}},
                            )
                        )
                    for change in changes:
                        bad = deepcopy(doc)
                        bad["services"][role]["volumes"][index].update(change)
                        with (
                            self.subTest(role=role, mount=index, mutation=change),
                            self.assertRaises(RuntimeError),
                        ):
                            verify_model(package, bad, "sample")
                if service.get("depends_on"):
                    bad = deepcopy(doc)
                    bad["services"][role]["depends_on"][
                        next(iter(service["depends_on"]))
                    ]["condition"] = "service_started"
                    with self.assertRaises(RuntimeError):
                        verify_model(package, bad, "sample")
