"""Run against synthetic, unexposed projects on a local Docker daemon."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from postgres import IMAGE, database, docker, inspect, sql
from process import check_migrations
from proxy_network import NAME, check_live, check_settings, switch_networks, upstream
from recovery import (
    external_faults,
    gateway_faults,
    manifest_faults,
    marker_faults,
    membership,
    recovery,
    sql_mismatch,
)
from site_checks import check_platform
from storage import (
    configuration,
    faults,
    identity,
    isolated,
    require,
    role_data,
    volume,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import images

MIGRATOR = "pyewit-migrator"
PACKAGES = {
    "full": {MIGRATOR, "platform", "postgres", "gateway", "runner", "sandboxmanager"},
    "platform": {MIGRATOR, "platform", "postgres"},
    "platform-external-db": {MIGRATOR, "platform"},
    "gateway": {"gateway"},
    "runner": {"runner", "sandboxmanager"},
    "node": {"gateway", "runner", "sandboxmanager"},
}
IMAGES = {
    MIGRATOR: "pyewit",
    "platform": "pyewit",
    "gateway": "pyewit-gateway",
    "runner": "pyewit-runner",
    "sandboxmanager": "pyewit-sandbox-manager",
}


def component(name, roles):
    if name == "storage-check":
        return next(r for r in ("platform", "gateway", "runner") if r in roles)
    return name.removesuffix("-init")


def temporary(name):
    return name in (MIGRATOR, "storage-check") or name.endswith("-init")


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


def verify(package, directory, values, builds, external=None):
    project = "pyewittest" + secrets.token_hex(7)
    roles = PACKAGES[package]
    expected_services = (
        roles
        | {"storage-check"}
        | {name + "-init" for name in roles if name not in ("postgres", MIGRATOR)}
    )
    proxy = project + "-proxy" if "platform" in PACKAGES[package] else None
    if proxy:
        values = values | {NAME: proxy}
    standalone = directory / "compose.yaml"
    shutil.copyfile(f"compose/{package}.yaml", standalone)
    base = ["docker", "compose", "-p", project, "-f", str(standalone)]
    if external:
        (network,) = inspect(external)["NetworkSettings"]["Networks"]
        overlay = directory / "network.json"
        overlay.write_text(
            json.dumps({"networks": {"default": {"external": True, "name": network}}})
        )
        base.extend(["-f", str(overlay)])
    clean = {
        k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "PYEWIT_"))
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
        require(len(ids) == len(expected_services), f"{package} container count")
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
                    and (
                        name != MIGRATOR
                        or item["State"]["FinishedAt"]
                        <= snapshot["platform"]["State"]["StartedAt"]
                    )
                )
                if temporary(name)
                else item["State"]["Running"]
                and (
                    item["State"]["Health"]["Status"] == "healthy"
                    if name in ("postgres", "platform")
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
    model = json.loads(config)
    check_settings(compose, values, model)
    services = model["services"]
    require(set(services) == expected_services, package)
    configuration(compose, values, services, base, directory, clean)
    for name, service in services.items():
        if name != "postgres":
            require(
                values.get("PYEWIT_POSTGRES_PASSWORD", "unused-marker")
                not in json.dumps(service),
                "password exposure",
            )
            if name not in (MIGRATOR, "platform-init", "storage-check"):
                require(
                    "migrator" not in json.dumps(service.get("volumes", []))
                    and values.get("PYEWIT_MIGRATOR_PASSWORD", "unused-marker")
                    not in json.dumps(service),
                    "migration credential exposure",
                )
            expected = (
                values["PYEWIT_IMAGE_PREFIX"]
                + "/"
                + IMAGES[component(name, roles)]
                + ":"
                + values["PYEWIT_VERSION"]
            )
            require(service["image"] == expected, "image mismatch")
    from host_paths import live_mounts, verify_model

    verify_model(package, model, project)

    def logins():
        return tuple(
            volume(project, store, "sha256sum password")
            for store in ("appauth", "migratorauth")
        )

    try:
        # Only the public PostgreSQL dependency may need pulling on a clean host.
        if "postgres" in services:
            compose("pull", "--policy", "missing", "postgres")
        for name in roles - {"postgres", MIGRATOR}:
            docker("tag", builds[name], services[name]["image"])
        if package == "gateway":
            gateway_faults(compose, project, model["volumes"], values)
        if external:
            external_faults(compose, project, model["volumes"], values, external)
            missing = directory / "missing-ca.pem"
            failure = compose(
                "up",
                "--pull",
                "never",
                "-d",
                env_file=False,
                settings=values | {"PYEWIT_DB_CA_FILE": str(missing)},
                check=False,
            )
            require(
                failure.returncode
                and str(missing) in failure.stderr
                and not missing.exists()
                and not compose("ps", "-q").stdout.strip(),
                "missing CA must not create a directory or start a client",
            )
            compose("down", "--volumes")
            failure = compose(
                "up",
                "--pull",
                "never",
                "-d",
                env_file=False,
                settings=values
                | {"PYEWIT_MIGRATOR_PASSWORD": values["PYEWIT_APP_PASSWORD"]},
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
        live_mounts(first, model)
        binding = membership(project)
        require(
            set(json.loads(binding)["Roles"]) == roles - {"postgres", MIGRATOR},
            "unexpected manifest roles",
        )
        managed = check_live(first, proxy, project)
        role_data(project, first, True)
        db = external
        if "postgres" in first:
            audit_network(first)
            passwords = logins()
            db = first["postgres"]["Id"]
        if db:
            upstream(first, proxy)
            check_platform(package, "first", first["platform"], first[MIGRATOR], proxy)
            original = identity(project, db)
            if package == "platform":
                isolated(project, base, clean | values, original)
            sql(
                db,
                "SET ROLE pyewit_provision; INSERT INTO pyewit.organizations(id) VALUES(1),(2); SELECT pyewit.activate(1); SELECT pyewit.activate(2)",
            )
            compose("stop")
            compose("up", "-d", "--pull", "never")
        else:
            compose("restart", *sorted(roles))
        second = ready()
        require(
            check_live(second, proxy, project) == managed, "network changed on restart"
        )
        require(
            all(
                item["State"]["StartedAt"] != first[name]["State"]["StartedAt"]
                for name, item in second.items()
                if not temporary(name)
            ),
            "restart failed",
        )
        if package in ("platform", "platform-external-db"):
            sql_mismatch(compose, project, model["volumes"], external, original)
            compose("up", "--pull", "never", "-d")
            second = ready()
        if package == "platform":
            faults(compose, project, second["postgres"]["Id"])
        for name in roles - {"postgres", MIGRATOR}:
            docker(
                "tag",
                f"{prefix}/{IMAGES[component(name, roles)]}:{version}",
                services[name]["image"],
            )
        compose("up", "--pull", "never", "-d", "--force-recreate")
        final = ready()
        live_mounts(final, model)
        check_live(final, proxy, project)

        def verify_data(snapshot):
            require(binding == membership(project), "manifest changed")
            role_data(project, snapshot, False)
            if "postgres" in snapshot:
                require(logins() == passwords, "login files changed")
            if db:
                current = external or snapshot["postgres"]["Id"]
                require(
                    identity(project, current) == original, "identity or key changed"
                )
                require(
                    sql(
                        current,
                        "SELECT count(*) FROM pyewit.organizations WHERE state='ready'",
                    )
                    == "2",
                    "lost data",
                )

        verify_data(final)
        if db:
            check_platform(package, "final", final["platform"], final[MIGRATOR], proxy)
        for name, item in final.items():
            require(item["Id"] != first[name]["Id"], "recreation failed")
            if name != "postgres":
                labels = item["Config"]["Labels"]
                require(
                    item["Image"] == tested[IMAGES[component(name, roles)]]
                    and item["Image"] != first[name]["Image"]
                    and labels["org.opencontainers.image.revision"] == revision
                    and labels["org.opencontainers.image.version"]
                    == "0.3.0-dev." + revision,
                    "stale alias",
                )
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
            if name != "postgres" and not temporary(name):
                require(
                    f"{name} stopped" in compose("logs", name).stdout,
                    "missing shutdown",
                )
        if proxy:
            switch_networks(compose, ready, values, project, verify_data)
            print(package, "proxy lifecycle OK", flush=True)
        if package == "node":
            manifest_faults(compose, project, model["volumes"])
        if package == "full":
            recovery(compose, project, model["volumes"], base, clean | values)
        elif package in ("gateway", "platform", "runner"):
            marker_faults(compose, project, model["volumes"], package)
            verify_data(ready())
        print(package, "OK", flush=True)
    finally:
        compose("down", "--volumes")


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
    return {"PYEWIT_DB_CA_FILE": str(ca), "PYEWIT_DB_ADDRESS": name + ":5432"}


def build_fixtures(builds, namespace, directory, sha):
    # Older daemon builders can apply a=rX as 0444 even to directories.
    epoch = int(images.command("git", "log", "-1", "--format=%ct", sha))
    arch = images.native_arch()
    info = {"worker": images.WORKER, "exporter": images.EXPORTER}
    with images.builder(info) as builder:
        Path("reports/fixture-builder.json").write_text(json.dumps(info) + "\n")
        for role, (image, _) in images.ROLES.items():
            tag = f"{namespace}/{image}:fixture"
            archive = directory / (role + ".tar")
            images.export(builder, role, tag, archive, sha, epoch, arch, fixture=True)
            docker("image", "load", "--input", str(archive))
            builds[role] = tag
            label = docker(
                "image",
                "inspect",
                "--format",
                '{{index .Config.Labels "org.opencontainers.image.version"}}',
                tag,
            )
            require(label == "local-fixture", "wrong fixture version")


if __name__ == "__main__":
    check_migrations(Path("bin/platform").read_bytes())
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    prefix = os.environ["PYEWIT_IMAGE_PREFIX"]
    version = os.environ["PYEWIT_VERSION"]
    isolated_prefix = "localhost/pyewit-update-" + secrets.token_hex(8)
    config = {"PYEWIT_IMAGE_PREFIX": isolated_prefix, "PYEWIT_VERSION": "develop"}
    tested = json.loads(Path("reports/tested-ids.json").read_text())
    builds = {}
    try:
        with tempfile.TemporaryDirectory() as temp:
            build_fixtures(builds, isolated_prefix, Path(temp), revision)
            for variant, roles in PACKAGES.items():
                folder = Path(temp) / variant
                folder.mkdir()
                if variant == "platform-external-db":
                    with database(True) as (db, settings):
                        env = {
                            k: settings[k]
                            for k in ("PYEWIT_APP_PASSWORD", "PYEWIT_MIGRATOR_PASSWORD")
                        }
                        env.update(external_tls(db, folder))
                        verify(variant, folder, config | env, builds, db)
                else:
                    values = (
                        {"PYEWIT_POSTGRES_PASSWORD": secrets.token_hex(24)}
                        if "postgres" in roles
                        else {}
                    )
                    verify(variant, folder, config | values, builds)
    finally:
        for tag in builds.values():
            for image in [tag, tag.replace(":fixture", ":develop")]:
                subprocess.run(
                    ["docker", "image", "rm", image], capture_output=True, check=False
                )
