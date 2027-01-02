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
        name = role + "data"
        uid = {"gateway": 10002, "runner": 10003, "sandboxmanager": 10004}[role]
        (mount,) = [v for v in snapshot[role]["Mounts"] if v["RW"]]
        require(mount["Name"] == project + "_" + name, "shared role volume")
        action = (
            "echo " + role + " > marker" if initial else "test $(cat marker) = " + role
        )
        volume(
            project,
            name,
            f"test $(stat -c %u:%a .) = {uid}:700 && " + action,
            f"{uid}:{uid}",
        )


def identity(project, db):
    return (
        sql(
            db, "SELECT installation_id,key_version,key_check FROM pyewit.installation"
        ),
        volume(
            project,
            "platformkeys",
            "test $(stat -c %u:%a .) = 10001:700 && test $(stat -c %u:%a *.key) = 10001:400 && sha256sum *.key",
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
        for store in ["appauth", "migratorauth"]:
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

    def denied(failed="pyewit-migrator"):
        result = compose("up", "--pull", "never", "-d", check=False)
        require(
            result.returncode and not compose("ps", "-q", "platform").stdout.strip(),
            "Platform started after failure",
        )
        job = inspect(compose("ps", "-aq", failed).stdout.strip())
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
        ("platformkeys", "mv *.key offline", "test ! -e *.key; mv offline keyname"),
        ("platformkeys", "chmod 755 .", "chmod 700 ."),
        ("platformkeys", "chmod 600 *.key", "chmod 400 *.key"),
        ("platformkeys", "chown 999:999 *.key", "chown 10001:10001 *.key"),
        ("platformkeys", "ln *.key duplicate", "unlink duplicate"),
        (
            "cluster",
            "mv cluster/pyewit-storage offline",
            "test ! -e cluster/pyewit-storage; mv offline cluster/pyewit-storage",
        ),
        (
            "cluster",
            "cp -p cluster/pyewit-storage saved; echo foreign-1 > cluster/pyewit-storage",
            "test $(cat cluster/pyewit-storage) = foreign-1; mv saved cluster/pyewit-storage",
        ),
        ("cluster", "chmod 750 cluster", "chmod 700 cluster"),
        ("cluster", "chown 0 cluster", "chown 999 cluster"),
        (
            "appauth",
            "mv password offline",
            "test ! -e password; mv offline password",
        ),
        ("migratorauth", "chmod 644 password", "chmod 640 password"),
        (
            "cluster",
            "mv cluster/PG_VERSION offline",
            "test ! -e cluster/PG_VERSION; mv offline cluster/PG_VERSION",
        ),
    ]:
        key = volume(project, "platformkeys", "echo *.key")
        volume(project, store, damage)
        if store == "platformkeys":
            denied("storage-check")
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
    volume(project, "cluster", "chgrp 0 cluster")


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
            if key in values and (
                key.endswith("POSTGRES_PASSWORD") or "PYEWIT_DB_CA_FILE" in values
            ):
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
                    (values[secret] in env)
                    == (
                        name == owner
                        or (name == "platform-init" and owner == "pyewit-migrator")
                    ),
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
            for role in ("platform", "pyewit-migrator", "platform-init"):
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
    removed = (
        "KEY_DIR",
        "POSTGRES_DIR",
        "APP_CREDENTIAL_DIR",
        "MIGRATOR_CREDENTIAL_DIR",
        "GATEWAY_DATA",
        "GATEWAY_KEY_FILE",
        "RUNNER_DATA",
        "SANDBOX_ROOT",
        "DATA_ROOT",
        "PLATFORM_KEYS_DIR",
        "GATEWAY_KEYS_DIR",
        "GATEWAY_DIR",
        "RUNNER_DIR",
        "MANAGER_DIR",
    )
    settings = values | {"PYEWIT_" + k: "/test/" + k for k in removed}
    parsed = json.loads(
        compose("config", "--format", "json", env_file=False, settings=settings).stdout
    )
    require(
        services == parsed["services"], "obsolete settings changed the installation"
    )
