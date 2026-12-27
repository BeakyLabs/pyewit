"""Prove each historical Gitleaks exception in a disposable, full local clone."""

import json
import secrets
import tempfile
from pathlib import Path

from negative import command

DIAGNOSTICS = "tests/unit/diagnostics.test.mjs"
GENERIC = "generic-api-key"
REVIEWED = (
    ("bc6b39066be0", DIAGNOSTICS, "private-key", 515, 517),
    ("d8f155e9fa49", DIAGNOSTICS, GENERIC, 497, 497),
    ("d8f155e9fa49", "tests/unit/keyring.test.ts", GENERIC, 87, 87),
    ("d8f155e9fa49", "tests/integration/api/hardening.ts", GENERIC, 45, 45),
    ("3a3d5ff0b8eb", DIAGNOSTICS, GENERIC, 290, 290),
)


def git(root, *args):
    return command(root, "git", *args).strip()


def scan(root, mode, expected, *args, stdin=None, probe=None):
    """Require the actual scanner exit and an exact, freshly generated report."""
    report = root / "reports" / f"gitleaks-{mode}.json"
    report.unlink(missing_ok=True)
    log = command(root, *args, stdin=stdin, fail=bool(expected))
    raw = report.read_text()
    if probe and probe in raw + log:
        raise RuntimeError(f"{mode}: unredacted probe")
    findings = json.loads(raw)
    actual = {}
    for hit in findings:
        if "REDACTED" not in hit["Secret"]:
            raise RuntimeError(f"{mode}: missing redaction")
        key = hit["Fingerprint"]
        if mode in {"history", "outgoing"}:
            identity = (
                f"{hit['Commit']}:{hit['File']}:{hit['RuleID']}:{hit['StartLine']}"
            )
            if identity != key:
                raise RuntimeError(f"{mode}: unexpected fingerprint format")
        else:
            key = hit["RuleID"]
        actual[key] = hit["EndLine"]
    if len(actual) != len(findings) or actual != expected:
        raise RuntimeError(f"{mode}: unexpected set of findings")


def history(root, expected):
    scan(root, "history", expected, "scripts/secrets.sh", "history")


def reviewed(root):
    path = root / ".gitleaksignore"
    original = path.read_bytes()
    ids = original.decode().splitlines()
    expected = {}
    for prefix, file, rule, start, end in REVIEWED:
        sha = git(root, "rev-parse", "--verify", prefix + "^{commit}")
        expected[f"{sha}:{file}:{rule}:{start}"] = end
    if len(ids) != len(expected) or set(ids) != set(expected):
        raise RuntimeError("only the five individual full fingerprints are permitted")
    path.unlink()
    history(root, expected)
    print("history without exceptions: 5 exact matches", flush=True)
    for key, end in expected.items():
        path.write_text("".join(f"{fp}\n" for fp in ids if fp != key))
        history(root, {key: end})
        print("restored exactly one finding:", key, flush=True)
    path.write_bytes(original)
    history(root, {})
    print("history with reviewed fingerprints: 0 findings", flush=True)


def probe_commit(root, path, number, rule, value, line):
    """Run the real hooks with local input only. Never contact a remote."""
    file = root / path
    if file.exists():
        raise RuntimeError("fixture path already occupied")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("\n" * (number - 1) + line + "\n")
    git(root, "add", "--", path)
    scan(root, "staged", {rule: number}, ".githooks/pre-commit", probe=value)
    base = git(root, "rev-parse", "HEAD")
    git(root, "commit", "-qm", "temporary scanner probe")
    tip = git(root, "rev-parse", "HEAD")
    finding = {f"{tip}:{path}:{rule}:{number}": number}
    scan(
        root,
        "outgoing",
        finding,
        ".githooks/pre-push",
        probe=value,
        stdin=f"refs/heads/probe {tip} refs/heads/probe {base}\n",
    )
    scan(
        root,
        "current",
        {rule: number},
        "scripts/quality.sh",
        "preflight",
        base,
        probe=value,
    )
    print(
        f"{path}:{number} at {tip[:12]} rejected by both hooks and preflight",
        flush=True,
    )
    return finding


def check_ref_coverage(root, existing):
    """Exercise independent branch, tag and merge changes outside HEAD."""
    expected = existing.copy()

    def probe(name, *parents):
        marker = "FORGIA_TEST_MARKER_" + secrets.token_hex(12).upper()
        blob = command(
            root, "git", "hash-object", "-w", "--stdin", stdin=marker + "\n"
        ).strip()
        tree = command(
            root, "git", "mktree", stdin=f"100644 blob {blob}\t{name}\n"
        ).strip()
        commit = git(root, "commit-tree", tree, *parents, "-m", "temporary ref probe")
        expected[f"{commit}:{name}:forgia-test-sentinel:1"] = 1
        return commit

    # Only the second parent contains its marker. The merge adds a different one.
    other = probe("second-parent-probe.txt")
    for ref, commit in [
        ("refs/remotes/origin/other-test-branch", probe("branch-probe.txt")),
        ("refs/tags/other-test-tag", probe("tag-probe.txt")),
        (
            "refs/remotes/origin/other-test-merge",
            probe("merge-probe.txt", "-p", "HEAD", "-p", other),
        ),
    ]:
        git(root, "update-ref", ref, commit, "")
        if (
            git(root, "for-each-ref", "--contains", commit, "--format=%(refname)")
            != ref
        ):
            raise RuntimeError("probe must be reachable only from its own ref")

    history(root, expected)
    evidence = (root / "reports/gitleaks-history-scope.txt").read_text().splitlines()
    if evidence != [
        "head=" + git(root, "rev-parse", "HEAD"),
        "reachable=" + git(root, "rev-list", "--all", "--count"),
        "shallow=false",
        *git(root, "for-each-ref", "--format=%(objectname) %(refname)").splitlines(),
    ]:
        raise RuntimeError("incorrect history scope")
    print("history detects branch, tag, second-parent and merge probes")

    shallow = root.parent / "shallow"
    command(
        root,
        "git",
        "clone",
        "--quiet",
        "--no-local",
        "--depth=1",
        str(root),
        str(shallow),
    )
    message = command(shallow, "scripts/secrets.sh", "history", fail=True)
    if "shallow" not in message or (shallow / "reports/gitleaks-history.json").exists():
        raise RuntimeError("expected rejection before scanning the shallow clone")
    print("shallow checkout rejected before scanning")


def verify(root):
    source = Path.cwd()
    if git(source, "rev-parse", "--is-shallow-repository") != "false":
        raise RuntimeError("full history required")
    command(source, "git", "clone", "--quiet", "--no-local", str(source), str(root))
    # Also include local tags and remote-tracking refs that a normal clone can omit.
    git(root, "fetch", "--quiet", "--no-tags", "origin", "refs/*:refs/probe/*")
    if set(git(root, "rev-list", "--all").splitlines()) != set(
        git(source, "rev-list", "--all").splitlines()
    ):
        raise RuntimeError("incomplete clone")
    git(root, "config", "user.name", "Local scanner fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    reviewed(root)
    marker = "FORGIA_TEST_MARKER_" + secrets.token_hex(12).upper()
    first = probe_commit(root, "probe.txt", 1, "forgia-test-sentinel", marker, marker)
    history(root, first)
    git(root, "rm", "-q", "--", "probe.txt")
    git(root, "commit", "-qm", "retire temporary marker")
    # Keep the synthetic key above the generic rule's 3.5-bit entropy floor.
    # Unconstrained random hex occasionally falls below it, even at 36 chars.
    rng = secrets.SystemRandom()
    value = "".join(rng.sample("0123456789abcdef" * 2, 32)) + secrets.token_hex(2)
    second = probe_commit(root, DIAGNOSTICS, 290, GENERIC, value, f'api_key="{value}"')
    history(root, first | second)
    print("both new findings still block full history")
    check_ref_coverage(root, first | second)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder) / "isolated")
