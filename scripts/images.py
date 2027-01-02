"""Build without the daemon's implicit exporter and compare native images before use."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

from scripts.distribution import digest, encode, native, native_arch, require, verify_id

BUILDKIT = "v0.35.1"
WORKER = (
    "moby/buildkit:"
    + BUILDKIT
    + "@sha256:baf6138eb8c37644800c7c913fba051e840ebb9ba13eaf92d92ef9a1712d0b4c"
)
EXPORTER = "type=docker,oci-mediatypes=true,compression=gzip,rewrite-timestamp=true"
ROLES = {
    "platform": ("pyewit", "run/secrets"),
    "gateway": ("pyewit-gateway", "var/lib/pyewit/gateway"),
    "runner": ("pyewit-runner", "var/lib/pyewit/runner"),
    "sandboxmanager": ("pyewit-sandbox-manager", "var/lib/pyewit/sandboxes"),
}


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()


def environment(info):
    info.update(worker=WORKER, exporter=EXPORTER, architecture=native_arch())
    for name, args in {
        "client": ("version", "--format", "{{.Client.Version}}"),
        "engine": ("version", "--format", "{{.Server.Version}}"),
        "server_arch": ("version", "--format", "{{.Server.Arch}}"),
        "storage": ("info", "--format", "{{.Driver}}"),
        "snapshotter": (
            "info",
            "--format",
            '{{range .DriverStatus}}{{if eq (index . 0) "driver-type"}}{{index . 1}}{{end}}{{end}}',
        ),
    }.items():
        value = command("docker", *args)
        info[name] = (
            value if re.fullmatch(r"[a-zA-Z0-9._+-]{1,48}", value) else "unknown"
        )
    version = command("docker", "buildx", "version").split()[1]
    require(re.fullmatch(r"v?\d+\.\d+\.\d+[\w.-]*", version), "unknown Buildx")
    info["buildx"] = version
    require(info["server_arch"] == info["architecture"], "non-native daemon")


@contextmanager
def builder(info):
    name = "pyewit-" + secrets.token_hex(12)
    command(
        "docker",
        "buildx",
        "create",
        "--name",
        name,
        "--driver",
        "docker-container",
        "--driver-opt",
        "image=" + WORKER,
        "--driver-opt",
        "network=none",
    )
    try:
        detail = command("docker", "buildx", "inspect", "--bootstrap", name)
        for key, field in (("driver", "Driver"), ("buildkit", "BuildKit version")):
            (info[key],) = re.findall(rf"^{field}:\s+([\w.-]+)$", detail, re.MULTILINE)
        require(
            info["driver"] == "docker-container" and info["buildkit"] == BUILDKIT,
            "unexpected builder",
        )
        yield name
    finally:
        command("docker", "buildx", "rm", name)


def inputs(epoch):
    for role, (_, path) in ROLES.items():
        with tarfile.open(f"bin/{role}.tar", "w") as archive:
            directory = tarfile.TarInfo(path)
            directory.type = tarfile.DIRTYPE
            directory.mode = 0o700
            directory.uid = directory.gid = 65532
            archive.addfile(directory)
    web = Path("web/dist")
    files = [web, *sorted(web.rglob("*"))]
    for role in ROLES:
        files.extend([Path("bin", role), Path("bin", role + ".tar")])
    for path in files:
        require(not path.is_symlink(), "unexpected input link")
        os.utime(path, (epoch, epoch))
    return {
        "dockerfile": digest(Path("Dockerfile").read_bytes()),
        "ignore": digest(Path(".dockerignore").read_bytes()),
        "web": digest(
            encode(
                [
                    (
                        str(p),
                        p.stat().st_mode,
                        digest(p.read_bytes()) if p.is_file() else None,
                    )
                    for p in files
                    if web in p.parents
                ]
            )
        ),
    }


def export(name, role, tag, archive, revision, epoch, arch, *, fixture=False):
    require(not archive.exists(), "stale image archive")
    command(
        "docker",
        "buildx",
        "build",
        "--builder",
        name,
        "--network=none",
        "--no-cache",
        "--platform",
        "linux/" + arch,
        "--provenance=false",
        "--output",
        f"{EXPORTER},dest={archive}",
        "--build-arg",
        f"SOURCE_DATE_EPOCH={epoch}",
        "--build-arg",
        f"REVISION={revision}",
        "--build-arg",
        "VERSION=local-fixture" if fixture else f"VERSION=0.3.0-dev.{revision}",
        "--build-arg",
        "IMAGE=" + ROLES[role][0],
        "--build-arg",
        f"ROLE={role}",
        "-t",
        tag,
        ".",
    )


def build(name, folder, report, save):
    env = os.environ
    epoch = report["epoch"]
    sha = report["revision"]
    arch = report["environment"]["architecture"]
    version = env["PYEWIT_VERSION"]
    save("compile")
    command("scripts/build.sh")
    save("inputs")
    report["inputs"] = inputs(epoch)
    for role, (image, _) in ROLES.items():
        report["images"][image] = {
            "binary": digest(Path("bin", role).read_bytes()),
            "storage": digest(Path("bin", role + ".tar").read_bytes()),
        }
    for role, (image, _) in ROLES.items():
        record = report["images"][image]
        tag = env["PYEWIT_IMAGE_PREFIX"] + "/" + image + ":" + version
        record["target"] = digest(tag.encode())
        archive = folder / (image + ".tar")
        save("export " + image)
        export(name, role, tag, archive, sha, epoch, arch)
        save("validate " + image)
        data, blobs = native(
            archive,
            sha,
            arch,
            image,
            evidence=record,
            epoch=epoch,
            version=version,
            target=tag,
        )
        save("load " + image)
        command("docker", "image", "load", "--input", archive)
        save("inspect " + image)
        image_id = command("docker", "image", "inspect", "--format", "{{.Id}}", tag)
        require(re.fullmatch("sha256:[0-9a-f]{64}", image_id), "invalid image ID")
        record["id"] = image_id
        verify_id(image_id, data, blobs)
        print("verified local image", image, arch, image_id, flush=True)
    save("complete")


def compare(first, second):
    require(first["inputs"] == second["inputs"], "build inputs changed")
    for image, record in first["images"].items():
        changed = [
            key
            for key, value in record.items()
            if second["images"][image][key] != value
        ]
        require(
            not changed, f"image changed on rebuild ({image}: {', '.join(changed)})"
        )
    require(first == second, "inconsistent build reports")


def run(double, work):
    reports = Path("reports") if double else work
    reports.mkdir(exist_ok=True)
    env = {}
    revision = command("git", "rev-parse", "HEAD")
    epoch = int(command("git", "log", "-1", "--format=%ct"))
    series = [
        {
            "stage": "pending",
            "environment": env,
            "revision": revision,
            "epoch": epoch,
            "images": {},
        }
        for _ in range(2 if double else 1)
    ]
    report = series[0]

    def save(stage):
        report["stage"] = stage
        for n, item in enumerate(series, 1):
            tmp = reports / f"images-{n}.tmp"
            tmp.write_text(json.dumps(item, sort_keys=True, indent=2) + "\n")
            tmp.replace(tmp.with_suffix(".json"))

    try:
        save("environment")
        environment(env)
        save("bootstrap")
        with builder(env) as name:
            for n, report in enumerate(series, 1):
                save("prepare")
                folder = work / str(n)
                if double and n == 2 and os.environ.get("PYEWIT_IMAGE_OUTPUT"):
                    folder = Path(os.environ["PYEWIT_IMAGE_OUTPUT"])
                folder.mkdir(mode=0o700, parents=True, exist_ok=False)
                build(name, folder, report, save)
                if n == 1 and double:
                    ids = {k: v["id"] for k, v in report["images"].items()}
                    (reports / "tested-ids.json").write_bytes(encode(ids))
        if double:
            compare(*series)
            print(
                "identical image IDs and verified manifests on uncached rebuild",
                revision,
            )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        RuntimeError,
        subprocess.SubprocessError,
        tarfile.TarError,
        EOFError,
    ) as exc:
        report["failure"] = type(exc).__name__
        if isinstance(exc, subprocess.CalledProcessError):
            report["exit"] = exc.returncode
            for marker in (
                '"rewrite-timestamp" conflicts with "unpack"',
                "failed to resolve",
                "no space left on device",
                "permission denied",
                "failed to solve",
            ):
                if isinstance(exc.stderr, str) and marker in exc.stderr:
                    report["diagnostic"] = marker
                    break
        stage = (
            report["stage"]
            if report["stage"] != "complete"
            else "cleanup or comparison"
        )
        save(stage)
        reason = (
            str(exc)
            if isinstance(exc, RuntimeError)
            else report.get("diagnostic", type(exc).__name__)
        )
        sys.exit(f"Image build stopped at {stage} ({reason})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--double", action="store_true")
    with tempfile.TemporaryDirectory() as temp:
        run(parser.parse_args().double, Path(temp))
