"""Verify the reports belong to this checkout and cover the required checks."""

import json
import subprocess
from pathlib import Path

from metrics import validate, within_limit


def check(directory, sha):
    def data(name):
        return json.loads((directory / (name + ".json")).read_text())

    if (directory / "commit.txt").read_text().strip() != sha:
        raise ValueError("wrong commit")
    components = {"platform", "runner", "gateway", "sandboxmanager", "shared"}
    validate(data("coverage"), components | {"total"})
    duplicate = data("duplication")
    if set(duplicate) != components or not all(
        within_limit(*row) for row in duplicate.values()
    ):
        raise ValueError("duplication")
    for mode in ("outgoing", "current", "staged"):
        if data("gitleaks-" + mode) != []:
            raise ValueError("unresolved finding")
    results = data("security")
    expected = {
        "osv-module",
        "govulncheck-source",
        "opengrep-source",
        "trivy-forgia",
        "trivy-forgia-gateway",
        "trivy-forgia-runner",
        "trivy-forgia-sandbox-manager",
    }
    if set(results) != expected or set(results.values()) != {"passed"}:
        raise ValueError("security reports")
    for name in results:
        report = directory / (
            name + (".jsonl" if name.startswith("govuln") else ".json")
        )
        if not report.stat().st_size:
            raise ValueError("empty report")


if __name__ == "__main__":
    check(
        Path("reports"),
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    )
    print("required reports OK")
