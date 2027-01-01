"""Regression for a real pre-push inheriting a linked worktree's absolute GIT_DIR."""

import hashlib

import git_lab
from diagnostics import capture
from git_lab import git, require


def refs(repo):
    rows = git(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(row.split() for row in rows.splitlines())


def snapshot(repo):
    """Compare logical index entries, not Git's refreshable stat cache."""
    state = [
        git(repo, *args)
        for args in (
            ("symbolic-ref", "HEAD"),
            ("rev-parse", "HEAD", "--absolute-git-dir", "--git-common-dir"),
            ("ls-files", "-z", "--stage"),
            ("config", "--show-origin", "--list"),
            ("config", "user.name"),
            ("config", "user.email"),
            ("remote", "-v"),
            ("worktree", "list", "--porcelain"),
        )
    ]
    require(git(repo, "config", "core.hooksPath") == ".githooks")
    # Only the documented outputs of quick/intermediate can be regenerated.
    files = {}
    for path in repo.rglob("*"):
        rel = path.relative_to(repo)
        if rel.parts[0] in (".git", "reports", "bin") or path.is_dir():
            continue
        require(not path.is_symlink())
        files[str(rel)] = (
            path.stat().st_mode,
            hashlib.sha256(path.read_bytes()).digest(),
        )
    return state, files


def exercise(repo, remote, home):
    linked = repo.parent / "linked"
    git_lab.destination(repo, remote)
    git_lab.fresh(linked)
    git(repo, "worktree", "add", "-q", "-b", "linked", str(linked), "HEAD")
    env = git_lab.isolated({"HOME": str(home), "PATH": "/usr/bin:/bin"})

    def boundaries():
        git_lab.destination(repo, remote)
        git_lab.destination(linked, remote, shared=repo)

    boundaries()
    capture(linked, ["scripts/setup.sh"], env=env, case="environment")
    capture(
        linked,
        ["/bin/sh", "-ec", ". ./scripts/env.sh; pyewit_env quick; scripts/build.sh"],
        env=env,
        case="environment",
    )
    for caller, sibling in ((repo, linked), (linked, repo)):
        boundaries()
        before = snapshot(sibling)
        with (caller / "README.md").open("a") as out:
            out.write("\nHook boundary probe\n")
        git(caller, "add", "README.md")
        capture(
            caller,
            ["git", "commit", "-qm", "hook boundary"],
            env=env,
            case="environment",
        )
        # Worktree listings legitimately change during the intended commit.
        require(snapshot(sibling)[1] == before[1])
        branch = git(caller, "branch", "--show-current")
        tip = git(caller, "rev-parse", "HEAD")
        require(
            git(caller, "rev-parse", "--show-object-format")
            == git(remote, "rev-parse", "--show-object-format")
        )
        marker = caller / "tests/test_zz_reject.py"
        with marker.open("x") as out:
            out.write('raise RuntimeError("intentional policy rejection")\n')
        for attempt in (1, 2, 3):
            reject = attempt < 3
            if not reject:
                marker.unlink()
            boundaries()
            local, published = refs(caller), refs(remote)
            pair = snapshot(caller), snapshot(sibling)
            if not reject:
                local["refs/remotes/origin/" + branch] = tip
                published["refs/heads/" + branch] = tip
            try:
                capture(
                    caller,
                    ["git", "push", "origin", branch],
                    env=env,
                    case="environment",
                    fail=reject,
                    expected="intentional policy rejection"
                    if reject
                    else "foreground processes",
                )
            finally:
                boundaries()
                require(pair == (snapshot(caller), snapshot(sibling)))
                require(refs(caller) == local and refs(remote) == published)
            stamp = caller / "reports/quality-intermediate.txt"
            expected = ["policy", "1"] if reject else ["complete", "0"]
            require(stamp.read_text().split() == [tip, *expected])
            print(
                f"{caller.name}: real pre-push {attempt}, {expected[0]}, both worktrees unchanged",
                flush=True,
            )
