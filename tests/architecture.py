"""Check all local import paths, including test dependencies and helpers."""

import shutil
import subprocess
import tempfile
from pathlib import Path

from git_lab import isolated

MODULE = "github.com/BeakyLabs/pyewit"
ROLES = ("platform", "gateway", "runner", "sandboxmanager")


def check(root):
    def go(*args):
        env = None if root == Path.cwd() else isolated()
        return subprocess.check_output(
            ["go", *args], cwd=root, env=env, text=True
        ).strip()

    if go("list", "-m") != MODULE or list(root.rglob("go.mod")) != [root / "go.mod"]:
        raise ValueError("one module required")
    fmt = '{{.ImportPath}} {{join .Imports " "}} {{join .TestImports " "}} {{join .XTestImports " "}}'
    graph = {}
    for line in go("list", "-buildvcs=false", "-f", fmt, "./...").splitlines():
        src, *targets = line.split()
        if "github.com/lib/pq" in targets and src != MODULE + "/internal/platform":
            raise ValueError(f"forbidden: {src} -> github.com/lib/pq")
        graph[src] = {node for node in targets if node.startswith(MODULE + "/")}
    for role in ROLES:
        entry = MODULE + "/cmd/" + role
        if MODULE + "/internal/" + role not in graph[entry]:
            raise ValueError(f"{entry} must start its own service")
    for start in graph:
        namespace, owner, *_ = (start.removeprefix(MODULE + "/") + "/").split("/")
        if namespace not in ("internal", "cmd"):
            continue
        pending, visited = [(start, [start])], set()
        while pending:
            node, path = pending.pop()
            if node in visited:
                continue
            visited.add(node)
            for dep in graph[node]:
                parts = dep.removeprefix(MODULE + "/").split("/")
                chain = [*path, dep]
                if parts[0] == "internal" and parts[1] not in {owner, "shared"}:
                    raise ValueError("forbidden: " + " -> ".join(chain))
                pending.append((dep, chain))


def fixture(root, name, dependency):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    target = (
        dependency if dependency == "github.com/lib/pq" else f"{MODULE}/{dependency}"
    )
    path.write_text(f'package {path.parent.name}\nimport _ "{target}"\n')


def negative():
    for src, via, dest in [
        ("internal/runner", None, "internal/platform"),
        ("internal/gateway", "bridge", "internal/runner"),
        ("internal/shared", None, "internal/platform"),
        ("internal/shared", "helper", "internal/platform"),
        ("internal/shared", None, "internal/platform/leaf"),
        ("internal/shared", "helper", "internal/platform/leaf"),
        ("cmd/gateway", None, "internal/platform"),
        ("internal/platform/example", None, "github.com/lib/pq"),
    ]:
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for file in ("go.mod", "go.sum"):
                shutil.copy(file, root)
            for tree in ("cmd", "internal"):
                shutil.copytree(tree, root / tree)
            if dest.endswith("/leaf"):
                (root / dest).mkdir()
                (root / dest / "leaf.go").write_text("package leaf\n")
            if via:
                fixture(root, via + "/proxy.go", dest)
            fixture(root, src + "/bad.go", via or dest)
            if src == "internal/shared" and dest == "internal/platform":
                # Platform now imports shared. Exercise the same forbidden edges
                # through test imports so go list can return the complete graph
                # instead of stopping at a production import cycle.
                (root / src / "bad.go").rename(root / src / "bad_test.go")
            if src.startswith("cmd"):
                f = root / src / "bad.go"
                f.write_text(f.read_text().replace("package gateway", "package main"))
            try:
                check(root)
            except ValueError as exc:
                if "forbidden:" not in str(exc) or dest not in str(exc):
                    raise
            else:
                raise RuntimeError(f"accepted {src} -> {dest}")
    print("architecture OK • 8 forbidden graphs rejected")


if __name__ == "__main__":
    check(Path.cwd())
    negative()
