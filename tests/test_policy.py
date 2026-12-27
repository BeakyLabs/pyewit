import json
import unittest

from metrics import METRICS, validate, within_limit

from scripts.scan import check_targets, evaluate


class Quality(unittest.TestCase):
    def test_exact_counts(self):
        self.assertTrue(within_limit(1, 200))
        self.assertFalse(within_limit(1, 199))
        self.assertTrue(within_limit(1, 199 + 10000))
        row = {key: [1, 1] for key in METRICS}
        with self.assertRaises(ValueError):
            validate({"test": row}, {"test", "missing"})
        with self.assertRaises(ValueError):
            validate({"test": row | {"branches": [99999, 100000]}}, {"test"})

    def test_severity(self):
        for label in ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]:
            blocked = label in {"CRITICAL", "HIGH"}
            osv = {"results": [{"packages": [{"groups": [{"max_severity": label}]}]}]}
            trivy = {
                "SchemaVersion": 2,
                "ArtifactName": "demo",
                "Results": [
                    {"Type": "gobinary", "Vulnerabilities": [{"Severity": label}]}
                ],
            }
            self.assertEqual(evaluate("osv", 1, json.dumps(osv)), blocked)
            self.assertEqual(evaluate("trivy", 0, json.dumps(trivy)), blocked)
        for score in [0, 6.9, 7, 9.5]:
            raw = {
                "results": [{"packages": [{"groups": [{"max_severity": str(score)}]}]}]
            }
            self.assertEqual(evaluate("osv", 1, json.dumps(raw)), score >= 7)

    def test_go_symbol(self):
        for called in [False, True]:
            frame = {"module": "fixture"}
            if called:
                frame["function"] = "Example"
            messages = [
                {"config": {"scan_level": "symbol"}},
                {"SBOM": {"roots": ["fixture"]}},
                {"progress": {"message": "Checking the code"}},
                {"finding": {"trace": [frame], "severity": "LOW"}},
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
