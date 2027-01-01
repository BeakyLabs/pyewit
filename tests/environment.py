"""Exercise the development workflow in a temporary HOME and file-only Git remote."""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import git_lab
import hook_boundary
from diagnostics import capture


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def command(cwd, home, *args, failure=None, path="/usr/bin:/bin"):
    return capture(
        cwd,
        args,
        case="environment",
        env=git_lab.isolated({"HOME": str(home), "PATH": path}),
        fail=failure is not None,
        expected=failure,
    ).strip()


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
    probe.write_text("PYEWIT_TEST_MARKER_" + "Z" * 24 + "\n")
    run("git", "add", probe.name)
    run("git", "commit", "-m", "must fail", failure="leaks found")
    findings = json.loads((repo / "reports/gitleaks-staged.json").read_text())
    require(
        [hit["RuleID"] for hit in findings] == ["pyewit-test-sentinel"],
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
    git_lab.fresh(other)
    run("git", "worktree", "add", "-q", "--detach", str(other), "origin/develop/0.2.0")

    def legacy(*args, **kwargs):
        git_lab.verify(other, shared=repo)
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

    kind, _, _ = git_lab.seed(source, root)
    git_lab.clone(remote, repo, "-b", "source")
    git_lab.destination(repo, remote)

    def run(*args, **kwargs):
        git_lab.destination(repo, remote)
        return command(repo, home, *args, **kwargs)

    run("git", "switch", "-qc", "fixture")
    run("git", "config", "user.name", "Fixture")
    run("git", "config", "user.email", "fixture@example.invalid")
    prefix = Path(run("python3", "-I", "scripts/toolchain.py", "path"))
    require(prefix.is_relative_to(home), "unsafe test prefix")
    if not cold:
        # Keep diagnostic messages separate from the machine-readable path.
        installed = Path(
            capture(
                source,
                ["python3", "-I", "scripts/toolchain.py", "check"],
                case="environment",
                stdout_only=True,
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
        bad = home / ".cache/pyewit/downloads" / arch / digest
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
    link = repo / "web/node_modules"
    require(
        link.is_symlink() and link.resolve().is_relative_to(home),
        "npm tree outside test home",
    )
    receipt_web = link.resolve().parent / "receipt"
    saved_web = receipt_web.read_bytes()
    receipt_web.write_text("invalid")
    run("scripts/doctor.sh", failure="Web tools unavailable")
    receipt_web.write_bytes(saved_web)
    exercise_git(repo, remote, run)
    hook_boundary.exercise(repo, remote, home)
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
