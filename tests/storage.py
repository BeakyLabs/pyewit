"""Fault injection in disposable Compose projects only."""

import json
import secrets
import subprocess
from pathlib import Path

from postgres import IMAGE, docker, inspect, sql


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def volume(project, name, script, user="0:0"):
    source = f"{project}_{name}"
    require(
        project.startswith("forgiatest")
        and inspect(source)["Labels"]["com.docker.compose.project"] == project,
        "foreign fixture",
    )
    return docker(
        "run",
        "--rm",
        "--network",
        "none",
        "--user",
        user,
        "-v",
        source + ":/fixture",
        IMAGE,
        "sh",
        "-ec",
        "cd /fixture; " + script,
    )


def role_data(project, snapshot, initial):
    for role in {"gateway", "runner", "sandboxmanager"} & snapshot.keys():
        # These processes only validate their paths. Exercise actual writes as their UID.
        (mount,) = snapshot[role]["Mounts"]
        name = role + "data"
        require(mount["Name"] == project + "_" + name, "shared role volume")
        action = (
            "echo " + role + " > marker" if initial else "test $(cat marker) = " + role
        )
        volume(
            project,
            name,
            "test $(stat -c %u:%a .) = 65532:700 && " + action,
            "65532:65532",
        )


def identity(project, db):
    return (
        sql(
            db, "SELECT installation_id,key_version,key_check FROM forgia.installation"
        ),
        volume(
            project,
            "forgiakeys",
            "test $(stat -c %u:%a .) = 65532:700 && test $(stat -c %u:%a *.key) = 65532:600 && sha256sum *.key",
        ),
    )


def isolated(project, base, env, original):
    other = "forgiatest" + secrets.token_hex(7)
    first = env["FORGIA_PROXY_NETWORK"]
    second = other + "-proxy"
    env = env | {"FORGIA_PROXY_NETWORK": second}
    cmd = [other if arg == project else arg for arg in base]
    root = Path(base[-1]).parent
    network = root / "extra.json"
    network.write_text(
        json.dumps(
            {
                "services": {
                    "postgres": {"networks": {"default": {}}},
                    "forgia-migrator": {"networks": {"default": {}}},
                }
            }
        )
    )
    cmd.extend(["-f", str(root / "manager.json"), "-f", str(network)])

    def run(*args):
        return subprocess.run(
            cmd + ["--env-file", "/dev/null", *args],
            env=env,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        ).stdout.strip()

    try:
        run("up", "--pull", "never", "-d")
        db = run("ps", "-q", "postgres")
        other_platform = run("ps", "-q", "platform")
        for proxy, owner in [(first, project), (second, other)]:
            (detail,) = json.loads(docker("network", "inspect", proxy))
            (member,) = detail["Containers"]
            require(
                detail["Labels"]["com.docker.compose.project"] == owner
                and (member == other_platform) == (owner == other)
                and inspect(member)["Config"]["Labels"]["com.docker.compose.project"]
                == owner,
                "shared proxy network",
            )
        shared = inspect(db)["NetworkSettings"]["Networks"][other + "_default"]
        result = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                other + "_default",
                IMAGE,
                "pg_isready",
                "-t",
                "2",
                "-h",
                shared["IPAddress"],
            ],
            check=False,
            capture_output=True,
            timeout=20,
        )
        require(result.returncode == 2, "shared database listener")
        for role in ["platform", "forgia-migrator"]:
            require(
                env["FORGIA_POSTGRES_PASSWORD"]
                not in str(inspect(run("ps", "-aq", role))["Config"]["Env"]),
                "manager leaked password",
            )
        require(
            all(a != b for a, b in zip(identity(other, db), original, strict=True)),
            "shared installation",
        )
        for store in ["appauth", "migratorauth"]:
            require(
                volume(project, store, "sha256sum password")
                != volume(other, store, "sha256sum password"),
                "shared secret",
            )
    finally:
        run("down", "--volumes")


def faults(compose, project, db):
    checksum = sql(db, "SELECT checksum FROM forgia.history WHERE version=1")
    sql(db, "UPDATE forgia.history SET checksum='fault' WHERE version=1")

    def denied():
        result = compose("up", "--pull", "never", "-d", check=False)
        require(
            result.returncode and not compose("ps", "-q", "platform").stdout.strip(),
            "Platform started after failure",
        )
        job = inspect(compose("ps", "-aq", "forgia-migrator").stdout.strip())
        require(job["State"]["ExitCode"] == 2, "expected migration failure")

    compose("down")
    denied()
    db = compose("ps", "-q", "postgres").stdout.strip()
    require(
        sql(db, "SELECT checksum FROM forgia.history WHERE version=1") == "fault",
        "history rewritten",
    )
    sql(db, f"UPDATE forgia.history SET checksum='{checksum}' WHERE version=1")
    compose("down")
    for store, damage, repair in [
        ("forgiakeys", "mv *.key offline", "test ! -e *.key; mv offline keyname"),
        ("forgiakeys", "chmod 755 .", "chmod 700 ."),
        ("postgresdata", "chmod 750 cluster", "chmod 700 cluster"),
        ("postgresdata", "chown 0 cluster", "chown 999 cluster"),
        ("appauth", "mv password offline", "test ! -e password; mv offline password"),
        ("migratorauth", "chmod 644 password", "chmod 640 password"),
        (
            "postgresdata",
            "mv cluster/PG_VERSION offline",
            "test ! -e cluster/PG_VERSION; mv offline cluster/PG_VERSION",
        ),
    ]:
        key = volume(project, "forgiakeys", "echo *.key")
        volume(project, store, damage)
        if store == "forgiakeys":
            denied()
        else:
            result = compose("run", "--rm", "--no-deps", "postgres", check=False)
            require(result.returncode == 1, "damaged storage accepted")
        compose("down")
        volume(project, store, repair.replace("keyname", key))
    # Preserve the owner-only group mapping used by the previous bind package.
    volume(project, "postgresdata", "chgrp 0 cluster")


def configuration(compose, values, services, base, directory, clean):
    defaults = json.loads(
        compose(
            "config",
            "--format",
            "json",
            env_file=False,
            settings={
                k: v
                for k, v in values.items()
                if k not in ("FORGIA_IMAGE_PREFIX", "FORGIA_VERSION")
            },
        ).stdout
    )["services"]
    injected = directory / "manager.json"
    injected.write_text(
        json.dumps(
            {
                "services": {
                    name: {"env_file": [str(directory / ".env")]} for name in services
                }
            }
        )
    )
    resolved = json.loads(
        subprocess.check_output(
            [
                *base,
                "-f",
                str(injected),
                "--env-file",
                str(directory / ".env"),
                "config",
                "--format",
                "json",
            ],
            env=clean,
        )
    )["services"]
    for name, service in services.items():
        env = json.dumps(resolved[name]["environment"])
        for key in (
            "FORGIA_POSTGRES_PASSWORD",
            "FORGIA_APP_PASSWORD",
            "FORGIA_MIGRATOR_PASSWORD",
        ):
            if key in values:
                require(
                    service["environment"][key] == "masked",
                    "manager could replace blank value",
                )
        for secret, owner in [
            ("FORGIA_POSTGRES_PASSWORD", "postgres"),
            ("FORGIA_MIGRATOR_PASSWORD", "forgia-migrator"),
            ("FORGIA_APP_PASSWORD", "platform"),
        ]:
            if secret in values:
                require(
                    (values[secret] in env) == (name == owner),
                    "secret crossed boundary",
                )
        if name == "postgres":
            require(defaults[name]["image"] == IMAGE, "postgres override")
        else:
            default = defaults[name]["image"]
            require(
                default.startswith("ghcr.io/fucinalabs/")
                and default.endswith(":0.3.0")
                and service["pull_policy"] == "always",
                "default or pull policy",
            )
            require(
                service["read_only"]
                and service["cap_drop"] == ["ALL"]
                and not service.get("privileged"),
                "privilege boundary",
            )
        if name == "forgia-migrator":
            require(service["restart"] == "no", "migrator restart policy")
    for key in [
        "FORGIA_POSTGRES_PASSWORD",
        "FORGIA_DB_ADDRESS",
        "FORGIA_APP_PASSWORD",
        "FORGIA_MIGRATOR_PASSWORD",
    ]:
        if key in values:
            bad = compose(
                "config", "-q", env_file=False, settings=values | {key: ""}, check=False
            )
            require(
                bad.returncode
                and key in bad.stderr
                and not any(
                    v in bad.stderr for k, v in values.items() if k.endswith("PASSWORD")
                ),
                "unsafe required setting",
            )
    advanced = {
        "FORGIA_GATEWAY_DATA": "/test/gateway",
        "FORGIA_RUNNER_DATA": "/test/runner",
        "FORGIA_SANDBOX_ROOT": "/test/sandboxes",
        "FORGIA_KEY_DIR": "/test/keys",
        "FORGIA_POSTGRES_DIR": "/test/data",
        "FORGIA_APP_CREDENTIAL_DIR": "/test/data/app",
        "FORGIA_MIGRATOR_CREDENTIAL_DIR": "/test/data/migrator",
    }
    parsed = json.loads(
        compose(
            "config", "--format", "json", env_file=False, settings=values | advanced
        ).stdout
    )["services"]
    for service in parsed.values():
        for mount in service.get("volumes", []):
            if mount["target"] != "/run/db/ca.pem":
                require(
                    any(
                        mount.get(field, "").startswith("/test/")
                        for field in ("target", "source")
                    ),
                    "advanced volume ignored",
                )
