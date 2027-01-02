"""Offline acceptance probe for individual host origins. Never start services."""

import json
import os
import subprocess
from pathlib import Path

from storage import host_mount, require

NODE_PATHS = {
    "gateway": ("GATEWAY_DIR", "/var/lib/pyewit/gateway", "gateway"),
    "runner": ("RUNNER_DIR", "/var/lib/pyewit/runner", "runner"),
    "sandboxmanager": ("MANAGER_DIR", "/var/lib/pyewit/sandboxes", "tmp"),
}
PACKAGES = {
    "full": ("platform", "postgres", *NODE_PATHS),
    "platform": ("platform", "postgres"),
    "platform-external-db": ("platform",),
    "gateway": ("gateway",),
    "runner": ("runner", "sandboxmanager"),
    "node": tuple(NODE_PATHS),
}


def slots(roles):
    for role in roles:
        if role in NODE_PATHS:
            yield role, *NODE_PATHS[role], False
        if role in ("platform", "gateway"):
            yield (
                role,
                role.upper() + "_KEYS_DIR",
                "/run/secrets",
                "secrets/" + role,
                True,
            )
        if role == "platform":
            yield (
                "pyewit-migrator",
                "PLATFORM_KEYS_DIR",
                "/run/secrets",
                "secrets/platform",
                True,
            )
            if "postgres" in roles:
                yield role, "APP_CREDENTIAL_DIR", "/run/db", "credentials/app", True
                yield (
                    "pyewit-migrator",
                    "MIGRATOR_CREDENTIAL_DIR",
                    "/run/db",
                    "credentials/migrator",
                    True,
                )
        if role == "postgres":
            yield role, "POSTGRES_DIR", "/var/lib/postgresql/data", "postgres", False
            for login in ("app", "migrator"):
                yield (
                    role,
                    login.upper() + "_CREDENTIAL_DIR",
                    "/run/pyewit-" + login,
                    "credentials/" + login,
                    False,
                )


def model(package, overrides):
    environment = {
        "PATH": os.environ["PATH"],
        "HOME": "/nonexistent",
        "DOCKER_HOST": "unix:///nonexistent/docker.sock",
        "PYEWIT_PROXY_NETWORK": "sample",
        "PYEWIT_POSTGRES_PASSWORD": "sample",
        "PYEWIT_APP_PASSWORD": "sample-app",
        "PYEWIT_MIGRATOR_PASSWORD": "sample-migration",
        "PYEWIT_DB_ADDRESS": "example.invalid:5432",
    }
    source = Path("compose", package + ".yaml").read_text()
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
        env=environment | {"PYEWIT_" + k: v for k, v in overrides.items()},
        input=source,
        text=True,
        capture_output=True,
        timeout=30,
        check=True,
    )
    require(not result.stderr, "unexpected Compose warning")
    return json.loads(result.stdout)["services"]


def failures():
    failed = set()
    for package, roles in PACKAGES.items():
        required = list(slots(roles))
        values = {key: "/test/" + key.lower() for _, key, *_ in required}
        cases = [{}, dict.fromkeys(values, ""), {"DATA_ROOT": "/test/ignored"}, values]
        cases.extend({key: value} for key, value in values.items())
        for case in cases:
            services = model(package, case)
            for role, key, target, suffix, ro in required:
                try:
                    host_mount(
                        services.get(role, {}),
                        target,
                        case.get(key) or "/opt/pyewit/" + suffix,
                        ro,
                    )
                except RuntimeError:
                    failed.add((package, role, key))
    return sorted(failed)


if __name__ == "__main__":
    problems = failures()
    for problem in problems:
        print("Missing or incorrect host bind", *problem)
    raise SystemExit(bool(problems))
