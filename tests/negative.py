"""Independent copies for negative quality probes, never a remote push."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from reports import check


def command(root, *args, stdin=None, fail=False):
    result = subprocess.run(
        args, cwd=root, input=stdin, capture_output=True, text=True, check=False
    )
    if bool(result.returncode) != fail:
        raise RuntimeError(f"unexpected status {result.returncode} for {args[0]}")
    return result.stdout + result.stderr


def secrets(root):
    root.mkdir()
    for name in (".gitleaks.toml", "go.mod", "scripts", ".githooks"):
        if Path(name).is_dir():
            shutil.copytree(name, root / name)
        else:
            shutil.copy(name, root)
    command(root, "git", "init", "-q")
    command(root, "git", "config", "user.name", "Fixture")
    command(root, "git", "config", "user.email", "fixture@example.invalid")
    command(root, "git", "add", ".gitleaks.toml")
    command(root, "git", "commit", "-qm", "base")
    base = command(root, "git", "rev-parse", "HEAD").strip()
    sentinel = "FORGIA_TEST_MARKER_" + "Z" * 24
    sample = root / "probe.txt"
    sample.write_text(sentinel + "\n")
    command(root, "git", "add", "probe.txt")

    def blocks(mode, *args, stdin=None):
        output = command(root, *args, stdin=stdin, fail=True)
        report = (root / f"reports/gitleaks-{mode}.json").read_text()
        if (
            sentinel in output + report
            or json.loads(report)[0]["RuleID"] != "forgia-test-sentinel"
        ):
            raise RuntimeError("secret gate or redaction failed")

    blocks("staged", ".githooks/pre-commit")
    command(root, "git", "commit", "-qm", "synthetic input")
    tip = command(root, "git", "rev-parse", "HEAD").strip()
    blocks(
        "outgoing",
        ".githooks/pre-push",
        stdin=f"refs/heads/test {tip} refs/heads/test {base}\n",
    )
    blocks("current", "scripts/quality.sh", "preflight", base)
    sample.write_text("removed\n")
    command(root, "git", "commit", "-qam", "remove synthetic input")
    blocks("history", "scripts/secrets.sh", "history")


def defects(root):
    for path in ["cmd", "internal"]:
        shutil.copytree(path, root / path)
    for name in ["go.mod", "go.sum", ".golangci.yml"]:
        shutil.copy(name, root)
    file = root / "internal/shared/invalid.go"
    file.write_text("package shared\n\nfunc unusedProbe() {}\n")
    result = command(root, "golangci-lint", "run", "./...", fail=True)
    if "unusedProbe" not in result:
        raise RuntimeError("unused declaration not detected")
    file.write_text("package shared\n\nfunc Invalid() int { return true }\n")
    if "cannot use" not in command(root, "go", "vet", "./...", fail=True):
        raise RuntimeError("invalid type not detected")
    file.write_text(
        "package shared\n\nfunc Missing(x bool) bool { if x { return true }; return false }\n"
    )
    shutil.copytree("tests", root / "tests")
    shutil.copytree("scripts", root / "scripts")
    result = command(root, "python3", "tests/metrics.py", fail=True)
    if "incomplete" not in result:
        raise RuntimeError("expected an uncovered code failure")
    metrics = json.loads((root / "reports/coverage.json").read_text())
    hits, total = metrics["shared"]["branches"]
    if hits >= total:
        raise RuntimeError("uncovered branch not detected")
    try:
        check(root, "missing")
    except FileNotFoundError:
        pass
    else:
        raise RuntimeError("missing report accepted")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        secrets(Path(temp) / "secrets")
        defects(Path(temp) / "broken")
    print(
        "negative inputs rejected • types, unused, reports, both hooks, current, history"
    )
