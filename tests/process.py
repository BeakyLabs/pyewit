"""Offline command checks plus full lifecycle against the preflight database."""

import hashlib
import http.client
import json
import os
import select
import subprocess
import tempfile
from pathlib import Path

SETTINGS = {
    "platform": {"PYEWIT_DB_ADDRESS": "[::1]:5432"},
    "gateway": {
        "PYEWIT_GATEWAY_DATA": "/test/db",
        "PYEWIT_GATEWAY_KEY_FILE": "/test/key",
    },
    "runner": {"PYEWIT_RUNNER_DATA": "/test/runner"},
    "sandboxmanager": {"PYEWIT_SANDBOX_ROOT": "/test/sandboxes"},
}


def check_migrations(image):
    root = Path("internal/platform")
    scripts = {
        path.name: path.read_bytes() for path in (root / "sql").glob("[0-9]*.sql")
    }
    if set(scripts) != {"001_global.sql", "001_organization.sql"} or not all(
        body in image for body in scripts.values()
    ):
        raise RuntimeError("unexpected migration bundle")
    fixtures = [path.read_bytes() for path in (root / "testdata/preview").glob("*.sql")]
    if not fixtures or any(
        body in image
        for body in [
            *fixtures,
            b"upgrade_probe_",
            b"legacy_holds",
            b"secret text UNIQUE",
        ]
    ):
        raise RuntimeError("experimental migration bundle")


DENIED = ("/lab", "/api/identity", "/dist-lab/", "/assets/")


def path_key(path):
    return hashlib.sha256(path.encode()).hexdigest()


def web_files():
    root = Path("web/dist")
    published = {"/": root / "index.html"}
    for file in sorted(root.rglob("*")):
        if file.is_file() and file != published["/"]:
            published["/" + file.relative_to(root).as_posix()] = file
    if not any(path.endswith(".js") for path in published):
        raise RuntimeError("empty web bundle")
    return published


def check_site(host, port, *, results=None):
    connection = http.client.HTTPConnection(host, port, timeout=4)
    try:
        published = web_files()
        for path in [*published, *DENIED]:
            if results is not None:
                result = results[path_key(path)] = {}
            connection.request("GET", path)
            response = connection.getresponse()
            body = response.read()
            if results is not None:
                result["status"] = response.status
                if path in published and response.status == 200:
                    result["sha256"] = hashlib.sha256(body).hexdigest()
            if response.status != (200 if path in published else 404) or (
                path in published and body != published[path].read_bytes()
            ):
                raise RuntimeError(
                    f"unexpected web bundle at {path}, status {response.status}"
                )
            if (
                not response.getheader("Content-Security-Policy")
                or response.getheader("X-Content-Type-Options") != "nosniff"
            ):
                raise RuntimeError("missing web security headers")
    finally:
        connection.close()


def lifecycle(binary, role, env):
    with subprocess.Popen(
        [binary, "serve"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            if not select.select([process.stdout], [], [], 10)[0]:
                raise RuntimeError(f"{role} startup timeout")
            first = process.stdout.readline()
            ready = f"{role} started (process only)\n"
            if role == "platform":
                host, port = first.removeprefix("platform started ").strip().split(":")
                if host != "127.0.0.1" or not port.isdecimal():
                    raise RuntimeError("unexpected listener")
                ready = f"platform started {host}:{port}\n"
                check_site(host, int(port))
                subprocess.run(
                    [binary, "health"],
                    env=env | {"PYEWIT_WEB_ADDRESS": ":" + port},
                    check=True,
                    timeout=5,
                )
            process.terminate()
            out, err = process.communicate(timeout=10)
            if (process.returncode, first, out, err) != (
                0,
                ready,
                f"{role} stopped\n",
                "",
            ):
                raise RuntimeError(f"{role} lifecycle failed")
        finally:
            if process.poll() is None:
                process.kill()


def exercise(directory, extra=None):
    for role, settings in SETTINGS.items():
        binary = directory / role
        env = settings | (extra or {})
        managed = env | {"PYEWIT_PROJECT": "exercise"}
        reject(binary, ["init"], managed, "storage")
        reject(binary, ["serve"], managed, "storage")
        if role == "runner":
            with tempfile.TemporaryDirectory() as tmp:
                marker = Path(tmp) / "identity"
                reader = managed | {
                    "PYEWIT_RUNNER_UID": str(os.getuid()),
                    "PYEWIT_RUNNER_GID": str(os.getgid()),
                    "PYEWIT_RUNNER_DATA": tmp,
                }
                partial = {
                    "Project": "exercise",
                    "Role": "runner",
                    "Instance": "1" * 32,
                }
                valid = partial | {"Version": 0, "Digest": ""}
                for bad in (partial, valid | {"Instance": "z" + "1" * 31}):
                    marker.write_text(json.dumps(bad))
                    marker.chmod(0o400)
                    reject(binary, ["serve"], reader, "storage")
                    marker.unlink()
                marker.write_text(json.dumps(valid))
                marker.chmod(0o400)
                lifecycle(binary, role, reader)
        if role == "platform":
            reject(
                binary,
                ["serve"],
                env | {"PYEWIT_DB_TLS": "disable"},
                "PYEWIT_DB_PASSWORD",
            )
            reject(binary, ["health"], env | {"PYEWIT_WEB_ADDRESS": ":0"}, "not ready")
            reject(binary, ["migrate"], env, "PYEWIT_DB_PASSWORD")
            reject(
                binary,
                ["serve"],
                env | {"PYEWIT_DB_PASSWORD_FILE": "/absent"},
                "database",
            )
        else:
            lifecycle(binary, role, env)
        for args in [[], ["unknown"], ["serve", "extra"], ["migrate", "extra"]]:
            reject(binary, args, env, "serve")
        if role != "platform":
            reject(binary, ["migrate"], env, "serve")
        for key in settings:
            for value in ("", "private-marker", "/", "/x/../y"):
                reject(binary, ["serve"], env | {key: value}, key)
    for endpoint in [":1", "x:0", "x:65536", "x:http", "private-marker@host:5432"]:
        reject(
            directory / "platform",
            ["serve"],
            (extra or {}) | {"PYEWIT_DB_ADDRESS": endpoint},
            "PYEWIT_DB_ADDRESS",
        )


def reject(binary, args, env, expected):
    result = subprocess.run(
        [binary, *args], check=False, env=env, text=True, capture_output=True, timeout=5
    )
    if (
        result.returncode != 2
        or expected not in result.stderr
        or result.stdout
        or "private-marker" in result.stderr
    ):
        raise RuntimeError(f"{binary.name}: invalid rejection for {expected}")


if __name__ == "__main__":
    check_migrations(Path("bin/platform").read_bytes())
    exercise(Path("bin"))
    print("foreground processes and invalid configurations OK")
