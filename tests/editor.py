"""Prepare and observe real editor actions. Only the operator commits and pushes."""

import argparse
import json
import os
import platform
import re
import shutil
import tempfile
import time
from pathlib import Path

from diagnostics import capture
from environment import require

BRANCH = "editor-probe"
PROBE = "package shared\n\nfunc Broken() int { return true }\n"
BASE = "origin/develop/0.2.0"


def run(root, *args):
    return capture(root, args, case="editor", stdout_only=True).strip()


def git(root, *args):
    return run(root, "git", "--no-optional-locks", *args)


def destination(repo):
    remote = repo.parent / "remote.git"
    require(remote.is_dir() and not remote.is_symlink(), "missing test remote")
    require(git(repo, "remote") == "origin", "unexpected remotes")
    for args in ((), ("--push",)):
        require(
            git(repo, "remote", "get-url", *args, "--all", "origin") == str(remote),
            "unsafe remote",
        )
    require(
        git(remote, "rev-parse", "--is-bare-repository") == "true"
        and not git(remote, "remote"),
        "unexpected destination",
    )
    require(git(repo, "branch", "--show-current") == BRANCH, "unexpected branch")
    return remote


def stage(repo, n):
    require(not git(repo, "status", "--porcelain"), "unexpected changes")
    with (repo / "README.md").open("a") as out:
        out.write(f"\nEditor fixture {n}\n")
    git(repo, "add", "README.md")
    return git(repo, "write-tree")


def prepare(client):
    source = Path.cwd()
    kind = git(source, "rev-parse", "--show-object-format")
    base = git(source, "rev-parse", "--verify", BASE + "^{commit}")
    tip = git(source, "rev-parse", "HEAD")
    parent = Path.home() / ".cache/forgia"
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="editor-", dir=parent)).resolve()
    remote = root / "remote.git"
    repo = root / "workspace"
    git(root, "init", "-q", "--bare", "--object-format=" + kind, str(remote))
    git(
        remote,
        "fetch",
        "-q",
        "--no-tags",
        str(source),
        tip + ":refs/heads/source",
        base + ":refs/heads/develop/0.2.0",
    )
    git(root, "clone", "-q", "--no-local", "-b", "source", str(remote), str(repo))
    git(repo, "switch", "--no-track", "-qc", BRANCH)
    git(repo, "config", "user.name", "Editor test")
    git(repo, "config", "user.email", "editor@example.invalid")
    destination(repo)
    require(git(repo, "rev-parse", BASE) == base, "missing first publication base")
    run(repo, "scripts/setup.sh")
    run(repo, "scripts/doctor.sh")
    data = {
        "client": client,
        "uid": os.getuid(),
        "arch": platform.machine(),
        "source": tip,
        "tree": stage(repo, 1),
        "phase": 1,
    }
    (root / "session.json").write_text(json.dumps(data))
    print(
        "Open this folder in the selected client and run python3 -B tests/editor.py watch"
    )
    print(repo, flush=True)
    return repo


def stamp(repo, mode):
    path = repo / "reports" / f"quality-{mode}.txt"
    return path.read_text().split() if path.exists() else []


def remote_tip(remote):
    return git(remote, "for-each-ref", "--format=%(objectname)", "refs/heads/" + BRANCH)


def advance(repo, state):
    remote = destination(repo)
    phase = state["phase"]
    head = git(repo, "rev-parse", "HEAD")
    tip = remote_tip(remote)
    invalid = repo / "internal/shared/editor_broken.go"
    if phase in (1, 3):
        before = state["source"] if phase == 1 else state["first"]
        if head == before:
            return False
        require(
            git(repo, "rev-parse", "HEAD^") == before
            and git(repo, "rev-parse", "HEAD^{tree}") == state["tree"],
            "unexpected commit",
        )
        require(
            stamp(repo, "quick") == [before, "complete", "0"],
            "missing pre-commit evidence",
        )
        if phase == 1:
            state["first"] = head
        else:
            require(tip == before, "second commit already published")
            state["second"] = head
            with invalid.open("x") as out:
                out.write(PROBE)
    elif phase == 2:
        if not tip:
            return False
        require(
            head == tip == state["first"]
            and stamp(repo, "intermediate") == [head, "complete", "0"],
            "wrong first publication",
        )
        if (
            git(
                repo,
                "for-each-ref",
                "--format=%(upstream:short)",
                "refs/heads/" + BRANCH,
            )
            != "origin/" + BRANCH
        ):
            return False
        state["tree"] = stage(repo, 2)
    elif phase == 4:
        require(
            tip == state["first"] and head == state["second"],
            "destination changed during negative test",
        )
        result = stamp(repo, "intermediate")
        if not result or result[0] != head:
            return False
        require(result == [head, "vet", "1"], "expected a Go type failure")
        require(
            invalid.is_file()
            and not invalid.is_symlink()
            and invalid.read_text() == PROBE,
            "probe changed",
        )
        require(not git(repo, "ls-files", "--", str(invalid)), "unstage the probe")
        state["blocked_remote"] = tip
        invalid.unlink()
    elif phase == 5:
        if tip == state["first"]:
            return False
        require(
            head == tip == state["second"]
            and stamp(repo, "intermediate") == [head, "complete", "0"],
            "wrong final publication",
        )
        require(
            (repo / "bin/platform").is_file()
            and (repo / "reports/gitleaks-outgoing.json").is_file(),
            "missing hook results",
        )
        state["published"] = tip
    else:
        raise RuntimeError("invalid test state")
    state["phase"] += 1
    return True


def controlled_files(repo):
    expected = {
        "bin/platform",
        "bin/gateway",
        "bin/runner",
        "bin/sandboxmanager",
        "reports/quality-quick.txt",
        "reports/quality-intermediate.txt",
        "reports/gitleaks-outgoing.json",
        "reports/gitleaks-staged.json",
        "reports/duplication.json",
        "reports/lint.log",
    }
    ignored = git(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    return set(ignored.split("\0")) - {""} == expected


def cleanup(repo, state):
    root = repo.parent
    remote = destination(repo)
    require(
        root.parent == (Path.home() / ".cache/forgia").resolve()
        and root.name.startswith("editor-")
        and repo.name == "workspace"
        and repo.resolve() == repo
        and root.stat().st_uid == os.getuid(),
        "outside managed test",
    )
    require(
        state["phase"] == 6
        and remote_tip(remote) == state["published"]
        and not git(repo, "status", "--porcelain"),
        "incomplete or dirty test",
    )
    require(
        set(
            git(
                repo, "for-each-ref", "--format=%(refname:short)", "refs/heads"
            ).splitlines()
        )
        == {"source", BRANCH},
        "extra local branches",
    )
    require(
        set(git(remote, "for-each-ref", "--format=%(refname:short)").splitlines())
        == {"source", BRANCH, "develop/0.2.0"},
        "extra remote refs",
    )
    require(controlled_files(repo), "unexpected ignored files")
    require(
        not git(repo, "tag", "--list") and not git(repo, "stash", "list"),
        "extra local data",
    )
    require(
        git(repo, "rev-parse", "HEAD") == state["second"] == state["published"]
        and git(repo, "rev-parse", "source") == state["source"]
        and git(repo, "rev-parse", "HEAD^^") == state["source"],
        "changed history",
    )
    require(
        {p.name for p in root.iterdir()} == {"workspace", "remote.git", "session.json"},
        "additional session data",
    )
    result = root.with_name(root.name + "-result.json")
    with result.open("x") as out:
        json.dump(state, out, indent=2)
    print("Verified both tips and the rejected push. Result:", result, flush=True)
    os.chdir(root.parent)
    shutil.rmtree(root)


def simulate():
    """Exercise the observer and cleanup with the CLI, never count this as GUI."""
    repo = prepare("simulation")
    state = json.loads((repo.parent / "session.json").read_text())
    for step in range(1, 6):
        destination(repo)
        if step in (1, 3):
            git(repo, "commit", "-qm", "local test")
        else:
            args = [
                "git",
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.file.allow=always",
                "push",
            ]
            if step == 2:
                args.extend(["-u", "origin", BRANCH])
            capture(
                repo,
                args,
                case="editor",
                fail=step == 4,
                expected="cannot use true" if step == 4 else None,
            )
        require(advance(repo, state), "missing action")
    extra = repo / ".env"
    with extra.open("x") as out:
        out.write("preserve")
    require(not controlled_files(repo), "unexpected ignored file accepted")
    extra.unlink()
    cleanup(repo, state)


def watch():
    repo = Path.cwd()
    require(
        repo.parent.parent == (Path.home() / ".cache/forgia").resolve()
        and re.fullmatch("editor-[a-z0-9_]{8}", repo.parent.name),
        "not an editor test",
    )
    path = repo.parent / "session.json"
    state = json.loads(path.read_text())
    require(
        state["uid"] == os.getuid() and repo.name == "workspace",
        "wrong test account or directory",
    )
    steps = [
        "Commit 1",
        "Publish Branch to origin",
        "Commit 2",
        "Push (expect rejection, leave the Go file unstaged)",
        "Push again after automatic repair",
    ]
    while state["phase"] <= len(steps):
        print(steps[state["phase"] - 1], flush=True)
        while not advance(repo, state):
            time.sleep(1)
        path.write_text(json.dumps(state))
    cleanup(repo, state)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["local", "ssh", "watch", "simulate"])
    args = parser.parse_args()
    require(os.geteuid() != 0, "use a regular Linux account")
    if args.action == "simulate":
        simulate()
    elif args.action == "watch":
        watch()
    else:
        prepare(args.action)
