"""Install explicitly, verify locally on every entry. Only setup may fetch assets."""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

QUICK = {"go", "gitleaks", "golangci-lint", "ruff", "actionlint"}
ALL = QUICK | {"opengrep", "osv-scanner", "trivy", "govulncheck"}
LOCK = Path("scripts/tools.lock")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def output(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pins(arch):
    selected = {}
    for line in LOCK.read_text().splitlines():
        target, name, project, version, asset, digest = line.split()
        if target not in (arch, "all"):
            continue
        require(name not in selected, f"duplicate pin for {name}")
        require(Path(asset).name == asset or name == "govulncheck", "invalid asset")
        pattern = r"h1:[A-Za-z0-9+/]{43}=" if name == "govulncheck" else r"[a-f0-9]{64}"
        require(re.fullmatch(pattern, digest), f"invalid digest for {name}")
        selected[name] = project, version, asset, digest
    require(selected.keys() == ALL, f"incomplete lock for {arch}")
    require(
        "go " + selected["go"][1].removeprefix("go")
        in Path("go.mod").read_text().splitlines(),
        "Go version mismatch between go.mod and tools.lock",
    )
    return selected


def layout():
    require(sys.platform == "linux", "Linux required")
    arch = {"aarch64": "arm64", "x86_64": "amd64"}.get(platform.machine())
    require(arch, "Linux amd64 or arm64 required")
    spec = pins(arch)
    key = f"linux-{arch}-{spec['go'][1]}-{sha(LOCK)}"
    require(
        os.environ.get("HOME") and Path(os.environ["HOME"]).is_absolute(),
        "absolute HOME required",
    )
    home = Path.home().resolve()
    require(home.is_absolute() and ":" not in str(home), "invalid HOME for PATH")
    root = home / ".local/share/pyewit" / key
    cache = home / ".cache/pyewit"
    for path in (root, cache):
        require(
            not path.resolve().is_relative_to(Path.cwd()), f"{path} inside checkout"
        )
    return spec, root, cache / key, cache / "downloads" / arch


def download(pin, directory):
    project, tag, asset, digest = pin
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / digest
    if not path.exists():
        url = (
            f"https://go.dev/dl/{asset}"
            if project == "go.dev"
            else f"https://github.com/{project}/releases/download/{tag}/{asset}"
        )
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            part = Path(tmp) / asset
            subprocess.run(
                ["curl", "--proto", "=https", "-fsSL", "--retry", "3", url, "-o", part],
                check=True,
            )
            require(sha(part) == digest, f"SHA-256 mismatch for {asset}")
            part.replace(path)
    else:
        require(sha(path) == digest, f"bad cached asset, move {path} aside")
    return path


def unpack(archive, directory):
    subprocess.run(
        ["tar", "--no-same-owner", "-xzf", archive, "-C", directory], check=True
    )


def install_binary(name, pin, downloads, dest):
    archive = download(pin, downloads)
    if name == "go":
        unpack(archive, dest)
        return
    target = dest / "bin" / name
    if pin[2].endswith(".tar.gz"):
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            unpack(archive, tmp)
            (source,) = Path(tmp).rglob(name)
            shutil.copyfile(source, target)
    else:
        shutil.copyfile(archive, target)
    target.chmod(0o755)


def go_env(root, cache):
    return dict(
        os.environ,
        GOENV="off",
        GOWORK="off",
        GOTOOLCHAIN="local",
        GOROOT=str(root / "go"),
        GOPATH=str(cache / "gopath"),
        GOCACHE=str(cache / "build"),
        GOBIN=str(root / "bin"),
        GOMODCACHE=str(cache / "gopath/pkg/mod"),
        GOFLAGS="",
        GOSUMDB="sum.golang.org",
        GOPRIVATE="",
        GONOSUMDB="",
        CGO_ENABLED="0",
    )


def install(spec, root, cache, downloads):
    root.parent.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp)
        (stage / "bin").mkdir()
        for name, pin in spec.items():
            if name != "govulncheck":
                install_binary(name, pin, downloads, stage)
        project, version, command, _ = spec["govulncheck"]
        env = go_env(stage, cache)
        go = stage / "go/bin/go"
        require(
            output(go, "env", "GOVERSION", env=env) == spec["go"][1], "wrong Go version"
        )
        subprocess.run(
            [go, "install", f"{project}/{command}@{version}"], env=env, check=True
        )
        receipt = {name: fingerprint(stage, name) for name in spec}
        (stage / "receipt.json").write_text(json.dumps(receipt, sort_keys=True))
        verify(spec, stage, cache, ALL)
        stage.rename(root)


def fingerprint(root, name):
    if name != "go":
        path = root / "bin" / name
        require(
            path.is_file() and not path.is_symlink() and os.access(path, os.X_OK),
            f"missing executable {path}",
        )
        return sha(path)
    # Include gofmt, the compiler, linker and standard library, not just the driver.
    base = root / "go"
    state = hashlib.sha256()
    for path in sorted(base.rglob("*")):
        require(not path.is_symlink(), f"unexpected symlink {path}")
        if path.is_file():
            state.update(
                os.fsencode(path.relative_to(base)) + b"\0" + sha(path).encode()
            )
    return state.hexdigest()


def verify(spec, root, cache, required):
    receipt = json.loads((root / "receipt.json").read_text())
    for name in sorted(required):
        require(
            fingerprint(root, name) == receipt[name],
            f"integrity failure for {name} in {root}",
        )
    env = go_env(root, cache)
    for name in sorted(required):
        project, version, _, digest = spec[name]
        program = root / "bin" / name
        if name == "go":
            require(os.access(root / "go/bin/gofmt", os.X_OK), "missing gofmt")
            actual = output(root / "go/bin/go", "env", "GOVERSION", env=env)
            expected = version
        elif name == "govulncheck":
            actual = output(root / "go/bin/go", "version", "-m", program, env=env)
            expected = f"mod\t{project}\t{version}\t{digest}"
        else:
            actual = output(program, "--version", env=env).splitlines()[0]
            expected = version.removeprefix("v")
        require(
            re.search(r"(?<![\d.])" + re.escape(expected) + r"(?![\d.])", actual),
            f"incompatible {name}, expected {version}",
        )


def main():
    require(sys.version_info >= (3, 11), "Python 3.11+ required")
    (mode,) = sys.argv[1:]
    require(
        mode in ("install", "check", "quick", "secrets", "path"),
        "unknown toolchain mode",
    )
    spec, root, cache, downloads = layout()
    if mode == "install" and not root.exists():
        install(spec, root, cache, downloads)
    elif mode != "path":
        required = (
            {"gitleaks"} if mode == "secrets" else QUICK if mode == "quick" else ALL
        )
        verify(spec, root, cache, required)
    if mode == "check":
        print(
            "Verified " + ", ".join(f"{name} {spec[name][1]}" for name in sorted(spec)),
            file=sys.stderr,
        )
    print(root)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        subprocess.CalledProcessError,
    ) as error:
        sys.exit(
            f"Pyewit tools: {error}\nCheck prerequisites, move any damaged installation aside and run scripts/setup.sh."
        )
