"""Select the isolated installation job. Only reasons, never paths, reach Actions."""

import json
import os
import re
import subprocess
from pathlib import Path

# Setup and its self-test exercise the hooks, including their build, Go tests,
# policy tests, and source discovery. Include the harness itself and CI wiring.
TREES = (
    b"scripts/",
    b"web/",
    b".githooks/",
    b"tests/",
    b"cmd/",
    b"internal/",
    b".github/workflows/",
)
FILES = {
    b"go.mod",
    b"go.sum",
    b"go.work",
    b"go.work.sum",
    b".gitignore",
    b".gitleaks.toml",
    b".gitleaksignore",
    b".golangci.yml",
    b".opengrep.yml",
    b".semgrepignore",
    b".gitmodules",
    b".gitattributes",
    b"pyproject.toml",
    b"ruff.toml",
    b".ruff.toml",
    b".github/actionlint.yaml",
    b".github/actionlint.yml",
}


def git(*args):
    return subprocess.check_output(
        ["git", *args], stderr=subprocess.DEVNULL, timeout=90
    )


def commit(sha):
    if not isinstance(sha, str) or not re.fullmatch(
        r"[a-f0-9]{40}(?:[a-f0-9]{24})?", sha
    ):
        raise ValueError("invalid sha")
    if git("rev-parse", "--verify", sha + "^{commit}").strip() != sha.encode():
        raise ValueError("unavailable commit")
    return sha


def select(event, payload, manual=False):
    if event == "workflow_dispatch":
        return (True, "manual") if manual else (False, "manual-disabled")
    if event == "schedule":
        return False, "history-only"
    try:
        if event == "push":
            base, tip = commit(payload["before"]), commit(payload["after"])
            git("merge-base", "--is-ancestor", base, tip)
        elif event == "pull_request":
            pr = payload["pull_request"]
            base, tip = commit(pr["base"]["sha"]), commit(pr["head"]["sha"])
            bases = git("merge-base", "--all", base, tip).splitlines()
            if len(bases) != 1:
                return True, "ambiguous-base"
            base = bases[0].decode("ascii")
        else:
            return True, "unknown-event"
        if git("rev-parse", "--is-shallow-repository").strip() != b"false":
            return True, "shallow"
        # Include intermediate changes even if the final tree reverts them.
        # Treat renames as delete + add so both ends are checked.
        paths = git(
            "log",
            "--format=",
            "--name-only",
            "-z",
            "--no-renames",
            "--diff-merges=first-parent",
            base + ".." + tip,
        )
        if any(p.startswith(TREES) or p in FILES for p in paths.split(b"\0")):
            return True, "setup-or-hook-dependency"
        return False, "unrelated"
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return True, "unavailable-range"


if __name__ == "__main__":
    try:
        data = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    except (OSError, KeyError, ValueError):
        data = {}
    event = os.environ["GITHUB_EVENT_NAME"]
    run, reason = select(event, data, os.environ.get("COLD_REQUEST") == "true")
    decision = str(run).lower()
    print(
        f"event={event} sha={os.environ['GITHUB_SHA']} cold_job={decision} reason={reason}"
    )
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"run={decision}\nreason={reason}", file=out)
