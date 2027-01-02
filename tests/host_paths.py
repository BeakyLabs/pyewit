"""Read the installed model independently of the packaging templates."""

import json
import os
import subprocess
from pathlib import Path

from storage import require

ROLES = {
    "full": "pgrm",
    "platform": "p",
    "platform-external-db": "p",
    "gateway": "g",
    "runner": "rm",
    "node": "grm",
}
USERS = {"platform": 10001, "gateway": 10002, "runner": 10003, "sandboxmanager": 10004}
GROUPS = {"p": "platform", "g": "gateway", "r": "runner", "m": "sandboxmanager"}
DATA = {"gateway": "gateway", "runner": "runner", "sandboxmanager": "sandboxes"}
PG = {
    "cluster": "/var/lib/postgresql/data",
    "appauth": "/run/pyewit-app",
    "migratorauth": "/run/pyewit-migrator",
}


def expected(package):
    roles = [GROUPS[k] for k in ROLES[package]]
    out = {}
    volumes = set()
    for role in roles:
        writer = out[role + "-init"] = {
            "membership": ("/storage/membership", role == roles[0])
        }
        reader = out[role] = {}
        if role in DATA:
            reader[role + "data"] = ("/var/lib/pyewit/" + DATA[role], True)
            writer[role + "data"] = ("/storage/" + role + "data", True)
        if role in {"gateway", "platform"}:
            reader[role + "keys"] = ("/run/secrets", False)
            for name in (role + "keys", role + "admin"):
                writer[name] = ("/storage/" + name, True)
        volumes.update(writer)
    if "platform" in roles:
        out["pyewit-migrator"] = {"platformkeys": ("/run/secrets", False)}
        if package != "platform-external-db":
            out["postgres"] = {k: (path, True) for k, path in PG.items()}
            volumes.update(PG)
        for name in ("platform", "pyewit-migrator", "platform-init"):
            if package == "platform-external-db":
                out[name]["ca"] = ("/run/db/ca.pem", False)
            else:
                login = "app" if name == "platform" else "migrator"
                out[name][login + "auth"] = ("/run/db", False)
    out["storage-check"] = {k: ("/check/" + k, False) for k in volumes}
    return out


def verify_model(package, doc, project):
    want = expected(package)
    volumes = doc["volumes"]
    require(set(volumes) == set(want["storage-check"]), "volume set")
    for key, v in volumes.items():
        require(
            v["name"] == project + "_" + key
            and not v.get("external")
            and not v.get("driver_opts")
            and v.get("driver", "local") == "local",
            "physical volume",
        )
    require(want.keys() == doc["services"].keys(), "service set")
    for name, s in doc["services"].items():
        mounts = s["volumes"]
        require(len(mounts) == len(want[name]), "mount count")
        for m in mounts:
            key = m["source"]
            if m["type"] == "bind":
                require(not m.get("bind", {}).get("create_host_path"), "CA creation")
                key = "ca"
            else:
                require(
                    m["type"] == "volume" and m.get("volume", {}).get("nocopy") is True,
                    "volume copy",
                )
            require(
                want[name].pop(key, None)
                == (m["target"], not m.get("read_only", False)),
                "mount boundary",
            )
        if name == "postgres":
            require(
                s["depends_on"]["storage-check"]["condition"]
                == "service_completed_successfully",
                "cluster gate",
            )
            continue
        if name in USERS or name == "pyewit-migrator":
            uid = USERS.get(name, 10001)
            require(
                s["user"] == f"{uid}:{uid}" and not s.get("cap_add"), "service user"
            )
        else:
            require(s["user"] == "0:0" and s["restart"] == "no", "temporary process")
        if name == "storage-check":
            require(
                s["network_mode"] == "none" and s["cap_add"] == ["DAC_OVERRIDE"],
                "offline check",
            )
            continue
        roles = [GROUPS[k] for k in ROLES[package]]
        parents = {r + "-init" for r in roles}
        if name == "platform":
            parents = {"pyewit-migrator"}
        if name.endswith("-init"):
            require(s["command"] == ["init", *roles], "membership roles")
            parents = {roles[0] + "-init"}
            if name == roles[0] + "-init":
                parents = {
                    "postgres" if "postgres" in doc["services"] else "storage-check"
                }
        require(set(s.get("depends_on", {})) == parents, "startup parents")
        for parent in parents:
            condition = (
                "service_healthy"
                if parent == "postgres"
                else "service_completed_successfully"
            )
            require(s["depends_on"][parent]["condition"] == condition, "startup gate")


def live_mounts(snapshot, doc):
    for name, item in snapshot.items():
        declared = doc["services"][name]
        actual = item["Mounts"]
        require(len(actual) == len(declared["volumes"]), "anonymous or missing mount")
        for m in declared["volumes"]:
            (found,) = [a for a in actual if a["Destination"] == m["target"]]
            source = (
                doc["volumes"][m["source"]]["name"]
                if m["type"] == "volume"
                else m["source"]
            )
            require(
                found["Type"] == m["type"]
                and found.get("Name", found["Source"]) == source
                and found["RW"] != m.get("read_only", False),
                "live mount",
            )
        if name != "postgres":
            require(item["Config"]["User"] == declared["user"], "actual user")


def model(package, overrides=None):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": "/nonexistent",
        "DOCKER_HOST": "unix:///nonexistent/docker.sock",
        "PYEWIT_PROXY_NETWORK": "sample",
        "PYEWIT_POSTGRES_PASSWORD": "sample",
        "PYEWIT_APP_PASSWORD": "sample-app",
        "PYEWIT_MIGRATOR_PASSWORD": "sample-migration",
        "PYEWIT_DB_ADDRESS": "example.invalid:5432",
    }
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "-p",
            "sample",
            "-f",
            "-",
            "config",
            "--no-path-resolution",
            "--format",
            "json",
        ],
        env=env | (overrides or {}),
        input=Path("compose", package + ".yaml").read_text(),
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    require(not result.stderr, "unexpected Compose warning")
    return json.loads(result.stdout)


if __name__ == "__main__":
    for package in ROLES:
        verify_model(package, model(package), "sample")
