"""Exercise the development workflow in a temporary HOME and file-only Git remote."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def command(cwd, home, *args, failure=None, path="/usr/bin:/bin"):
    result = subprocess.run(
        args,
        cwd=cwd,
        env={"HOME": str(home), "PATH": path},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if failure is None:
        require(result.returncode == 0, f"{args[:2]} failed\n{result.stdout[-1400:]}")
    else:
        require(
            result.returncode != 0 and failure in result.stdout,
            f"expected rejection: {failure}, exit {result.returncode}",
        )
    return result.stdout.strip()


def executable(path, text):
    path.write_text("#!/bin/sh\n" + text + "\n")
    path.chmod(0o755)


def broken_tools(repo, run, prefix):
    ruff = prefix / "bin/ruff"
    receipt = prefix / "receipt.json"
    original = receipt.read_bytes()
    saved = ruff.with_suffix(".original")
    ruff.rename(saved)
    attempt = ("git", "commit", "--allow-empty", "-m", "must fail")
    run(*attempt, failure="missing executable")
    executable(ruff, "echo ruff 0.0.0")
    run(*attempt, failure="integrity failure")
    data = json.loads(original)
    data["ruff"] = hashlib.sha256(ruff.read_bytes()).hexdigest()
    receipt.write_text(json.dumps(data))
    run(*attempt, failure="incompatible ruff")
    saved.replace(ruff)
    receipt.write_bytes(original)
    probe = repo / "marker.txt"
    probe.write_text("FORGIA_TEST_MARKER_" + "Z" * 24 + "\n")
    run("git", "add", probe.name)
    run("git", "commit", "-m", "must fail", failure="leaks found")
    findings = json.loads((repo / "reports/gitleaks-staged.json").read_text())
    require(
        [hit["RuleID"] for hit in findings] == ["forgia-test-sentinel"],
        "wrong detection",
    )
    run("git", "restore", "--staged", probe.name)
    probe.unlink()
    print(
        "Blocked missing, altered and incompatible tools and a synthetic staged finding",
        flush=True,
    )


def exercise_git(repo, remote, run):
    def push(*args, **kwargs):
        require(
            run("git", "remote", "get-url", "--push", "--all", "origin") == str(remote),
            "unsafe remote",
        )
        return run("git", "push", *args, **kwargs)

    def commit(number):
        with (repo / "README.md").open("a") as stream:
            stream.write(f"\nLocal fixture {number}\n")
        run("git", "add", "README.md")
        log = run("git", "commit", "-m", f"local fixture {number}")
        require("duplication shared" in log, "quick hook missing")

    commit(1)
    first = run("git", "rev-parse", "HEAD")
    result = push("-u", "origin", "fixture")
    require(
        "foreground processes" in result and (repo / "bin/platform").is_file(),
        "first push skipped build",
    )
    commit(2)
    invalid = repo / "internal/shared/broken.go"
    invalid.write_text("package shared\n\nfunc Broken() int { return true }\n")
    push(failure="cannot use true")
    require(
        run("git", "--git-dir", str(remote), "rev-parse", "fixture") == first,
        "remote changed on failure",
    )
    invalid.unlink()
    result = push()
    require(
        "foreground processes" in result and "architecture OK" in result,
        "ordinary push skipped tests",
    )
    require(
        run("git", "--git-dir", str(remote), "rev-parse", "fixture")
        == run("git", "rev-parse", "HEAD"),
        "wrong tip",
    )
    require((repo / "reports/gitleaks-outgoing.json").is_file(), "no outgoing report")
    print(
        "Two ordinary commits, explicit first publication, rejected push, ordinary push OK",
        flush=True,
    )


def worktrees(root, repo, home, run, prefix):
    other = root / "legacy"
    run("git", "worktree", "add", "-q", "--detach", str(other), "origin/develop/0.2.0")

    def legacy(*args, **kwargs):
        return command(other, home, *args, **kwargs)

    legacy("git", "config", "--worktree", "core.hooksPath", ".custom")
    hooks = other / ".custom"
    hooks.mkdir()
    executable(hooks / "pre-commit", "echo legacy-guard >&2\nexit 1")
    before = legacy("git", "config", "--list", "--show-origin")

    def check_other():
        require(
            legacy("git", "config", "--list", "--show-origin") == before,
            "other worktree changed",
        )
        legacy("git", "commit", "--allow-empty", "-m", "legacy", failure="legacy-guard")

    check_other()
    run("scripts/setup.sh")
    check_other()
    # Simulate a lock update with a separately provisioned, verified bundle.
    lock = repo / "scripts/tools.lock"
    initial = lock.read_bytes()
    lines = initial.splitlines(keepends=True)
    lock.write_bytes(b"".join(reversed(lines)))
    updated = Path(run("python3", "-I", "scripts/toolchain.py", "path"))
    require(updated != prefix, "lock identity unchanged")
    run("scripts/doctor.sh", failure="scripts/setup.sh")
    shutil.copytree(prefix, updated)
    run("scripts/setup.sh")
    check_other()
    run("scripts/setup.sh", "--remove")
    run("scripts/doctor.sh", failure="inactive")
    check_other()
    lock.write_bytes(initial)
    run("git", "config", "--worktree", "core.hooksPath", "custom")
    run("scripts/setup.sh", failure="custom core.hooksPath")
    require(
        run("git", "config", "core.hooksPath") == "custom", "custom setting changed"
    )
    run("git", "config", "--worktree", "--unset", "core.hooksPath")
    run("scripts/setup.sh")
    check_other()
    print(
        "Separate worktree hooks preserved through setup, simulated upgrade and removal",
        flush=True,
    )


def verify(root, cold):
    home = root / "test home"
    home.mkdir()
    source = Path.cwd()
    remote = root / "remote.git"
    repo = root / "standalone"

    def source_git(*args):
        return command(source, home, "git", *args)

    kind = source_git("rev-parse", "--show-object-format")
    source_git("init", "-q", "--bare", "--object-format=" + kind, str(remote))
    base = source_git("rev-parse", "origin/develop/0.2.0")
    command(
        remote,
        home,
        "git",
        "fetch",
        "-q",
        str(source),
        "HEAD:refs/heads/source",
        f"{base}:refs/heads/develop/0.2.0",
    )
    command(
        root,
        home,
        "git",
        "clone",
        "-q",
        "--no-local",
        "-b",
        "source",
        str(remote),
        str(repo),
    )

    def run(*args, **kwargs):
        return command(repo, home, *args, **kwargs)

    run("git", "switch", "-qc", "fixture")
    run("git", "config", "user.name", "Fixture")
    run("git", "config", "user.email", "fixture@example.invalid")
    prefix = Path(run("python3", "-I", "scripts/toolchain.py", "path"))
    require(prefix.is_relative_to(home), "unsafe test prefix")
    if not cold:
        # Keep diagnostic messages separate from the machine-readable path.
        installed = Path(
            subprocess.check_output(
                ["python3", "-I", "scripts/toolchain.py", "check"],
                cwd=source,
                text=True,
            ).strip()
        )
        shutil.copytree(installed, prefix)
    default = repo / ".git/hooks/pre-commit"
    executable(default, "exit 1")
    run("scripts/setup.sh", failure="existing executable")
    default.unlink()
    if cold:
        # Corrupt the first cached asset before any extraction or module install.
        arch = prefix.name.split("-")[1]
        assets = (repo / "scripts/tools.lock").read_text().splitlines()
        digest = next(
            line.split()[-1] for line in assets if line.startswith(arch + " ")
        )
        bad = home / ".cache/forgia/downloads" / arch / digest
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"damaged archive")
        run("scripts/setup.sh", failure="bad cached asset")
        require(not prefix.exists(), "bad archive installed")
        bad.unlink()
    run("scripts/setup.sh")
    receipt = prefix / "receipt.json"
    stamp = receipt.stat().st_mtime_ns
    run("scripts/setup.sh")
    run("scripts/doctor.sh")
    require(stamp == receipt.stat().st_mtime_ns, "tools reinstalled")
    require(
        run("git", "config", "--local", "--list").count("core.hookspath") == 0,
        "shared hooks changed",
    )
    run("git", "config", "--get", "push.autoSetupRemote", failure="")
    run("git", "rev-parse", "@{upstream}", failure="no upstream")
    print(
        f"uid={os.getuid()} {kind} clean clone, setup twice, doctor, minimal PATH, cold={cold}",
        flush=True,
    )
    broken_tools(repo, run, prefix)
    exercise_git(repo, remote, run)
    worktrees(root, repo, home, run, prefix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cold",
        action="store_true",
        help="explicitly download into a fresh user installation",
    )
    args = parser.parse_args()
    require(os.geteuid() != 0, "run as an unprivileged user")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), args.cold)
