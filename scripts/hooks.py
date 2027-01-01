"""Activate the tracked hooks only in this worktree. Preserve existing settings."""

import os
import subprocess
import sys
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def config(*args):
    result = subprocess.run(
        ["git", "config", *args], check=False, text=True, stdout=subprocess.PIPE
    )
    if result.returncode not in (0, 1):
        raise SystemExit("Cannot read Git configuration")
    return result.stdout.splitlines()


def guard(condition, detail):
    if not condition:
        raise SystemExit(
            f"Pyewit hooks: {detail}. Check Git settings before retrying scripts/setup.sh."
        )


def worktree_config():
    return config("--local", "--bool", "--get", "extensions.worktreeConfig") == ["true"]


def check_files():
    for hook in ("pre-push", "pre-commit"):
        path = Path(".githooks") / hook
        guard(path.is_file() and os.access(path, os.X_OK), f"missing executable {path}")
        guard("scripts/quality.sh " in path.read_text(), f"custom hook {path}")


def inspect():
    check_files()
    paths = config("--get-all", "core.hooksPath")
    if paths:
        guard(paths[-1] == ".githooks", "custom core.hooksPath preserved")
        return True

    if worktree_config():
        guard(
            not config("--worktree", "--get-all", "pyewit.managedHooks"),
            "existing activation metadata preserved",
        )
    directory = Path(git("rev-parse", "--git-path", "hooks"))
    if directory.exists():
        for path in directory.iterdir():
            guard(
                path.name.endswith(".sample") or not os.access(path, os.X_OK),
                f"existing executable {path} preserved",
            )
    if not worktree_config():
        common = Path(git("rev-parse", "--git-common-dir"))
        guard(
            not config(
                "--local",
                "--get-regexp",
                r"^core\.(worktree|sparsecheckout|sparsecheckoutcone)$",
            )
            and config("--local", "--bool", "--get", "core.bare") != ["true"]
            and not (common / "config.worktree").exists()
            and not any(common.glob("worktrees/*/config.worktree")),
            "existing worktree configuration needs manual review",
        )
    return False


def remove():
    if not worktree_config() or config(
        "--worktree", "--get", "pyewit.managedHooks"
    ) != ["true"]:
        print("No setup-owned hooks. Preserved existing configuration.")
        return
    guard(
        config("--worktree", "--get-all", "core.hooksPath") == [".githooks"],
        "hook path changed",
    )
    for key in ("core.hooksPath", "pyewit.managedHooks"):
        git("config", "--worktree", "--unset", key)
    print(
        "Removed this worktree's activation. Kept shared tools and Git worktree support."
    )


def main(action):
    guard(
        git("rev-parse", "--show-toplevel") == str(Path.cwd()),
        "run from the repository root",
    )
    if action == "remove":
        return remove()
    active = inspect()
    if action == "inspect":
        return
    if action == "enable" and not active:
        if not worktree_config():
            git("config", "--local", "extensions.worktreeConfig", "true")
        git("config", "--worktree", "core.hooksPath", ".githooks")
        git("config", "--worktree", "pyewit.managedHooks", "true")
        active = inspect()
    guard(active, "hooks are inactive")
    print("Active hooks: .githooks/pre-commit and .githooks/pre-push")


if __name__ == "__main__":
    main(sys.argv[1])
