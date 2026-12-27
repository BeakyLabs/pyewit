"""Verify the reports belong to this checkout and cover the required checks."""

import json
import subprocess
import sys
from pathlib import Path

from metrics import validate, within_limit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scan import verify_security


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
    verify_security(directory, data("security"))


if __name__ == "__main__":
    check(
        Path("reports"),
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    )
    print("required reports OK")
