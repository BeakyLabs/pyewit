"""Verify the reports belong to this checkout and cover the required checks."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from metrics import (
    duplication_counts,
    expected_counts,
    sources,
    validate,
    verify_profile,
    within_limit,
)
from site_checks import verify_sites

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.distribution import tested_images
from scripts.scan import verify_scanned, verify_security


def reject_credentials(directory):
    marker = re.compile(rb"tenant-login-[a-f0-9]{64}|obsolete-[a-f0-9-]{36}")
    for path in directory.rglob("*"):
        if path.is_file() and marker.search(path.read_bytes()):
            raise ValueError("credential in report")


def check(directory, sha):
    reject_credentials(directory)

    def data(name):
        return json.loads((directory / (name + ".json")).read_text())

    if (directory / "commit.txt").read_text().strip() != sha:
        raise ValueError("wrong commit")
    with tempfile.TemporaryDirectory() as work:
        items = list(sources(Path(work)))
    validate(data("coverage"), expected_counts(items))
    verify_profile(directory, items)
    duplicate = data("duplication")
    if duplicate != duplication_counts(items) or not all(
        within_limit(*row) for row in duplicate.values()
    ):
        raise ValueError("duplication")
    for mode in ("outgoing", "current", "staged"):
        if data("gitleaks-" + mode) != []:
            raise ValueError("unresolved finding")
    verify_security(directory, data("security"))
    tested = tested_images(sha)
    worker = data("images-2")["environment"]
    if data("fixture-builder") != {
        field: worker[field] for field in ("driver", "buildkit", "worker", "exporter")
    }:
        raise ValueError("fixture builder differs from candidate")
    verify_sites(directory, tested["forgia"]["id"])
    for image, record in tested.items():
        verify_scanned(data("trivy-" + image), record)
    web = data("web-duplication")["statistics"]["total"]
    if (
        web["lines"] <= 0
        or web["sources"] <= 0
        or not within_limit(web["duplicatedLines"], web["lines"])
    ):
        raise ValueError("web duplication")
    binary = Path(
        subprocess.check_output(
            [sys.executable, "-I", "scripts/web.py", "check"], text=True
        ).strip()
    )
    subprocess.run(
        [
            binary / "node",
            "scripts/coverage.mjs",
            "--verify",
            str((directory / "web").resolve()),
        ],
        cwd="web",
        check=True,
    )
    frontend = data("web/coverage-summary")["total"]
    aggregate = {}
    for metric, (hit, total) in data("coverage")["total"].items():
        measured = frontend[metric]
        aggregate[metric] = [hit + measured["covered"], total + measured["total"]]
    print("Combined coverage", aggregate)
    if len(list((directory / "screens").glob("*.png"))) != 24:
        raise ValueError("incomplete browser captures")


if __name__ == "__main__":
    check(
        Path("reports"),
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    )
    print("required reports OK")
