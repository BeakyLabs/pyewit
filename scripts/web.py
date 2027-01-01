"""Install the locked Node distribution and npm tree outside the Go checkout."""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VERSION = "v24.16.0"
PINS = {
    "x86_64": (
        "x64",
        "2faf6a387e9b62b888e21c54f01249fb27537ffecf1842f29f4c919d0a59a0ff",
    ),
    "aarch64": (
        "arm64",
        "589f5b6dd4fcfee4dfda73013903c966abaa8abd93dbc9d436544e472b4f0e74",
    ),
}
WEB = Path("web")


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(root):
    state = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root)
        if path.is_symlink():
            value = os.readlink(path)
            if not path.resolve(strict=True).is_relative_to(root):
                raise ValueError("external dependency link")
        elif path.is_file():
            value = digest(path)
        else:
            continue
        state.update(os.fsencode(name) + b"\0" + os.fsencode(value) + b"\0")
    return state.hexdigest()


def install_node(dest, arch, expected):
    name = f"node-{VERSION}-linux-{arch}.tar.gz"
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        asset = Path(tmp) / name
        subprocess.run(
            [
                "curl",
                "--proto",
                "=https",
                "-fsSL",
                "--retry",
                "3",
                f"https://nodejs.org/dist/{VERSION}/{name}",
                "-o",
                asset,
            ],
            check=True,
        )
        if digest(asset) != expected:
            raise ValueError("Node checksum mismatch")
        subprocess.run(["tar", "--no-same-owner", "-xzf", asset, "-C", tmp], check=True)
        bundle = Path(tmp) / name.removesuffix(".tar.gz")
        (Path(tmp) / "receipt").write_text(fingerprint(bundle))
        asset.unlink()
        bundle.rename(Path(tmp) / "runtime")
        Path(tmp).rename(dest)


def verify(root, name):
    if (root / "receipt").read_text() != fingerprint(root / name):
        raise ValueError("tool integrity failure")


def prepare(install):
    arch, expected = PINS[platform.machine()]
    parent = (
        Path.home().resolve()
        / ".local/share/pyewit"
        / f"web-{arch}-{VERSION}-{expected}"
    )
    if parent.resolve().is_relative_to(Path.cwd()) or ":" in str(parent):
        raise ValueError("invalid tool path")
    node = parent / "node"
    if install:
        parent.mkdir(parents=True, exist_ok=True)
        if not node.exists():
            install_node(node, arch, expected)
    verify(node, "runtime")
    binary = node / "runtime/bin"
    if subprocess.check_output([binary / "node", "-v"], text=True).strip() != VERSION:
        raise ValueError("unexpected Node version")
    lock = WEB / "package-lock.json"
    manifest = WEB / "package.json"
    key = digest(lock) + "-" + digest(manifest)
    target = parent / key
    if install and not target.exists():
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            stage = Path(tmp)
            for path in (lock, manifest):
                shutil.copy(path, stage)
            env = dict(os.environ, PATH=str(binary) + ":" + os.environ["PATH"])
            subprocess.run(
                [
                    binary / "npm",
                    "ci",
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                    "--prefer-offline",
                ],
                cwd=stage,
                env=env,
                check=True,
                stdout=sys.stderr,
            )
            (stage / "receipt").write_text(fingerprint(stage / "node_modules"))
            stage.rename(target)
    verify(target, "node_modules")
    link = WEB / "node_modules"
    if install and link.resolve() != target / "node_modules":
        if (
            link.is_symlink()
            and link.resolve().parent.parent.parent == parent.parent
            and link.resolve().parent.parent.name.startswith("web-")
        ):
            link.unlink()
        link.symlink_to(target / "node_modules", target_is_directory=True)
    if not link.is_symlink() or link.resolve() != target / "node_modules":
        raise ValueError("incorrect dependency directory")
    print(binary)


if __name__ == "__main__":
    try:
        prepare(sys.argv[1] == "install")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(
            f"Web tools unavailable ({type(error).__name__}). Check the installation and run scripts/setup.sh."
        )
