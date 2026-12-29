"""Run against synthetic, unexposed projects on a local Docker daemon."""

import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

from postgres import IMAGE, database, docker, inspect, reclaim, sql
from process import check_migrations, check_site

MIGRATOR = "forgia-migrator"
PACKAGES = {
    "full": {MIGRATOR, "platform", "postgres", "gateway", "runner", "sandboxmanager"},
    "platform": {MIGRATOR, "platform", "postgres"},
    "platform-external-db": {MIGRATOR, "platform"},
    "gateway": {"gateway"},
    "runner": {"runner", "sandboxmanager"},
    "node": {"gateway", "runner", "sandboxmanager"},
}
IMAGES = {
    MIGRATOR: "forgia",
    "platform": "forgia",
    "gateway": "forgia-gateway",
    "runner": "forgia-runner",
    "sandboxmanager": "forgia-sandbox-manager",
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def audit_network(state):
    pg = state["postgres"]
    (net,) = pg["NetworkSettings"]["Networks"].values()
    detail = json.loads(docker("network", "inspect", net["NetworkID"]))[0]
    require(
        detail["Internal"] and not pg["HostConfig"]["PortBindings"],
        "database network exposed",
    )
    require(
        set(detail["Containers"]) == {pg["Id"], state["platform"]["Id"]},
        "unexpected network member",
    )
    for role in ["gateway", "runner", "sandboxmanager"]:
        if role in state:
            probe = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "container:" + state[role]["Id"],
                    IMAGE,
                    "pg_isready",
                    "-t",
                    "1",
                    "-h",
                    net["IPAddress"],
                ],
                check=False,
                capture_output=True,
                timeout=20,
            )
            require(probe.returncode == 2, "unexpected access or invalid network probe")


def verify(package, directory, values, external=None):
    project = "forgiatest" + secrets.token_hex(7)
    base = ["docker", "compose", "-p", project, "-f", f"compose/{package}.yaml"]
    if external:
        (network,) = inspect(external)["NetworkSettings"]["Networks"]
        overlay = directory / "network.json"
        overlay.write_text(
            json.dumps({"networks": {"default": {"external": True, "name": network}}})
        )
        base.extend(["-f", str(overlay)])
    clean = {
        k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "FORGIA_"))
    }
    file = directory / ".env"
    file.write_text("".join(f"{key}={value}\n" for key, value in values.items()))

    def compose(*args, env_file=True, check=True, settings=values):
        env = clean if env_file else clean | settings
        return subprocess.run(
            base + ["--env-file", str(file) if env_file else os.devnull, *args],
            env=env,
            text=True,
            capture_output=True,
            check=check,
            timeout=150,
        )

    def state():
        ids = compose("ps", "-aq").stdout.split()
        require(len(ids) == len(PACKAGES[package]), f"{package} container count")
        return {
            item["Config"]["Labels"]["com.docker.compose.service"]: item
            for item in json.loads(subprocess.check_output(["docker", "inspect", *ids]))
        }

    def ready():
        for _ in range(60):
            snapshot = state()
            if all(
                (
                    item["State"]["Status"] == "exited"
                    and item["State"]["ExitCode"] == 0
                    and item["State"]["FinishedAt"]
                    <= snapshot["platform"]["State"]["StartedAt"]
                )
                if name == MIGRATOR
                else item["State"]["Running"]
                and (
                    item["State"]["Health"]["Status"] == "healthy"
                    if name == "postgres"
                    else (
                        "platform started "
                        if name == "platform"
                        else f"{name} started (process only)"
                    )
                    in compose("logs", name).stdout
                )
                for name, item in snapshot.items()
            ):
                return snapshot
            time.sleep(1)
        raise RuntimeError(f"{package}: readiness timeout")

    config = compose("config", "--format", "json").stdout
    require(
        json.loads(config)
        == json.loads(compose("config", "--format", "json", env_file=False).stdout),
        "ENV and file disagree",
    )
    services = json.loads(config)["services"]
    require(set(services) == PACKAGES[package], package)
    for name, service in services.items():
        require(not service.get("ports"), "unexpected host port")
        if name != "postgres":
            require(
                values["FORGIA_POSTGRES_PASSWORD"] not in json.dumps(service),
                "password exposure",
            )
            if name != MIGRATOR:
                require(
                    "migrator" not in json.dumps(service.get("volumes", []))
                    and values.get("FORGIA_MIGRATOR_PASSWORD", "unused-marker")
                    not in json.dumps(service),
                    "migration credential exposure",
                )
            expected = (
                values["FORGIA_IMAGE_PREFIX"]
                + "/"
                + IMAGES[name]
                + ":"
                + values["FORGIA_VERSION"]
            )
            require(service["image"] == expected, "image mismatch")
    if "platform" in services:
        for name, service in services.items():
            mounts = [
                v for v in service.get("volumes", []) if v["target"] == "/run/keys"
            ]
            if name in ("platform", MIGRATOR):
                require(
                    len(mounts) == 1
                    and bool(mounts[0].get("read_only")) == (name == "platform"),
                    "key boundary",
                )
            else:
                require(not mounts, "unrelated key mount")
        key = (
            "FORGIA_POSTGRES_PASSWORD"
            if "postgres" in services
            else "FORGIA_DB_ADDRESS"
        )
        failure = compose(
            "config", "-q", env_file=False, settings=values | {key: ""}, check=False
        )
        require(
            failure.returncode
            and key in failure.stderr
            and values["FORGIA_POSTGRES_PASSWORD"] not in failure.stderr,
            "unsafe configuration error",
        )
    try:
        # Only the public PostgreSQL dependency may need pulling on a clean host.
        if "postgres" in services:
            compose("pull", "--policy", "missing", "postgres")
        if external:
            failure = compose(
                "up",
                "--pull",
                "never",
                "-d",
                env_file=False,
                settings=values
                | {"FORGIA_MIGRATOR_PASSWORD": values["FORGIA_APP_PASSWORD"]},
                check=False,
            )
            require(
                failure.returncode
                and not compose("ps", "-q", "platform").stdout.strip(),
                "invalid credentials started Platform",
            )
            compose("down", "--volumes")
        compose("up", "--pull", "never", "-d", env_file=False)
        first = ready()
        db = external
        if "postgres" in first:
            audit_network(first)
            db = first["postgres"]["Id"]
        if db:
            address = next(
                iter(first["platform"]["NetworkSettings"]["Networks"].values())
            )["IPAddress"]
            check_site(address, 8080)
            require(
                first["platform"]["Config"]["User"] == "65532:65532"
                and first[MIGRATOR]["Image"] == first["platform"]["Image"],
                "image or user",
            )
            sql(
                db,
                "SET ROLE forgia_provision; INSERT INTO forgia.organizations(id) VALUES(1),(2); SELECT forgia.activate(1); SELECT forgia.activate(2)",
            )
            compose("stop")
            compose("up", "-d", "--pull", "never")
        else:
            compose("restart")
        second = ready()
        require(
            all(
                item["State"]["StartedAt"] != first[name]["State"]["StartedAt"]
                for name, item in second.items()
            ),
            "restart failed",
        )
        compose("up", "--pull", "never", "-d", "--force-recreate")
        final = ready()
        if db:
            db = external or final["postgres"]["Id"]
            require(
                sql(db, "SELECT count(*) FROM forgia.organizations WHERE state='ready'")
                == "2",
                "lost data",
            )
        for name, item in final.items():
            require(item["Id"] != first[name]["Id"], "recreation failed")
            require(
                sorted(item["Mounts"], key=str)
                == sorted(first[name]["Mounts"], key=str),
                "volume mismatch",
            )
        compose("stop")
        for name, item in state().items():
            require(
                item["State"]["Status"] == "exited" and item["State"]["ExitCode"] == 0,
                name,
            )
            if name not in ("postgres", MIGRATOR):
                require(
                    f"{name} stopped" in compose("logs", name).stdout,
                    "missing shutdown",
                )
        print(package, "OK", flush=True)
    finally:
        compose("down", "--volumes")
        if "platform" in services:
            reclaim(values["FORGIA_KEY_DIR"])
        if "postgres" in services:
            reclaim(values["FORGIA_POSTGRES_DIR"])


def external_tls(db, folder, ip=None):
    # The disposable server keeps its own private key. Only the public CA leaves it.
    name = inspect(db)["Name"].lstrip("/")
    docker(
        "exec",
        "-u",
        "postgres",
        db,
        "openssl",
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-x509",
        "-days",
        "1",
        "-subj",
        "/CN=" + name,
        "-addext",
        "subjectAltName=" + ("IP:" + ip if ip else "DNS:" + name),
        "-keyout",
        "/tmp/server.key",
        "-out",
        "/tmp/server.crt",
    )
    sql(
        db,
        "ALTER SYSTEM SET ssl_cert_file='/tmp/server.crt'; ALTER SYSTEM SET ssl_key_file='/tmp/server.key'; ALTER SYSTEM SET ssl='on'; SELECT pg_reload_conf()",
    )
    ca = folder / "ca.pem"
    ca.write_text(docker("exec", db, "cat", "/tmp/server.crt") + "\n")
    ca.chmod(0o644)
    require(sql(db, "SHOW ssl") == "on", "TLS unavailable")
    return {"FORGIA_DB_CA_FILE": str(ca), "FORGIA_DB_ADDRESS": name + ":5432"}


if __name__ == "__main__":
    check_migrations(Path("bin/platform").read_bytes())
    with tempfile.TemporaryDirectory() as temp:
        config = {
            "FORGIA_IMAGE_PREFIX": os.environ["FORGIA_IMAGE_PREFIX"],
            "FORGIA_VERSION": os.environ["FORGIA_VERSION"],
            "FORGIA_DB_ADDRESS": "db.example.invalid:5432",
            "FORGIA_POSTGRES_PASSWORD": secrets.token_hex(24),
            "FORGIA_GATEWAY_DATA": "/test/gateway",
            "FORGIA_RUNNER_DATA": "/test/runner",
            "FORGIA_SANDBOX_ROOT": "/test/sandboxes",
        }
        for variant, roles in PACKAGES.items():
            folder = Path(temp) / variant
            folder.mkdir()
            values = config | {"FORGIA_POSTGRES_DIR": str(folder / "data")}
            if "platform" in roles:
                keys = folder / "keys"
                keys.mkdir(mode=0o700)
                docker(
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--mount",
                    f"type=bind,src={keys},dst=/keys",
                    IMAGE,
                    "chown",
                    "65532:65532",
                    "/keys",
                )
                values["FORGIA_KEY_DIR"] = str(keys)
            if variant == "platform-external-db":
                with database(True) as (db, settings):
                    env = {
                        k: settings[k]
                        for k in (
                            "FORGIA_APP_PASSWORD",
                            "FORGIA_MIGRATOR_PASSWORD",
                        )
                    }
                    env.update(external_tls(db, folder))
                    verify(variant, folder, values | env, db)
            else:
                verify(variant, folder, values)
