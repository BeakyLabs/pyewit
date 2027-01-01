import copy
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from metrics import METRICS, expected_counts, run, sources, validate, within_limit

from scripts.scan import (
    REQUIRED,
    assessment,
    check_targets,
    evaluate,
    report_path,
    verify_security,
)


def source(packages):
    return {
        "results": [
            {"source": {"path": "go.mod", "type": "lockfile"}, "packages": packages}
        ]
    }


def package(level):
    return {
        "package": {
            "name": "example.invalid/demo",
            "ecosystem": "Go",
            "version": "1.0.0",
        },
        "vulnerabilities": [{"id": "fixture"}],
        "groups": [{"ids": ["fixture"], "max_severity": str(level)}],
    }


def image(name, level):
    return {
        "SchemaVersion": 2,
        "ArtifactName": name,
        "Results": [
            {
                "Type": "gobinary",
                "Target": "pyewit",
                "Vulnerabilities": [{"VulnerabilityID": "fixture", "Severity": level}],
            }
        ],
    }


def go_messages():
    return [
        {"config": {"scan_level": "symbol"}},
        {"SBOM": {"roots": ["fixture"]}},
        {"progress": {"message": "Checking the code"}},
    ]


def security_fixture(directory):
    tracked = subprocess.check_output(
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
    ).split("\0")[:-1]
    if not tracked:
        raise ValueError("security fixture requires tracked Go or Python files")
    npm = source([package("LOW")])
    npm["results"][0]["packages"][0]["package"]["ecosystem"] = "npm"
    reports = {
        "osv-web": (1, json.dumps(npm)),
        "osv-module": (1, json.dumps(source([package("LOW")]))),
        "govulncheck-source": (0, "\n".join(map(json.dumps, go_messages()))),
        "opengrep-source": (
            0,
            json.dumps({"results": [], "errors": [], "paths": {"scanned": tracked}}),
        ),
    }
    summary = {}
    for name in REQUIRED:
        status, content = reports.get(
            name, (0, json.dumps(image(name.removeprefix("trivy-"), "MEDIUM")))
        )
        report_path(directory, name).write_text(content)
        summary[name] = assessment(name, status, content.encode())
    return summary


class Quality(unittest.TestCase):
    def test_verified_go_outside_hook(self):
        with (
            patch("metrics.shutil.which", return_value=None),
            tempfile.TemporaryDirectory() as work,
        ):
            actual = run("go", "env", "GOVERSION", cwd=work).strip()
        expected = next(
            line.split()[1]
            for line in Path("go.mod").read_text().splitlines()
            if line.startswith("go ")
        )
        self.assertEqual(actual, "go" + expected)

    def test_exact_counts(self):
        self.assertTrue(within_limit(1, 200))
        self.assertFalse(within_limit(1, 199))
        self.assertTrue(within_limit(1, 199 + 10000))
        self.assertFalse(within_limit(-1, 200))

    def test_coverage_from_sources(self):
        with tempfile.TemporaryDirectory() as work:
            expected = expected_counts(sources(Path(work)))
        valid = {
            name: {k: [v, v] for k, v in counts.items()}
            for name, counts in expected.items()
        }
        valid["total"] = {
            k: [sum(row[k] for row in expected.values())] * 2 for k in METRICS
        }
        validate(valid, expected)
        self.assertEqual(valid["runner"]["branches"], [0, 0])
        self.assertEqual(valid["sandboxmanager"]["branches"], [0, 0])
        self.assertGreater(valid["platform"]["branches"][1], 0)
        for component, key, counts in [
            ("total", "lines", [1, 1]),
            ("platform", "branches", [0, 0]),
            ("shared", "lines", [-1, -1]),
            ("gateway", "functions", [True, True]),
            ("platform", "functions", [2.0, 2.0]),
            ("shared", "lines", [1]),
            ("total", "branches", [99999, 100000]),
            ("gateway", "lines", [3, 2]),
        ]:
            report = copy.deepcopy(valid)
            report[component][key] = counts
            with (
                self.subTest(component=component, key=key, counts=counts),
                self.assertRaises(ValueError),
            ):
                validate(report, expected)
        for key in METRICS:
            report = copy.deepcopy(valid)
            for name in ("platform", "total"):
                report[name][key] = [n - 1 for n in report[name][key]]
            with self.assertRaisesRegex(ValueError, "source mismatch"):
                validate(report, expected)
        del valid["shared"]
        with self.assertRaisesRegex(ValueError, "missing component"):
            validate(valid, expected)

    def test_severity(self):
        for label in ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]:
            blocked = label in {"CRITICAL", "HIGH"}
            osv = source([package(label)])
            trivy = image("demo", label)
            self.assertEqual(evaluate("osv", 1, json.dumps(osv)), blocked)
            self.assertEqual(evaluate("trivy", 0, json.dumps(trivy)), blocked)
        for score in [0, 6.9, 7, 9.5]:
            raw = source([package(score)])
            self.assertEqual(evaluate("osv", 1, json.dumps(raw)), score >= 7)

    def test_osv_findings_match_status(self):
        clean = {"package": package("LOW")["package"]}
        for data in ({"results": []}, source([clean])):
            self.assertFalse(evaluate("osv", 0, json.dumps(data)))
        for code, data in [
            (1, {"results": []}),
            (1, {"results": [{"packages": []}]}),
            (1, {"results": [{"packages": [{}]}]}),
            (1, source([])),
            (1, source([{}])),
            (1, source([clean])),
            (1, source([package("LOW") | {"groups": []}])),
            (1, source([package("LOW") | {"vulnerabilities": [{"id": "another"}]}])),
            (1, source([package("LOW") | {"vulnerabilities": [{}]}])),
            (0, source([package("LOW")])),
            (True, source([package("LOW")])),
        ]:
            with (
                self.subTest(code=code, data=data),
                self.assertRaises((ValueError, TypeError, KeyError)),
            ):
                evaluate("osv", code, json.dumps(data))

    def test_empty_security_index(self):
        with (
            patch("subprocess.check_output", return_value=""),
            self.assertRaisesRegex(ValueError, "requires tracked"),
        ):
            security_fixture(None)

    def test_original_security_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            summary = security_fixture(directory)
            verify_security(directory, summary)
            for name in sorted(REQUIRED):
                path = report_path(directory, name)
                original = path.read_bytes()
                path.write_bytes(b"{}")
                with self.subTest(name=name), self.assertRaises((ValueError, KeyError)):
                    verify_security(directory, summary)
                path.write_bytes(original + b" ")
                with self.assertRaisesRegex(ValueError, "inconsistent"):
                    verify_security(directory, summary)
                path.write_bytes(original)
            name = "osv-module"
            for change in ({"result": "blocked"}, {"exit_code": 0}, {"exit_code": 2}):
                with self.assertRaises(ValueError):
                    verify_security(directory, summary | {name: summary[name] | change})
            raw = json.dumps(source([package("HIGH")])).encode()
            report_path(directory, name).write_bytes(raw)
            summary[name]["sha256"] = hashlib.sha256(raw).hexdigest()
            with self.assertRaisesRegex(ValueError, "blocked"):
                verify_security(directory, summary)

    def test_go_symbol(self):
        for called in [False, True]:
            frame = {"module": "fixture"}
            if called:
                frame["function"] = "Example"
            messages = go_messages() + [
                {"finding": {"osv": "fixture", "trace": [frame], "severity": "LOW"}}
            ]
            self.assertEqual(
                evaluate("govulncheck", 0, "\n".join(map(json.dumps, messages))), called
            )

    def test_rule_level(self):
        for level in ["ERROR", "WARNING", "INFO"]:
            report = {
                "results": [{"extra": {"severity": level}}],
                "errors": [],
                "paths": {"scanned": ["example.go"]},
            }
            self.assertEqual(
                evaluate("opengrep", 0, json.dumps(report)), level == "ERROR"
            )
        report["errors"] = [{"message": "incomplete"}]
        with self.assertRaises(ValueError):
            evaluate("opengrep", 0, json.dumps(report))

    def test_missing_target(self):
        report = {"paths": {"scanned": ["role.go"]}}
        check_targets(report, {"role.go"})
        with self.assertRaises(ValueError):
            check_targets(report, {"role.go", "role_test.go"})

    def test_fail_closed(self):
        for scanner in ["osv", "trivy", "govulncheck", "opengrep"]:
            for code, content in [(-15, "{}"), (2, "{}"), (0, "{"), (0, "{}"), (0, "")]:
                with (
                    self.subTest(scanner=scanner, code=code),
                    self.assertRaises((ValueError, KeyError)),
                ):
                    evaluate(scanner, code, content)
