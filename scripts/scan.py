"""Run every required scan and keep the original reports even on policy failure."""

import hashlib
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


def label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing identifier")
    return value


def osv(report, status):
    blocked = False
    found = False
    for result in array(report["results"]):
        label(result["source"]["path"])
        label(result["source"]["type"])
        packages = array(result["packages"])
        if not packages:
            raise ValueError("empty OSV package source")
        for package in packages:
            label(package["package"]["name"])
            label(package["package"]["ecosystem"])
            # --all-packages can also list packages without vulnerabilities.
            ids = set()
            for finding in array(package.get("vulnerabilities", [])):
                key = label(finding["id"])
                if key in ids:
                    raise ValueError("duplicate OSV finding")
                ids.add(key)
                blocked |= high(
                    finding.get("database_specific", {}).get("severity", "UNKNOWN")
                )
            grouped = set()
            for group in array(package.get("groups", [])):
                members = array(group["ids"])
                if not members or grouped.intersection(members):
                    raise ValueError("inconsistent OSV group")
                grouped.update(label(member) for member in members)
                blocked |= high(group["max_severity"])
            if ids != grouped:
                raise ValueError("OSV findings and groups differ")
            found |= bool(ids)
    if found != (status == 1):
        raise ValueError("OSV exit status disagrees with findings")
    return blocked


def trivy(report):
    if (
        report["SchemaVersion"] != 2
        or not label(report["ArtifactName"])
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
            label(item["finding"]["osv"])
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
    if type(status) is not int or (
        status != 0 and not (scanner == "osv" and status == 1)
    ):
        raise ValueError("scan failed or interrupted")
    if scanner == "govulncheck":
        return govuln(raw)
    report = json.loads(raw)
    if scanner == "osv":
        return osv(report, status)
    return {"trivy": trivy, "opengrep": opengrep}[scanner](report)


def check_targets(report, expected):
    scanned = set(array(report["paths"]["scanned"]))
    if not expected or expected - scanned or report.get("skipped_rules"):
        raise ValueError("incomplete source or rule set")


IMAGES = ("pyewit", "pyewit-gateway", "pyewit-runner", "pyewit-sandbox-manager")
REQUIRED = {"osv-module", "osv-web", "govulncheck-source", "opengrep-source"} | {
    f"trivy-{tag}" for tag in IMAGES
}


def report_path(directory, name):
    return directory / (name + (".jsonl" if name == "govulncheck-source" else ".json"))


def assessment(name, status, raw):
    scanner, target = name.split("-", 1)
    blocked = evaluate(scanner, status, raw.decode("utf-8"))
    if scanner == "osv":
        expected = "npm" if target == "web" else "Go"
        if not any(
            pkg["package"]["ecosystem"] == expected
            for result in json.loads(raw)["results"]
            for pkg in result["packages"]
        ):
            raise ValueError("unexpected ecosystem")
    if scanner == "opengrep":
        tracked = (
            subprocess.check_output(
                [
                    "git",
                    "ls-files",
                    "-z",
                    "--",
                    "*.go",
                    "*.py",
                    "web/*.ts",
                    "web/*.mjs",
                    "web/*.vue",
                ],
                text=True,
            )
            .rstrip("\0")
            .split("\0")
        )
        check_targets(json.loads(raw), set(tracked))
    if scanner == "trivy":
        image = json.loads(raw)["ArtifactName"].rsplit("/", 1)[-1]
        if image.split(":", 1)[0] != target:
            raise ValueError("wrong image")
    return {
        "exit_code": status,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "result": "blocked" if blocked else "passed",
    }


def verify_security(directory, summary):
    if not isinstance(summary, dict) or set(summary) != REQUIRED:
        raise ValueError("incomplete security summary")
    for name in sorted(REQUIRED):
        recorded = summary[name]
        raw = report_path(directory, name).read_bytes()
        actual = assessment(name, recorded["exit_code"], raw)
        if recorded != actual or actual["result"] != "passed":
            raise ValueError(f"{name}: inconsistent or blocked report")


def verify_scanned(report, image):
    metadata = report["Metadata"]
    if (
        "sha256:" + hashlib.sha256(report["ArtifactName"].encode()).hexdigest()
        != image["target"]
        or metadata["ImageID"] != image["id"]
        or metadata["DiffIDs"] != image["diff_ids"]
    ):
        raise ValueError("unexpected Trivy image")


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
    yield (
        "osv",
        "web",
        [
            "osv-scanner",
            "scan",
            "source",
            "--format",
            "json",
            "--all-vulns",
            "--all-packages",
            "--lockfile",
            "web/package-lock.json",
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
            "web",
        ],
    )
    for tag in IMAGES:
        image = (
            os.environ["PYEWIT_IMAGE_PREFIX"]
            + "/"
            + tag
            + ":"
            + os.environ["PYEWIT_VERSION"]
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
        output = report_path(directory, name)
        results[name] = {"exit_code": None, "result": "incomplete"}
        try:
            with output.open("wb") as stream:
                task = subprocess.run(args, check=False, stdout=stream, timeout=600)
            results[name]["exit_code"] = task.returncode
            raw = output.read_bytes()
            results[name]["sha256"] = hashlib.sha256(raw).hexdigest()
            if scanner == "trivy":
                tested = json.loads((directory / "images-2.json").read_text())
                report = json.loads(raw)
                if report["ArtifactName"] != args[-1]:
                    raise ValueError("unexpected Trivy target")
                verify_scanned(report, tested["images"][target])
            results[name] = assessment(name, task.returncode, raw)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            subprocess.TimeoutExpired,
        ) as exc:
            print(name, "incomplete", type(exc).__name__, file=sys.stderr)
        print(name, results[name]["result"], flush=True)
    (directory / "security.json").write_text(json.dumps(results, indent=2) + "\n")
    return int(
        set(results) != REQUIRED
        or any(r["result"] != "passed" for r in results.values())
    )


if __name__ == "__main__":
    sys.exit(main())
