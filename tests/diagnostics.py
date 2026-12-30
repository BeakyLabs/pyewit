"""Bounded failure evidence for subprocess probes, independent of temporary trees."""

import json
import os
import re
import secrets
import subprocess
import time
from pathlib import Path

RUN_ID = secrets.token_hex(8)
# Never forward raw output, paths, command arguments, environment or stdin.
# Only known messages can contribute to the excerpt.
HINTS = (
    "parallel golangci-lint is running",
    "Timeout exceeded",
    "context deadline exceeded",
    "no space left on device",
    "permission denied",
    "connection refused",
    "failed to download",
    "unable to open database",
    "database is locked",
    "cannot use true",
    "leaks found",
    "missing executable",
    "integrity failure",
    "bad cached asset",
    "incompatible ruff",
    "duplication exceeds 0.5%",
    "untracked files",
    "expected exactly one lint warning",
    "level=warning",
    "0 issues.",
    "existing executable",
    "unsafe remote",
    "no upstream",
)
STAGES = {
    "setup",
    "secrets",
    "whitespace",
    "format",
    "modules",
    "vet",
    "lint",
    "ruff",
    "actionlint",
    "duplication",
    "outgoing",
    "go-test",
    "architecture",
    "policy",
    "build",
    "process",
    "snapshot",
    "coverage",
    "negative",
    "merge",
    "images",
    "compose",
    "scanners",
    "reports",
    "package",
    "complete",
}
TOOLS = {
    "git",
    "python3",
    "go",
    "golangci-lint",
    "lint.sh",
    "pre-push",
    "pre-commit",
    "quality.sh",
    "secrets.sh",
    "doctor.sh",
    "setup.sh",
}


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


def revision(root):
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            env=isolated(),
            capture_output=True,
            timeout=5,
            check=False,
        )
        sha = result.stdout.strip()
        if result.returncode == 0 and re.fullmatch(
            rb"[a-f0-9]{40}(?:[a-f0-9]{24})?", sha
        ):
            return sha.decode("ascii")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def failure(root, case, tool, output, started, code):
    stages = re.findall(r"^forgia-stage=([a-z-]+)$", output, re.MULTILINE)
    stage = next((s for s in reversed(stages) if s in STAGES), "command")
    normalized = output.lower().replace("no leaks found", "")
    hints = [s for s in HINTS if s.lower() in normalized]
    if code == 124:
        hints.insert(0, "time limit reached")
    if stage == "command" and tool in TOOLS:
        stage = tool.removesuffix(".sh")
    evidence = {
        "test": case,
        "run": RUN_ID,
        "stage": stage,
        "tool": tool if tool in TOOLS else "subprocess",
        "sha": revision(root) or revision(Path.cwd()) or "unavailable",
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "exit_code": code,
        "excerpt": " | ".join(hints)[:200] or "no recognized diagnostic",
    }
    # The caller (not the disposable clone) retains the sanitized record.
    message = json.dumps(evidence, sort_keys=True)
    try:
        folder = Path("reports")
        folder.mkdir(exist_ok=True)
        with (folder / f"failure-{RUN_ID}.jsonl").open("a") as out:
            print(message, file=out)
    except OSError:
        pass
    raise RuntimeError(message)


def capture(
    root,
    args,
    *,
    case,
    stdin=None,
    env=None,
    fail=False,
    expected=None,
    stdout_only=False,
):
    started = time.monotonic()
    tool = Path(args[0]).name
    try:
        result = subprocess.run(
            args,
            cwd=root,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except (OSError, ValueError):
        result = None
    if result is None:
        failure(root, case, tool, "", started, None)
    output = result.stdout + result.stderr
    if bool(result.returncode) != fail or (
        expected is not None and expected not in output
    ):
        failure(root, case, tool, output, started, result.returncode)
    return result.stdout if stdout_only else output
