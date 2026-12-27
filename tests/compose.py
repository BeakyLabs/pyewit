"""Run against synthetic, unexposed projects on a local Docker daemon."""

import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

PACKAGES = {
    "full": {"platform", "postgres", "gateway", "runner", "sandboxmanager"},
    "platform": {"platform", "postgres"},
    "platform-external-db": {"platform"},
    "gateway": {"gateway"},
    "runner": {"runner", "sandboxmanager"},
    "node": {"gateway", "runner", "sandboxmanager"},
}
IMAGES = {
    "platform": "forgia",
    "gateway": "forgia-gateway",
    "runner": "forgia-runner",
    "sandboxmanager": "forgia-sandbox-manager",
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def verify(package, directory, values):
    project = "forgiatest" + secrets.token_hex(7)
    base = ["docker", "compose", "-p", project, "-f", f"compose/{package}.yaml"]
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
                item["State"]["Running"]
                and (
                    item["State"]["Health"]["Status"] == "healthy"
                    if name == "postgres"
                    else f"{name} started (process only)"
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
            expected = (
                values["FORGIA_IMAGE_PREFIX"]
                + "/"
                + IMAGES[name]
                + ":"
                + values["FORGIA_VERSION"]
            )
            require(service["image"] == expected, "image mismatch")
    if "platform" in services:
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
        compose("up", "--pull", "never", "-d", env_file=False)
        first = ready()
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
        for name, item in final.items():
            require(item["Id"] != first[name]["Id"], "recreation failed")
            require(item["Mounts"] == first[name]["Mounts"], "volume mismatch")
        compose("stop")
        for name, item in state().items():
            require(
                item["State"]["Status"] == "exited" and item["State"]["ExitCode"] == 0,
                name,
            )
            if name != "postgres":
                require(
                    f"{name} stopped" in compose("logs", name).stdout,
                    "missing shutdown",
                )
        print(package, "OK", flush=True)
    finally:
        compose("down", "--volumes")


if __name__ == "__main__":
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
        for variant in PACKAGES:
            verify(variant, Path(temp), config)
