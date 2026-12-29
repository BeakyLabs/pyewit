"""Probe outgoing ranges in a disposable repository. No network or ref publication."""

import argparse
import shutil
import tempfile
from functools import partial
from pathlib import Path

import git_lab
from history import git
from history import scan as history_scan
from negative import command

scan = partial(history_scan, case="merge-range")
RULE = "forgia-test-sentinel"


def graph(root, base, location):
    """Two divergent parents, a merge, then a tip identical to the clean base."""
    tree = git(root, "rev-parse", base + "^{tree}")
    entries = git(root, "ls-tree", tree) + "\n"
    marker = "FORGIA_TEST_MARKER_" + "Z" * 24
    expected = {}

    def commit(label, *parents):
        data = marker if label == location else label
        blob = command(
            root, "git", "hash-object", "-w", "--stdin", stdin=data + "\n"
        ).strip()
        snapshot = command(
            root, "git", "mktree", stdin=entries + f"100644 blob {blob}\t{label}.txt\n"
        ).strip()
        args = [arg for parent in parents for arg in ("-p", parent)]
        sha = git(root, "commit-tree", snapshot, *args, "-m", label)
        if label == location:
            expected[f"{sha}:{label}.txt:{RULE}:1"] = 1
        return sha

    first = commit("first", base)
    other = commit("second", base)
    merged = commit("merge", first, other)
    tip = git(root, "commit-tree", tree, "-p", merged, "-m", "clean tip")
    git(root, "switch", "--quiet", "--detach", tip)
    git(root, "branch", f"case-{location}", tip)
    if git(root, "diff", "--name-only", base, tip):
        raise RuntimeError("expected identical endpoints")
    return tip, expected, marker


def ranges(root):
    for name in (
        ".gitleaks.toml",
        ".gitleaksignore",
        ".gitignore",
        "go.mod",
        "scripts",
        ".githooks",
    ):
        source = Path(name)
        if source.is_dir():
            shutil.copytree(
                source, root / name, ignore=shutil.ignore_patterns("__pycache__")
            )
        else:
            shutil.copy(source, root)
    git_lab.initialize(root)
    git(root, "config", "user.name", "Local range probe")
    git(root, "config", "user.email", "fixture@example.invalid")
    git(root, "add", ".")
    git(root, "commit", "-qm", "clean base")
    base = git(root, "rev-parse", "HEAD")
    for location in ("merge", "second", "clean"):
        tip, expected, marker = graph(root, base, location)
        scan(
            root,
            "outgoing",
            expected,
            "scripts/secrets.sh",
            "outgoing",
            base,
            tip,
            probe=marker,
        )
        if expected:
            scan(
                root,
                "outgoing",
                expected,
                ".githooks/pre-push",
                stdin=f"refs/heads/probe {tip} refs/heads/probe {base}\n",
                probe=marker,
            )
            scan(
                root,
                "outgoing",
                expected,
                "scripts/quality.sh",
                "preflight",
                base,
                probe=marker,
            )
            if (root / "reports/gitleaks-current.json").read_text().strip() != "[]":
                raise RuntimeError(
                    "expected a clean snapshot before outgoing rejection"
                )
        print(f"outgoing merge graph: {location} OK", flush=True)


def clean_preflight(root):
    """Run the full positive path once, outside the regular negative suite."""
    git_lab.clone(Path.cwd(), root)
    command(root, "python3", "-I", "scripts/web.py", "install")
    git(root, "config", "user.name", "Local range probe")
    git(root, "config", "user.email", "fixture@example.invalid")
    base = git(root, "rev-parse", "HEAD")
    tip, _, _ = graph(root, base, "clean")
    scan(
        root,
        "outgoing",
        {},
        ".githooks/pre-push",
        stdin=f"refs/heads/probe {tip} refs/heads/probe {base}\n",
    )
    scan(
        root,
        "outgoing",
        {},
        "scripts/quality.sh",
        "preflight",
        base,
        case="clean-merge-preflight",
    )
    if (root / "reports/commit.txt").read_text().strip() != tip:
        raise RuntimeError("wrong clean merge tip")
    print("clean merge accepted by pre-push and full preflight", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--clean-preflight",
        action="store_true",
        help="also run a full positive preflight with Docker in a temporary clone of HEAD",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        ranges(Path(directory))
    if args.clean_preflight:
        with tempfile.TemporaryDirectory() as directory:
            clean_preflight(Path(directory) / "positive")
