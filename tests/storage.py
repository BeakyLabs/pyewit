"""Fault injection in disposable Compose projects only."""

import json
import secrets
import subprocess
from pathlib import Path

from postgres import IMAGE, docker, inspect, sql


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def host_mount(service, target, expected, read_only=False):
    mounts = [m for m in service.get("volumes", []) if m.get("target") == target]
    require(
        len(mounts) == 1
        and mounts[0]["type"] == "bind"
        and mounts[0]["source"] == expected
        and mounts[0].get("read_only", False) is read_only,
        "host bind mismatch",
    )


def volume(project, name, script, user="0:0"):
    source = f"{project}_{name}"
    require(
        project.startswith("pyewittest")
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
        name = "pyewit" + role + "data"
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
            db, "SELECT installation_id,key_version,key_check FROM pyewit.installation"
        ),
        volume(
            project,
            "pyewitkeys",
            "test $(stat -c %u:%a .) = 65532:700 && test $(stat -c %u:%a *.key) = 65532:400 && sha256sum *.key",
        ),
    )


def isolated(project, base, env, original):
    other = "pyewittest" + secrets.token_hex(7)
    first = env["PYEWIT_PROXY_NETWORK"]
    second = other + "-proxy"
    env = env | {"PYEWIT_PROXY_NETWORK": second}
    cmd = [other if arg == project else arg for arg in base]
    root = Path(base[-1]).parent
    network = root / "extra.json"
    network.write_text(
        json.dumps(
            {
                "services": {
                    "postgres": {"networks": {"default": {}}},
                    "pyewit-migrator": {"networks": {"default": {}}},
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
        for role in ["platform", "pyewit-migrator"]:
            require(
                env["PYEWIT_POSTGRES_PASSWORD"]
                not in str(inspect(run("ps", "-aq", role))["Config"]["Env"]),
                "manager leaked password",
            )
        require(
            all(a != b for a, b in zip(identity(other, db), original, strict=True)),
            "shared installation",
        )
        for store in ["pyewitappauth", "pyewitmigratorauth"]:
            require(
                volume(project, store, "sha256sum password")
                != volume(other, store, "sha256sum password"),
                "shared secret",
            )
    finally:
        run("down", "--volumes")


def faults(compose, project, db):
    checksum = sql(db, "SELECT checksum FROM pyewit.history WHERE version=1")
    sql(db, "UPDATE pyewit.history SET checksum='fault' WHERE version=1")

    def denied():
        result = compose("up", "--pull", "never", "-d", check=False)
        require(
            result.returncode and not compose("ps", "-q", "platform").stdout.strip(),
            "Platform started after failure",
        )
        job = inspect(compose("ps", "-aq", "pyewit-migrator").stdout.strip())
        require(job["State"]["ExitCode"] == 2, "expected migration failure")

    compose("down")
    denied()
    db = compose("ps", "-q", "postgres").stdout.strip()
    require(
        sql(db, "SELECT checksum FROM pyewit.history WHERE version=1") == "fault",
        "history rewritten",
    )
    sql(db, f"UPDATE pyewit.history SET checksum='{checksum}' WHERE version=1")
    compose("down")
    for store, damage, repair in [
        ("pyewitkeys", "mv *.key offline", "test ! -e *.key; mv offline keyname"),
        ("pyewitkeys", "chmod 755 .", "chmod 700 ."),
        ("pyewitkeys", "chmod 600 *.key", "chmod 400 *.key"),
        ("pyewitkeys", "chown 999:999 *.key", "chown 65532:65532 *.key"),
        ("pyewitkeys", "ln *.key duplicate", "unlink duplicate"),
        (
            "pyewitpostgresdata",
            "mv cluster/pyewit-storage offline",
            "test ! -e cluster/pyewit-storage; mv offline cluster/pyewit-storage",
        ),
        (
            "pyewitpostgresdata",
            "echo foreign-1 > cluster/pyewit-storage",
            "test $(cat cluster/pyewit-storage) = foreign-1; echo pyewit-v1 > cluster/pyewit-storage",
        ),
        ("pyewitpostgresdata", "chmod 750 cluster", "chmod 700 cluster"),
        ("pyewitpostgresdata", "chown 0 cluster", "chown 999 cluster"),
        (
            "pyewitappauth",
            "mv password offline",
            "test ! -e password; mv offline password",
        ),
        ("pyewitmigratorauth", "chmod 644 password", "chmod 640 password"),
        (
            "pyewitpostgresdata",
            "mv cluster/PG_VERSION offline",
            "test ! -e cluster/PG_VERSION; mv offline cluster/PG_VERSION",
        ),
    ]:
        key = volume(project, "pyewitkeys", "echo *.key")
        volume(project, store, damage)
        if store == "pyewitkeys":
            denied()
        else:
            result = compose("run", "--rm", "--no-deps", "postgres", check=False)
            require(
                result.returncode == 1
                and "storage incomplete or incompatible" in result.stderr,
                "damaged storage not diagnosed",
            )
        compose("down")
        volume(project, store, repair.replace("keyname", key))
    # Preserve the owner-only group mapping used by the official PostgreSQL image.
    volume(project, "pyewitpostgresdata", "chgrp 0 cluster")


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
                if k not in ("PYEWIT_IMAGE_PREFIX", "PYEWIT_VERSION")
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
            "PYEWIT_POSTGRES_PASSWORD",
            "PYEWIT_APP_PASSWORD",
            "PYEWIT_MIGRATOR_PASSWORD",
        ):
            if key in values:
                require(
                    service["environment"][key] == "masked",
                    "manager could replace blank value",
                )
        for secret, owner in [
            ("PYEWIT_POSTGRES_PASSWORD", "postgres"),
            ("PYEWIT_MIGRATOR_PASSWORD", "pyewit-migrator"),
            ("PYEWIT_APP_PASSWORD", "platform"),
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
                default
                == "ghcr.io/beakylabs/"
                + service["image"].rsplit("/", 1)[1].split(":")[0]
                + ":0.3.0"
                and service["pull_policy"] == "always",
                "default or pull policy",
            )
            require(
                service["read_only"]
                and service["cap_drop"] == ["ALL"]
                and not service.get("privileged"),
                "privilege boundary",
            )
        if name == "pyewit-migrator":
            require(service["restart"] == "no", "migrator restart policy")
    for key in [
        "PYEWIT_POSTGRES_PASSWORD",
        "PYEWIT_DB_ADDRESS",
        "PYEWIT_APP_PASSWORD",
        "PYEWIT_MIGRATOR_PASSWORD",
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
    if "PYEWIT_DB_CA_FILE" in values:
        for path in ("", "/test/alternative.pem"):
            clients = json.loads(
                compose(
                    "config",
                    "--format",
                    "json",
                    env_file=False,
                    settings=values | {"PYEWIT_DB_CA_FILE": path},
                ).stdout
            )["services"]
            for role in ("platform", "pyewit-migrator"):
                mounts = [
                    m
                    for m in clients[role]["volumes"]
                    if m["target"] == "/run/db/ca.pem"
                ]
                require(
                    len(mounts) == 1
                    and mounts[0]["type"] == "bind"
                    and mounts[0]["source"]
                    == (path or "/etc/ssl/certs/ca-certificates.crt")
                    and mounts[0].get("read_only") is True
                    and not mounts[0].get("bind", {}).get("create_host_path"),
                    "unsafe CA mount",
                )
    # Check the currently configurable host paths independently of the
    # container settings. A changed destination cannot prove a host override.
    hosts = {
        "PYEWIT_KEY_DIR": "/test/keys",
        "PYEWIT_POSTGRES_DIR": "/test/data",
        "PYEWIT_APP_CREDENTIAL_DIR": "/test/app",
        "PYEWIT_MIGRATOR_CREDENTIAL_DIR": "/test/migrator",
    }

    def override(settings):
        return json.loads(
            compose(
                "config", "--format", "json", env_file=False, settings=values | settings
            ).stdout
        )["services"]

    parsed = override(hosts)
    if "platform" in services:
        for role in ("platform", "pyewit-migrator"):
            host_mount(parsed[role], "/run/keys", "/test/keys", role == "platform")
    if "postgres" in services:
        host_mount(parsed["postgres"], "/var/lib/postgresql/data", "/test/data")
        for login, role in (("app", "platform"), ("migrator", "pyewit-migrator")):
            host_mount(parsed["postgres"], "/run/pyewit-" + login, "/test/" + login)
            host_mount(parsed[role], "/run/db", "/test/" + login, True)

    # These settings currently change only the in-container destinations.
    # The separate host acceptance probe reports the missing host origins.
    for role, key in (
        ("gateway", "GATEWAY_DATA"),
        ("runner", "RUNNER_DATA"),
        ("sandboxmanager", "SANDBOX_ROOT"),
    ):
        if role in services:
            path = "/test/" + role
            changed = override({"PYEWIT_" + key: path})
            (before,) = services[role]["volumes"]
            (after,) = changed[role]["volumes"]
            require(
                after == before | {"target": path},
                "unexpected change outside the container destination",
            )
