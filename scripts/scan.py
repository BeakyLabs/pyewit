"""Run every required scan and keep the original reports even on policy failure."""

import json
import math
import os
import subprocess
import sys
from pathlib import Path


def array(value):
    if not isinstance(value, list):
        raise TypeError("expected array")
    return value


def high(value):
    rating = str(value).upper()
    if rating in {"HIGH", "CRITICAL"}:
        return True
    if rating in {"LOW", "MEDIUM", "UNKNOWN", "NONE", "", "MODERATE"}:
        return False
    score = float(rating)
    if not math.isfinite(score) or not 0 <= score <= 10:
        raise ValueError("invalid score")
    return score >= 7


def osv(report):
    blocked = False
    for result in array(report["results"]):
        for package in array(result["packages"]):
            groups = array(package.get("groups", []))
            for group in groups:
                blocked |= high(group.get("max_severity", "UNKNOWN"))
            for finding in array(package.get("vulnerabilities", [])):
                blocked |= high(
                    finding.get("database_specific", {}).get("severity", "UNKNOWN")
                )
                if finding.get("severity") and not groups:
                    raise ValueError("missing aggregate CVSS score")
    return blocked


def trivy(report):
    if (
        report["SchemaVersion"] != 2
        or not report["ArtifactName"]
        or not any(item.get("Type") == "gobinary" for item in array(report["Results"]))
    ):
        raise ValueError("incomplete image report")
    return any(
        high(issue["Severity"])
        for target in array(report["Results"])
        for issue in array(target.get("Vulnerabilities", []))
    )


def govuln(raw):
    config = roots = checked = blocked = False
    decoder = json.JSONDecoder()
    while raw.strip():
        raw = raw.lstrip()
        item, offset = decoder.raw_decode(raw)
        raw = raw[offset:]
        if "config" in item:
            config = item["config"]["scan_level"] == "symbol"
        if "SBOM" in item:
            roots = bool(item["SBOM"]["roots"])
        if "progress" in item:
            checked |= "Checking the code" in item["progress"]["message"]
        if "finding" in item:
            trace = array(item["finding"]["trace"])
            if not trace or not trace[0].get("module"):
                raise ValueError("missing trace")
            blocked |= bool(trace[0].get("function"))
    if not (config and roots and checked):
        raise ValueError("incomplete Go report")
    return blocked


def opengrep(report):
    if array(report["errors"]) or not array(report["paths"]["scanned"]):
        raise ValueError("incomplete analysis")
    return any(
        item["extra"]["severity"] == "ERROR" for item in array(report["results"])
    )


def evaluate(scanner, status, raw):
    # JSON mode with non-failing findings. OSV alone uses 1 for vulnerabilities.
    if status != 0 and not (scanner == "osv" and status == 1):
        raise ValueError("scan failed or interrupted")
    if scanner == "govulncheck":
        return govuln(raw)
    report = json.loads(raw)
    if scanner == "osv" and status and not report["results"]:
        raise ValueError("missing findings")
    return {"osv": osv, "trivy": trivy, "opengrep": opengrep}[scanner](report)


def check_targets(report, expected):
    scanned = set(array(report["paths"]["scanned"]))
    if not expected or expected - scanned or report.get("skipped_rules"):
        raise ValueError("incomplete source or rule set")


def commands():
    yield (
        "osv",
        "module",
        [
            "osv-scanner",
            "scan",
            "source",
            "--format",
            "json",
            "--all-vulns",
            "--all-packages",
            "--lockfile",
            "go.mod",
        ],
    )
    yield "govulncheck", "source", ["govulncheck", "-json", "./..."]
    yield (
        "opengrep",
        "source",
        [
            "opengrep",
            "scan",
            "--strict",
            "--json",
            "--config",
            ".opengrep.yml",
            "cmd",
            "internal",
            "scripts",
            "tests",
        ],
    )
    for tag in ("forgia", "forgia-gateway", "forgia-runner", "forgia-sandbox-manager"):
        image = (
            os.environ["FORGIA_IMAGE_PREFIX"]
            + "/"
            + tag
            + ":"
            + os.environ["FORGIA_VERSION"]
        )
        yield (
            "trivy",
            tag,
            [
                "trivy",
                "image",
                "--image-src",
                "docker",
                "--no-progress",
                "--scanners",
                "vuln",
                "--format",
                "json",
                image,
            ],
        )


def main():
    directory = Path("reports")
    directory.mkdir(exist_ok=True)
    results = {}
    for scanner, target, args in commands():
        name = f"{scanner}-{target}"
        output = directory / (
            name + (".jsonl" if scanner == "govulncheck" else ".json")
        )
        results[name] = "incomplete"
        try:
            with output.open("wb") as stream:
                task = subprocess.run(args, check=False, stdout=stream, timeout=600)
            blocked = evaluate(scanner, task.returncode, output.read_text())
            if scanner == "opengrep":
                tracked = subprocess.check_output(
                    ["git", "ls-files", "--", "*.go", "*.py"], text=True
                ).splitlines()
                check_targets(json.loads(output.read_text()), set(tracked))
            results[name] = "blocked" if blocked else "passed"
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            subprocess.TimeoutExpired,
        ) as exc:
            print(name, "incomplete", type(exc).__name__, file=sys.stderr)
        print(name, results[name], flush=True)
    (directory / "security.json").write_text(json.dumps(results, indent=2) + "\n")
    return int(len(results) != 7 or set(results.values()) != {"passed"})


if __name__ == "__main__":
    sys.exit(main())
