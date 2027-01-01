"""Negative regressions for the resolved Compose and live network checks."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from proxy_network import check_live, topology

CONFIG = {
    "networks": {
        "default": {"name": "sample_default"},
        "database": {"name": "sample_database", "internal": True},
        "proxy": {"name": "edge"},
    },
    "services": {
        "platform": {
            "networks": {
                "default": None,
                "database": None,
                "proxy": {"aliases": ["edge-platform"]},
            }
        },
        "pyewit-migrator": {"networks": {"database": None}},
        "postgres": {"networks": {"database": None}},
        "runner": {"networks": {"default": None}},
    },
}


class ProxyNetwork(unittest.TestCase):
    def test_isolation_and_web_port(self):
        topology(CONFIG, "edge")
        for role in CONFIG["services"]:
            with self.subTest(role=role):
                exposed = deepcopy(CONFIG)
                service = exposed["services"][role]
                service["ports"] = [{"target": 8080, "published": "8080"}]
                with self.assertRaises(RuntimeError):
                    topology(exposed, "edge")
                del service["ports"]
                if role == "platform":
                    service["networks"]["proxy"]["aliases"] = ["platform"]
                else:
                    service["networks"]["proxy"] = None
                with self.assertRaises(RuntimeError):
                    topology(exposed, "edge")

    def test_mode_and_network_identity(self):
        with self.assertRaises(RuntimeError):
            topology(CONFIG, "edge", True)
        for key in ("default", "database"):
            changed = deepcopy(CONFIG)
            changed["networks"][key]["name"] = "edge"
            with self.assertRaises(RuntimeError):
                topology(changed, "edge")
        changed = deepcopy(CONFIG)
        changed["networks"]["database"]["internal"] = False
        with self.assertRaises(RuntimeError):
            topology(changed, "edge")

    def test_collisions_and_unexpected_endpoints(self):
        snapshot = {
            "platform": {
                "Id": "web",
                "HostConfig": {"PortBindings": {}},
                "NetworkSettings": {
                    "Networks": {"edge": {"NetworkID": "selected"}},
                    "Ports": {"8080/tcp": None},
                },
            }
        }
        detail = {
            "Id": "selected",
            "Labels": {"com.docker.compose.project": "sample"},
            "Containers": {"web": {}},
        }
        with patch("proxy_network.network", return_value=detail):
            self.assertEqual(check_live(snapshot, "edge", "sample"), "selected")
            with self.assertRaises(RuntimeError):
                check_live(snapshot, "edge", "other")
            detail["Containers"]["peer"] = {}
            with self.assertRaises(RuntimeError):
                check_live(snapshot, "edge", "sample")
            del detail["Containers"]["peer"]
            detail["Id"] = "replaced"
            with self.assertRaises(RuntimeError):
                check_live(snapshot, "edge", "sample")
