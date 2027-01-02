"""Disposable PostgreSQL on a private bridge. No host port, ambient DB or shared data."""

import contextlib
import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

IMAGE = "postgres:17-bookworm"


def docker(*args, env=None, data=None):
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        check=True,
        text=True,
        env=env,
        input=data,
        timeout=160,
    ).stdout.strip()


def inspect(container):
    return json.loads(docker("inspect", container))[0]


def sql(container, statement):
    return docker(
        "exec",
        "-i",
        container,
        "psql",
        "-XAtq",
        "-U",
        "postgres",
        "-d",
        "pyewit",
        "-v",
        "ON_ERROR_STOP=1",
        data=statement,
    )


def clean_env():
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("COMPOSE_", "PYEWIT_", "POSTGRES_", "PG"))
    }


def reclaim(directory):
    # Only the fresh private fixture mounted here, after the database stops.
    docker(
        "run",
        "--rm",
        "--network",
        "none",
        "--mount",
        f"type=bind,src={directory},dst=/fixture",
        IMAGE,
        "chown",
        "-R",
        f"{os.getuid()}:{os.getgid()}",
        "/fixture",
    )


@contextlib.contextmanager
def database(external):
    project = "pyewitpg" + secrets.token_hex(8)
    password = secrets.token_hex(24)
    with tempfile.TemporaryDirectory() as work:
        env = clean_env() | {
            "PYEWIT_POSTGRES_PASSWORD": password,
            "PYEWIT_POSTGRES_DIR": work,
            "PYEWIT_PROXY_NETWORK": project + "-proxy",
        }
        base = (
            "compose",
            "--env-file",
            os.devnull,
            "-p",
            project,
            "-f",
            "compose/platform.yaml",
        )
        try:
            if external:
                docker("network", "create", "--internal", project)
                db = docker(
                    "run",
                    "--name",
                    project,
                    "--network",
                    project,
                    "-d",
                    "--tmpfs",
                    "/var/lib/postgresql/data:rw,size=1g",
                    "-e",
                    "POSTGRES_PASSWORD",
                    "-e",
                    "POSTGRES_DB=pyewit",
                    IMAGE,
                    "postgres",
                    "-c",
                    "max_prepared_transactions=8",
                    env=env | {"POSTGRES_PASSWORD": password},
                )
            else:
                docker(*base, "up", "--wait", "postgres", env=env)
                db = docker(*base, "ps", "-q", "postgres", env=env)
            for _ in range(90):
                if inspect(db)["State"]["Running"]:
                    try:
                        docker(
                            "exec",
                            db,
                            "pg_isready",
                            "-h",
                            "127.0.0.1",
                            "-U",
                            "postgres",
                            "-d",
                            "pyewit",
                        )
                        break
                    except subprocess.CalledProcessError:
                        time.sleep(0.25)
            else:
                raise RuntimeError("PostgreSQL failed to start")
            settings = {"PYEWIT_DB_TLS": "disable", "PYEWIT_TEST_ADMIN": password}
            if external:
                bootstrap = Path("compose/bootstrap.sql").read_text()
                sql(db, "CREATE TABLE public.foreign_state AS SELECT 17 AS value")
                try:
                    sql(db, bootstrap)
                except subprocess.CalledProcessError as e:
                    if "empty dedicated database" not in e.stderr:
                        raise
                else:
                    raise RuntimeError("foreign database initialized")
                if sql(db, "SELECT value FROM public.foreign_state") != "17":
                    raise RuntimeError("foreign data changed")
                sql(db, "DROP TABLE public.foreign_state")
                sql(db, bootstrap)
                for role in ["app", "migrator"]:
                    secret = secrets.token_hex(24)
                    sql(db, f"ALTER ROLE pyewit_{role} PASSWORD '{secret}'")
                    settings[f"PYEWIT_{role.upper()}_PASSWORD"] = secret
            else:
                for role in ["app", "migrator"]:
                    settings[f"PYEWIT_{role.upper()}_PASSWORD"] = docker(
                        "exec", db, "cat", f"/run/pyewit-{role}/password"
                    )
            for role in ["provision", "scheduler"]:
                secret = secrets.token_hex(24)
                sql(db, f"ALTER ROLE pyewit_{role} PASSWORD '{secret}'")
                settings[f"PYEWIT_{role.upper()}_PASSWORD"] = secret
            (net,) = inspect(db)["NetworkSettings"]["Networks"].values()
            settings["PYEWIT_DB_ADDRESS"] = net["IPAddress"] + ":5432"
            if not external:
                sql(db, "ALTER SYSTEM SET max_prepared_transactions=8")
                docker("restart", db)
            for _ in range(90):
                try:
                    if sql(db, "SHOW max_prepared_transactions") == "8":
                        break
                except subprocess.CalledProcessError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("2PC fixture unavailable")
            with tempfile.TemporaryDirectory() as keys:
                yield db, settings | {"PYEWIT_KEY_DIR": keys}
        finally:
            if external:
                try:
                    docker("rm", "-f", project)
                finally:
                    docker("network", "rm", project)
            else:
                docker(*base, "down", "--volumes", env=env)
                reclaim(work)


def integration_suite(binary, env, work, run):
    instrumented = "OBSERVED" in env
    exe = work / "postgres-test"
    options = [] if instrumented else ["-cover", "-covermode=set"]
    args = [] if instrumented else ["-test.gocoverdir=" + env["GOCOVERDIR"]]
    run(
        "go",
        "test",
        "-buildvcs=false",
        "-c",
        "-o",
        exe,
        *options,
        "./internal/platform",
        cwd=work if instrumented else Path.cwd(),
    )
    for scenario in ("previews", "ordinary", "revoked", ""):
        test_cluster(binary, env, work, exe, args, scenario)


def test_cluster(binary, env, work, exe, args, scenario):
    from process import lifecycle, reject

    instrumented = "OBSERVED" in env
    with database(instrumented) as (db, settings):
        if instrumented:
            from compose import external_tls

            tls = external_tls(db, work, settings["PYEWIT_DB_ADDRESS"].split(":")[0])
            settings.update(
                PYEWIT_DB_TLS="verify-full", PYEWIT_DB_CA=tls["PYEWIT_DB_CA_FILE"]
            )
        settings["PYEWIT_TEST_SERVER"] = str(binary)
        upgrade = (
            ["-test.v", "-test.run=^TestUpgrade$", f"-scenario={scenario}"]
            if scenario
            else []
        )
        result = subprocess.run(
            [exe, "-postgres", *args, *upgrade, "-test.timeout=120s"],
            env=env | settings,
            capture_output=True,
            check=False,
        )
        dump = docker(
            "exec", db, "pg_dump", "-U", "postgres", "-d", "pyewit", "--schema=pyewit"
        )
        log = subprocess.run(
            ["docker", "logs", db],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=True,
        )
        audit = dump.encode() + log.stdout + result.stdout + result.stderr
        for key in Path(settings["PYEWIT_KEY_DIR"]).glob("*.key"):
            material = key.read_bytes()
            if material in audit or material.hex().encode() in audit:
                raise RuntimeError("key exposure")
        if b"tenant-login-" in audit or b"obsolete-" in audit:
            raise RuntimeError("clear login exposure")
        if result.returncode:
            import re

            for line in (result.stdout + result.stderr).splitlines():
                match = re.search(rb"([a-z_]+[.]go:[0-9]+):", line)
                if match:
                    print(match[1].decode() + ": failed")
            raise RuntimeError("database integration failed")
        if scenario and b"--- PASS: TestUpgrade " not in result.stdout:
            raise RuntimeError("upgrade test did not run")
        if scenario == "previews":
            if b"back up the new version" in audit or any(
                Path(settings["PYEWIT_KEY_DIR"]).iterdir()
            ):
                raise RuntimeError("unexpected key initialization")
            return
        if b"back up the new version" not in audit:
            raise RuntimeError("missing backup reminder")
        if scenario:
            return
        base = env | {
            "PYEWIT_KEY_DIR": settings["PYEWIT_KEY_DIR"],
            "PYEWIT_DB_ADDRESS": settings["PYEWIT_DB_ADDRESS"],
            "PYEWIT_DB_TLS": settings["PYEWIT_DB_TLS"],
            "PYEWIT_DB_CA": settings.get("PYEWIT_DB_CA", ""),
        }
        app = base | {"PYEWIT_DB_PASSWORD": settings["PYEWIT_APP_PASSWORD"]}
        reject(binary, ["migrate"], app, "database")
        path = work / "login"
        path.write_text(settings["PYEWIT_MIGRATOR_PASSWORD"])
        migrate = base | {"PYEWIT_DB_PASSWORD_FILE": str(path)}
        subprocess.run([binary, "migrate"], env=migrate, check=True)
        sql(db, "CREATE DATABASE recovery")
        docker(
            "exec",
            "-i",
            db,
            "psql",
            "-Xq",
            "-U",
            "postgres",
            "-d",
            "recovery",
            "-v",
            "ON_ERROR_STOP=1",
            data=dump,
        )
        subprocess.run(
            [binary, "migrate"],
            env=migrate | {"PYEWIT_MASTER_ROTATE_FROM": "2"},
            check=True,
        )
        if sql(db, "SELECT key_version FROM pyewit.installation") != "2":
            raise RuntimeError("an environment value triggered key rotation")
        subprocess.run(
            [exe, "-postgres", *args, "-test.run=^TestRestored$"],
            env=env | settings | {"PYEWIT_TEST_RESTORE": "yes"},
            check=True,
        )
        reject(
            binary,
            ["serve"],
            app | {"PYEWIT_WEB_ADDRESS": "invalid"},
            "PYEWIT_WEB_ADDRESS",
        )
        reject(binary, ["serve"], app, "PYEWIT_WEB_ADDRESS")
        lifecycle(binary, "platform", app | {"PYEWIT_WEB_ADDRESS": "127.0.0.1:0"})
        sql(db, "GRANT USAGE ON SCHEMA org_2 TO pyewit_1")
        reject(binary, ["migrate"], migrate, "database")
        reject(binary, ["serve"], app, "database")


if __name__ == "__main__":
    with database(True) as (_, cfg):
        subprocess.run(
            [
                "go",
                "test",
                "-count=1",
                "-v",
                "./internal/platform",
                "-args",
                "-postgres",
                "-scale",
            ],
            check=True,
            env=clean_env() | cfg,
        )
