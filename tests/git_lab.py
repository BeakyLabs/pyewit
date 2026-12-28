"""Git boundaries for disposable fixtures. Never mutate the caller's environment."""

import os
import subprocess
from pathlib import Path


def isolated(env=None):
    # Also drop numbered -c entries, tracing, identity, templates and future Git
    # variables. Do not unset them globally: the hook still needs its own index.
    source = os.environ if env is None else env
    return {
        **{k: v for k, v in source.items() if not k.startswith("GIT_")},
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0",
    }


def require(condition):
    if not condition:
        raise RuntimeError("unsafe Git fixture boundary")


def git(root, *args):
    return subprocess.check_output(
        ["git", *args], cwd=root, env=isolated(), stderr=subprocess.DEVNULL, text=True
    ).strip()


def fresh(path):
    require(path.is_absolute() and path.resolve() == path and not path.exists())


def verify(root, *, bare=False, shared=None):
    """Require the exact lab layout, including reciprocal linked worktree paths."""
    require(root.is_dir() and root.resolve() == root)
    dot = root / ".git"
    common = root if bare else dot
    admin = common
    if shared is not None:
        common = shared / ".git"
        require(not bare and shared.parent == root.parent and shared != root)
        require(dot.is_file() and not dot.is_symlink())
        admin = Path(dot.read_text().strip().removeprefix("gitdir: "))
        require(admin.parent == common / "worktrees" and admin.resolve() == admin)
        require((admin / "gitdir").read_text().strip() == str(dot))
    require(admin.is_dir() and common.is_dir())
    for item in (
        admin,
        common,
        admin / "index",
        admin / "commondir",
        admin / "config.worktree",
        common / "config",
        common / "objects",
        common / "objects/info",
        common / "refs",
        common / "hooks",
    ):
        require(item.resolve() == item)
    require(not (common / "objects/info/alternates").exists())
    require(not (common / "objects/info/http-alternates").exists())
    paths = git(
        root,
        "rev-parse",
        "--path-format=absolute",
        "--absolute-git-dir",
        "--git-common-dir",
        "--git-path",
        "index",
        "--git-path",
        "objects",
        "--is-bare-repository",
    ).splitlines()
    require(
        paths
        == [
            str(admin),
            str(common),
            str(admin / "index"),
            str(common / "objects"),
            str(bare).lower(),
        ]
    )
    if not bare:
        require(git(root, "rev-parse", "--show-toplevel") == str(root))
    keys = git(root, "config", "--name-only", "--list").splitlines()
    require(
        not any(
            k.startswith(("include.", "includeif.", "url."))
            or k.endswith((".receivepack", ".uploadpack"))
            for k in keys
        )
    )
    if "core.hookspath" in keys:
        hooks = Path(
            git(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks")
        )
        require(hooks.resolve() == hooks and hooks.is_relative_to(root))


def initialize(root):
    fresh(root / ".git")
    git(root, "init", "--quiet")
    verify(root)


def origin(repo, target):
    require(git(repo, "remote") == "origin")
    for mode in ([], ["--push"]):
        require(git(repo, "remote", "get-url", *mode, "--all", "origin") == str(target))


def destination(repo, remote, *, shared=None):
    require(remote == repo.parent / "remote.git")
    verify(repo, shared=shared)
    verify(remote, bare=True)
    require(not git(remote, "remote"))
    origin(repo, remote)


def seed(source, root):
    """Copy only the test tip and first-push base into a new local bare repo."""
    remote = root / "remote.git"
    fresh(remote)
    require(root.is_dir() and root.resolve() == root)
    require(git(source, "rev-parse", "--show-toplevel") == str(source))
    kind = git(source, "rev-parse", "--show-object-format")
    tip = git(source, "rev-parse", "--verify", "HEAD^{commit}")
    base = git(source, "rev-parse", "--verify", "origin/develop/0.2.0^{commit}")
    git(root, "init", "-q", "--bare", "--object-format=" + kind, str(remote))
    verify(remote, bare=True)
    git(
        remote,
        "fetch",
        "-q",
        "--no-tags",
        str(source),
        tip + ":refs/heads/source",
        base + ":refs/heads/develop/0.2.0",
    )
    return kind, tip, base


def clone(source, repo, *options):
    fresh(repo)
    require(source.resolve() == source and source.is_dir())
    git(repo.parent, "clone", "--quiet", "--no-local", *options, str(source), str(repo))
    verify(repo)
    origin(repo, source)
