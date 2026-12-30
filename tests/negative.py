"""Independent copies for negative quality probes, never a remote push."""

import fcntl
import json
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import git_lab
from diagnostics import capture
from metrics import within_limit

from reports import check, reject_credentials


def command(root, *args, stdin=None, fail=False, case="negative"):
    if args[0] == "git" or (root / ".git").exists():
        git_lab.verify(root)
    return capture(
        root, args, case=case, env=git_lab.isolated(), stdin=stdin, fail=fail
    )


def secrets(root):
    root.mkdir()
    for name in (".gitleaks.toml", "go.mod", "scripts", ".githooks"):
        if Path(name).is_dir():
            shutil.copytree(name, root / name)
        else:
            shutil.copy(name, root)
    git_lab.initialize(root)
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


def lint_and_modules(root):
    # Exercise the actual gates in a repository with no custom hook configuration.
    for name in ("cmd", "internal", "scripts", "tests", ".github", "compose"):
        shutil.copytree(name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in (
        "go.mod",
        "go.sum",
        ".golangci.yml",
        ".gitleaks.toml",
        ".gitleaksignore",
        ".gitignore",
    ):
        shutil.copy(name, root)
    git_lab.initialize(root)
    command(root, "git", "config", "user.name", "Local quality probe")
    command(root, "git", "config", "user.email", "fixture@example.invalid")
    package = root / "compose/full.yaml"
    correct = package.read_bytes()
    package.write_bytes(correct + b"# unexpected drift\n")
    output = command(root, "scripts/quality.sh", "quick", fail=True)
    if "Outdated Compose package" not in output:
        raise RuntimeError("Compose drift not detected")
    package.write_bytes(correct)
    config = root / ".golangci.yml"
    original = config.read_text()
    # A deliberately unmatched path triggers one configuration warning and
    # excludes no real files. The linter itself must exit successfully.
    config.write_text(
        original.replace(
            "issues:",
            """  exclusions:
    warn-unused: true
    paths:
      - "^absent-fixture-dir/"
issues:""",
            1,
        )
    )
    command(root, "git", "add", ".")
    command(root, "git", "commit", "-qm", "isolated warning")
    output = command(root, "scripts/lint.sh")

    def single_warning(text):
        if (
            text.count("level=warning") != 1
            or "absent-fixture-dir" not in text
            or "0 issues." not in text
            or "level=error" in text
        ):
            raise RuntimeError("expected exactly one lint warning, no issue")

    single_warning(output)
    for args in (("quick",), ("preflight", "HEAD")):
        single_warning(command(root, "scripts/quality.sh", *args, fail=True))
    print("one real warning, zero issues, exit 0: quick and preflight rejected")
    config.write_text(original)
    # A local replacement keeps this independent of both a registry and network.
    module = root / "unused"
    module.mkdir()
    original = (root / "go.mod").read_text()
    (module / "go.mod").write_text(
        original.replace("github.com/FucinaLabs/forgIA", "example.invalid/unused")
    )
    (root / "go.mod").write_text(
        original
        + "\nrequire example.invalid/unused v1.0.0\nreplace example.invalid/unused => ./unused\n"
    )
    diff = command(root, "scripts/quality.sh", "quick", fail=True)
    if "-require example.invalid/unused v1.0.0" not in diff:
        raise RuntimeError("unused dependency not detected")
    print("unused module rejected separately by go mod tidy -diff")


def duplicate_tests(root):
    # Identical token windows on two Go test lines in one component. The
    # unrelated component only adds unique tokens to the global denominator.
    block = ", ".join(str(n) for n in range(60))
    for name in ("A", "B"):
        (root / f"internal/runner/probe_{name}_test.go").write_text(
            f"package runner\n\nvar Probe{name} = []int{{{block}}}\n"
        )
    padding = ",\n".join(f"\t{n}" for n in range(1000, 1500))
    (root / "internal/shared/distinct_test.go").write_text(
        f"package shared\n\nvar Padding = []int{{\n{padding},\n}}\n"
    )
    command(root, "go", "test", "./internal/runner", "./internal/shared")
    log = command(root, "python3", "tests/metrics.py", "--quick", fail=True)
    table = json.loads((root / "reports/duplication.json").read_text())
    offenders = {k for k, v in table.items() if not within_limit(*v)}
    total = [sum(row[i] for row in table.values()) for i in (0, 1)]
    if (
        "duplication exceeds 0.5%" not in log
        or offenders != {"runner"}
        or table["runner"][0] != 2
        or not within_limit(*total)
        or total[0] * 200 >= total[1]
    ):
        raise RuntimeError(f"unexpected duplicate fixture counts {table}")
    print("test duplication blocked: runner", table["runner"], "aggregate", total)


def lock_wait():
    """Only our child sees this lock. The old five-second acquisition would fail."""
    with (
        tempfile.TemporaryDirectory() as work,
        (Path(work) / "golangci-lint.lock").open("a") as stream,
    ):
        fcntl.flock(stream, fcntl.LOCK_EX)
        release = threading.Timer(6, fcntl.flock, (stream, fcntl.LOCK_UN))
        start = time.monotonic()
        release.start()
        try:
            output = capture(
                Path.cwd(),
                ["scripts/lint.sh"],
                case="lint-wait",
                env=dict(os.environ, TMPDIR=work),
            )
            elapsed = time.monotonic() - start
        finally:
            release.cancel()
            release.join()
        if elapsed < 5.9 or "0 issues." not in output or "level=warning" in output:
            raise RuntimeError("expected serialized clean lint")
        print(f"private lock released after 6s, lint completed in {elapsed:.2f}s")


def defects(root):
    for path in ["cmd", "internal", "compose", "web/dist"]:
        shutil.copytree(path, root / path)
    for name in ["go.mod", "go.sum", ".golangci.yml"]:
        shutil.copy(name, root)
    file = root / "internal/shared/invalid.go"
    file.write_text("package shared\n\nfunc unusedProbe() {}\n")
    result = command(root, Path("scripts/lint.sh").resolve(), "./...", fail=True)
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
    file.unlink()
    record = root / "reports" / "synthetic.log"
    record.write_text("tenant-login-" + "0" * 64)
    try:
        reject_credentials(root / "reports")
    except ValueError:
        pass
    else:
        raise RuntimeError("credential in report undetected")
    record.unlink()
    try:
        check(root, "missing")
    except FileNotFoundError:
        pass
    else:
        raise RuntimeError("missing report accepted")


if __name__ == "__main__":
    lock_wait()
    with tempfile.TemporaryDirectory() as temp:
        secrets(Path(temp) / "secrets")
        lint_and_modules(Path(temp) / "quality")
        defects(Path(temp) / "broken")
        duplicate_tests(Path(temp) / "broken")
    print(
        "negative inputs rejected • types, unused, reports, both hooks, current, history"
    )
