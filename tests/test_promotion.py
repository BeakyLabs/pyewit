"""Exercise the actual workflow files, admission checks and local OCI fixtures."""

import inspect
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from test_distribution import SHA, TAG, Memory, fixture

from scripts import distribution as dist
from scripts import promotion as policy

USER = {"login": "MarcoCastano", "id": 20561555}
REPO = {"full_name": "BeakyLabs/pyewit", "id": 1493759870, "fork": False}
BRANCH = "develop/0.3.0"
ENV = "environments/ghcr-development"
RUN = "actions/runs/50"
QUALITY = "actions/runs/40"
JOBS = QUALITY + "/attempts/2/jobs?per_page=100"
ARTIFACTS = QUALITY + "/artifacts?per_page=100"
APPROVALS = RUN + "/approvals"
POLICIES = ENV + "/deployment-branch-policies"


def responses():
    run = {
        "head_sha": SHA,
        "head_branch": BRANCH,
        "repository": REPO,
        "head_repository": REPO,
        "actor": USER,
        "triggering_actor": USER,
    }
    job = {
        "run_attempt": 2,
        "head_sha": SHA,
        "status": "completed",
        "conclusion": "success",
    }
    jobs = [
        job | {"name": name}
        for name in ("select-cold", "native-ready (false)", "cold-setup-amd64")
    ]
    jobs[2]["conclusion"] = "skipped"
    files = []
    for i, arch in enumerate(("amd64", "arm64"), 1):
        steps = [
            {"name": name, "conclusion": "success"}
            for name in (
                "Preflight including negative fixtures",
                "Test development setup and local Git hooks",
                "Save tested native images",
            )
        ]
        jobs.append(
            job
            | {
                "name": f"verify ({arch})",
                "steps": steps,
                "labels": ["ubuntu-latest" if i == 1 else "ubuntu-24.04-arm"],
            }
        )
        files.append(
            {
                "name": f"native-2-{arch}",
                "id": 100 + i,
                "expired": False,
                "size_in_bytes": 4000,
                "expires_at": "2099-12-01T00:00:00Z",
                "digest": "sha256:" + str(i) * 64,
                "workflow_run": {
                    "id": 40,
                    "head_sha": SHA,
                    "head_branch": BRANCH,
                    "repository_id": 1493759870,
                    "head_repository_id": 1493759870,
                },
            }
        )
    rules = [{"type": "deletion"}, {"type": "non_fast_forward"}]
    return {
        "actions/workflows/quality.yml": {"id": 5},
        "rules/branches/main": rules,
        "rules/branches/develop%2F0.3.0": rules,
        RUN: run
        | {
            "id": 50,
            "path": ".github/workflows/publish.yml",
            "event": "workflow_dispatch",
            "run_attempt": 1,
            "status": "in_progress",
            "conclusion": None,
        },
        QUALITY: run
        | job
        | {
            "id": 40,
            "workflow_id": 5,
            "path": ".github/workflows/quality.yml",
            "event": "push",
        },
        JOBS: {"total_count": 5, "jobs": jobs},
        ARTIFACTS: {"total_count": 2, "artifacts": files},
        ENV: {
            "id": 9,
            "name": "ghcr-development",
            "updated_at": "2027-01-01T00:00:00Z",
            "protection_rules": [
                {
                    "id": 7,
                    "type": "required_reviewers",
                    "prevent_self_review": False,
                    "reviewers": [{"type": "User", "reviewer": USER}],
                }
            ],
            "deployment_branch_policy": {
                "protected_branches": False,
                "custom_branch_policies": True,
            },
        },
        POLICIES: {
            "total_count": 1,
            "branch_policies": [{"id": 12, "name": BRANCH, "type": "branch"}],
        },
        APPROVALS: [
            {
                "user": USER,
                "state": "approved",
                "environments": [{"id": 9, "name": "ghcr-development"}],
            }
        ],
    }


class Promotion(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = {
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REPOSITORY": "BeakyLabs/pyewit",
            "GITHUB_REF": "refs/heads/" + BRANCH,
            "GITHUB_ACTOR": "MarcoCastano",
            "GITHUB_TRIGGERING_ACTOR": "MarcoCastano",
            "GITHUB_ACTOR_ID": "20561555",
            "GITHUB_RUN_ID": "50",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_SHA": SHA,
            "VERIFIED_SHA": SHA,
            "GITHUB_TOKEN": "fixture",
            "GITHUB_EVENT_PATH": str(self.root / "event"),
            "GITHUB_OUTPUT": str(self.root / "outputs"),
            "GITHUB_STEP_SUMMARY": str(self.root / "summary"),
        }
        self.event = {
            "repository": REPO,
            "sender": USER,
            "inputs": {"sha": SHA, "quality_run": "40", "quality_attempt": "2"},
        }
        (self.root / "event").write_text(json.dumps(self.event))
        self.api = responses()
        self.head = SHA
        self.enterContext(
            patch.object(policy, "github", side_effect=lambda _, path: self.api[path])
        )
        self.enterContext(patch.object(policy, "current", side_effect=self.current))

    def current(self, token, sha):
        if sha != self.head:
            raise RuntimeError("superseded")

    def inspect(self):
        policy.authorize(self.env, SHA, approved=False)
        outputs = dict(
            row.split("=", 1)
            for row in (self.root / "outputs").read_text().splitlines()
        )
        self.env["REVIEW_PLAN"] = outputs["plan"]
        self.assertEqual((outputs["amd64"], outputs["arm64"]), ("101", "102"))
        for expected in [
            SHA,
            "runs/40/attempts/2",
            "native-2-amd64",
            "native-2-arm64",
            "sha256:" + "2" * 64,
        ]:
            self.assertIn(expected, (self.root / "summary").read_text())

    def approve(self):
        policy.authorize(self.env, SHA, approved=True)

    def test_request(self):
        self.assertTrue(policy.trusted(self.env, self.event, SHA))
        for key, value in (
            ("GITHUB_EVENT_NAME", "push"),
            ("GITHUB_EVENT_NAME", "schedule"),
            ("GITHUB_EVENT_NAME", "pull_request"),
            ("GITHUB_EVENT_NAME", "pull_request_target"),
            ("GITHUB_REF", "refs/tags/" + BRANCH),
            ("GITHUB_REPOSITORY", "other/pyewit"),
            ("GITHUB_SHA", "2" * 64),
            ("VERIFIED_SHA", ""),
            ("VERIFIED_SHA", SHA[:12]),
            ("GITHUB_ACTOR", "other"),
            ("GITHUB_ACTOR_ID", "2"),
            ("GITHUB_TRIGGERING_ACTOR", "other"),
            ("GITHUB_RUN_ATTEMPT", "2"),
        ):
            with self.subTest(key=key):
                self.assertFalse(
                    policy.trusted(self.env | {key: value}, self.event, SHA)
                )
        for change in ({"fork": True}, {"full_name": "other/pyewit"}, {"id": 3}):
            self.assertFalse(
                policy.trusted(
                    self.env, self.event | {"repository": REPO | change}, SHA
                )
            )
        self.assertFalse(
            policy.trusted(self.env, self.event | {"sender": USER | {"id": 1}}, SHA)
        )
        self.assertFalse(
            policy.trusted(self.env, self.event | {"inputs": {"sha": SHA[:12]}}, SHA)
        )

    def test_environment(self):
        self.inspect()
        self.approve()
        rule = self.api[ENV]["protection_rules"][0]
        decision = self.api[APPROVALS][0]
        for target, change in (
            (self.api[ENV], {"can_admins_bypass": True}),
            (self.api[ENV], {"protection_rules": []}),
            (self.api[ENV], {"id": 10}),
            (self.api[ENV], {"deployment_branch_policy": None}),
            (rule, {"prevent_self_review": True}),
            (rule, {"reviewers": rule["reviewers"] * 2}),
            (rule["reviewers"][0], {"type": "Team"}),
            (self.api[POLICIES]["branch_policies"][0], {"type": "tag"}),
            (self.api[POLICIES]["branch_policies"][0], {"name": "*"}),
            (decision, {"state": "rejected"}),
            (decision, {"user": USER | {"id": 3}}),
            (self.api[RUN], {"status": "completed", "conclusion": "cancelled"}),
            (self.api[RUN], {"triggering_actor": USER | {"id": 3}}),
            (self.api, {"rules/branches/main": []}),
            (self.api, {"rules/branches/develop%2F0.3.0": []}),
        ):
            with (
                self.subTest(change=change),
                patch.dict(target, change),
                self.assertRaises(RuntimeError),
            ):
                self.approve()
        for key in (ENV, APPROVALS, ARTIFACTS):
            with patch.dict(self.api), self.assertRaises(KeyError):
                del self.api[key]
                self.approve()
        with patch.dict(self.api, {APPROVALS: []}), self.assertRaises(ValueError):
            self.approve()

    def test_quality(self):
        self.inspect()
        for change in (
            {"event": "pull_request"},
            {"path": "another.yml"},
            {"head_sha": SHA[:12]},
            {"head_branch": "main"},
            {"workflow_id": 6},
            {"head_repository": {"id": 10}},
            {"conclusion": "failure"},
            {"status": "queued"},
            {"run_attempt": 3},
            {"actor": USER | {"id": 3}},
            {"triggering_actor": USER | {"id": 4}},
        ):
            with (
                self.subTest(change=change),
                patch.dict(self.api[QUALITY], change),
                self.assertRaises(RuntimeError),
            ):
                self.approve()
        jobs = self.api[JOBS]["jobs"]
        for job, change in (
            (jobs[0], {"conclusion": "failure"}),
            (jobs[2], {"conclusion": "failure"}),
            (jobs[3], {"conclusion": "skipped"}),
            (jobs[4], {"steps": []}),
            (jobs[4], {"labels": ["ubuntu-latest"]}),
            (jobs[3], {"run_attempt": 1}),
        ):
            with patch.dict(job, change), self.assertRaises(RuntimeError):
                self.approve()
        with (
            patch.dict(self.api[JOBS], {"jobs": jobs[:-1]}),
            self.assertRaises(RuntimeError),
        ):
            self.approve()
        self.api[QUALITY]["event"] = "workflow_dispatch"
        with self.assertRaises(RuntimeError):
            self.approve()
        jobs[1]["name"] = "native-ready (true)"
        jobs[2]["conclusion"] = "success"
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.approve()
        self.inspect()
        self.approve()

    def test_artifacts(self):
        self.inspect()
        listing = self.api[ARTIFACTS]
        first, second = listing["artifacts"]
        for change in (
            {"digest": "sha256:" + "3" * 64},
            {"id": 444},
            {"expired": True},
            {"expires_at": "2000-01-01T00:00:00Z"},
            {"size_in_bytes": 0},
            {"digest": ""},
            {"id": first["id"]},
        ):
            with patch.dict(second, change), self.assertRaises(RuntimeError):
                self.approve()
        for change in ({"id": 10}, {"head_sha": "2" * 64}, {"head_repository_id": 3}):
            with (
                patch.dict(first["workflow_run"], change),
                self.assertRaises(RuntimeError),
            ):
                self.approve()
        for items in ([first], [first, first, second]):
            with (
                patch.dict(listing, {"artifacts": items, "total_count": len(items)}),
                self.assertRaises(ValueError),
            ):
                self.approve()
        self.head = "2" * 64
        with self.assertRaisesRegex(RuntimeError, "superseded"):
            self.approve()

    def test_sequence(self):
        images = self.root / "verified"
        images.mkdir()
        peers = {name: Memory() for name in dist.IMAGES}
        for name in peers:
            for arch in dist.ARCHES:
                fixture(images / arch, arch, name)
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(dist.subprocess, "check_output", return_value=SHA + "\n"),
            patch.object(
                dist, "Registry", side_effect=lambda name, *_: peers[name]
            ) as registry,
            patch.object(sys, "argv", ["distribution", "publish", str(images)]),
        ):
            for tip in ("2" * 64, "3" * 64, SHA):
                self.head = tip
                os.environ.update(GITHUB_EVENT_NAME="push", GITHUB_SHA=tip)
                with self.assertRaisesRegex(RuntimeError, "unauthorized"):
                    dist.main()
            registry.assert_not_called()
            self.inspect()
            os.environ.update(self.env)
            saved = deepcopy(self.api)
            self.api[APPROVALS][0]["state"] = "rejected"
            with self.assertRaises(RuntimeError):
                dist.main()
            registry.assert_not_called()
            self.api = saved
            bundle = dist.bundle
            with patch.object(dist, "bundle") as read:

                def supersede(*args):
                    self.head = "3" * 64
                    return bundle(*args)

                read.side_effect = supersede
                with self.assertRaisesRegex(RuntimeError, "superseded"):
                    dist.main()
            registry.assert_not_called()
            self.head = SHA
            with patch("builtins.print"):
                dist.main()
            for peer in peers.values():
                self.assertEqual(peer.writes[2:], [TAG, "develop"])


class Mutations(unittest.TestCase):
    def test_denials(self):
        # Compile one local function at a time. Bind it to the same mocked module
        # as the original. Only a failed assertion in the target case counts.
        for function, before, after, case in (
            (
                policy.trusted,
                'env["GITHUB_ACTOR_ID"] == str(OWNER_ID)',
                "True",
                "request",
            ),
            (policy.trusted, ' == env["VERIFIED_SHA"]', "", "request"),
            (policy.protection, 'review["state"] == "approved"', "True", "environment"),
            (policy.quality, 'source["head_sha"] == sha', "True", "artifacts"),
            (
                policy.authorize,
                'env["REVIEW_PLAN"] == fingerprint',
                "True",
                "artifacts",
            ),
            (dist.main, "    revalidate()\n    clients", "    clients", "sequence"),
        ):
            with self.subTest(removal=before):
                source = inspect.getsource(function)
                self.assertEqual(source.count(before), 1)
                code = compile(source.replace(before, after), "<mutation>", "exec")
                (body,) = [
                    item for item in code.co_consts if isinstance(item, types.CodeType)
                ]
                module = sys.modules[function.__module__]
                mutant = types.FunctionType(body, vars(module))
                result = unittest.TestResult()
                with patch.object(module, function.__name__, mutant):
                    Promotion("test_" + case).run(result)
                self.assertEqual(result.errors + result.skipped, [])
                self.assertTrue(result.failures)


class Routing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Parse the tracked workflows with the YAML library in the locked web tree.
        cls.flows = json.loads(
            subprocess.check_output(
                [
                    "node",
                    "-e",
                    (
                        "const fs=require('node:fs'),yaml=require('./web/node_modules/yaml');"
                        "console.log(JSON.stringify(['quality','publish'].map(f=>yaml.parse("
                        "fs.readFileSync('.github/workflows/'+f+'.yml','utf8')))))"
                    ),
                ]
            )
        )

    def check_flows(self, quality, manual):
        self.assertEqual(
            set(quality["on"]),
            {"push", "pull_request", "workflow_dispatch", "schedule"},
        )
        self.assertIsNone(quality["on"]["push"])
        self.assertEqual(quality["permissions"], {"contents": "read"})
        self.assertEqual(
            set(quality["jobs"]),
            {"verify", "select-cold", "cold-setup-amd64", "native-ready"},
        )
        for job in quality["jobs"].values():
            self.assertNotIn("permissions", job)
            self.assertNotIn("environment", job)
        self.assertNotIn("publish", json.dumps(quality))
        verify = quality["jobs"]["verify"]
        selector = verify["strategy"]["matrix"]["arch"]
        self.assertIn('["amd64","arm64"]', selector)
        self.assertIn("ubuntu-24.04-arm", verify["runs-on"])
        upload = next(
            s for s in verify["steps"] if s.get("name") == "Save tested native images"
        )
        self.assertEqual(
            upload["with"]["name"],
            "native-${{ github.run_attempt }}-${{ matrix.arch }}",
        )
        self.assertEqual(upload["with"]["retention-days"], 1)
        eligible = upload["if"]
        self.assertEqual(
            eligible,
            "github.repository == 'BeakyLabs/pyewit' && github.ref == 'refs/heads/develop/0.3.0' && "
            "github.event.repository.fork == false && ((github.event_name == 'push' && github.event.deleted == false) || "
            "(github.event_name == 'workflow_dispatch' && inputs.cold_amd64 == true))",
        )
        self.assertIn(eligible, selector)
        ready = quality["jobs"]["native-ready"]
        self.assertEqual(
            set(ready["needs"]), {"verify", "select-cold", "cold-setup-amd64"}
        )
        self.assertEqual(
            " ".join(ready["if"].split()),
            f"!cancelled() && {eligible} && "
            "needs.verify.result == 'success' && needs.select-cold.result == 'success' && "
            "((needs.select-cold.outputs.run == 'true' && needs.cold-setup-amd64.result == 'success') || "
            "(needs.select-cold.outputs.run == 'false' && needs.cold-setup-amd64.result == 'skipped'))",
        )
        self.assertEqual(set(manual["on"]), {"workflow_dispatch"})
        self.assertEqual(
            manual["concurrency"],
            {"group": "pyewit-ghcr-development", "cancel-in-progress": False},
        )
        self.assertEqual(manual["permissions"], {"contents": "read", "actions": "read"})
        self.assertEqual(set(manual["jobs"]), {"inspect", "publish-development"})
        inspect = manual["jobs"]["inspect"]
        writer = manual["jobs"]["publish-development"]
        self.assertEqual(writer["needs"], "inspect")
        self.assertEqual(writer["environment"], "ghcr-development")
        self.assertNotIn("environment", inspect)
        self.assertNotIn("permissions", inspect)
        self.assertEqual(
            writer["permissions"], manual["permissions"] | {"packages": "write"}
        )
        self.assertEqual(
            writer["env"]["REVIEW_PLAN"], "${{ needs.inspect.outputs.plan }}"
        )
        self.assertEqual(
            manual["env"]["VERIFIED_SHA"], "${{ vars.PYEWIT_VERIFIED_SHA }}"
        )
        guard = inspect["if"].strip()
        self.assertEqual(
            guard,
            "github.event_name == 'workflow_dispatch' && github.repository == 'BeakyLabs/pyewit' && "
            "github.ref == 'refs/heads/develop/0.3.0' && github.event.repository.fork == false && "
            "github.actor == 'MarcoCastano' && github.triggering_actor == 'MarcoCastano' && "
            "github.actor_id == '20561555' && github.run_attempt == '1' && "
            "github.sha == inputs.sha && github.sha == vars.PYEWIT_VERIFIED_SHA",
        )
        self.assertEqual(
            writer["if"].strip(), "needs.inspect.result == 'success' && " + guard
        )
        self.assertEqual(
            inspect["steps"][-1]["run"], "python3 -B -m scripts.distribution inspect"
        )
        checkout, authorization, amd, arm, promote = writer["steps"]
        self.assertEqual(checkout, inspect["steps"][0])
        for step in writer["steps"] + inspect["steps"]:
            self.assertNotIn("if", step)
        self.assertEqual(
            inspect["outputs"],
            {
                k: "${{ steps.review.outputs." + k + " }}"
                for k in ("plan", "amd64", "arm64")
            },
        )
        self.assertEqual(inspect["steps"][-1]["id"], "review")
        self.assertEqual(promote["shell"], "bash")
        self.assertEqual(
            authorization["run"], "python3 -B -m scripts.distribution authorize"
        )
        self.assertIn(
            'scripts.distribution publish "$RUNNER_TEMP/verified"', promote["run"]
        )
        for step, arch in ((amd, "amd64"), (arm, "arm64")):
            self.assertEqual(
                step["with"],
                {
                    "github-token": "${{ github.token }}",
                    "run-id": "${{ inputs.quality_run }}",
                    "artifact-ids": "${{ needs.inspect.outputs." + arch + " }}",
                    "digest-mismatch": "error",
                    "path": "${{ runner.temp }}/verified/" + arch,
                },
            )
        for flow in (quality, manual):
            self.assertNotRegex(json.dumps(flow), r"(?i)\$\{\{[^}]*\bsecrets\s*[.\[]")
            for job in flow["jobs"].values():
                for step in job["steps"]:
                    self.assertNotIn("continue-on-error", step)
                    if "uses" in step:
                        self.assertRegex(
                            step["uses"],
                            r"^actions/(checkout|download-artifact|upload-artifact)@[a-f0-9]{40}$",
                        )
                        if step["uses"].startswith("actions/checkout@"):
                            self.assertIs(step["with"]["persist-credentials"], False)

    def test_workflows(self):
        self.check_flows(*self.flows)
        for path, value in (
            ((0, "permissions", "packages"), "write"),
            ((0, "env"), {"LEAK": "${{ secrets.TEST }}"}),
            ((1, "jobs", "publish-development", "steps", 1, "if"), "false"),
            ((1, "on", "push"), None),
            ((1, "concurrency", "cancel-in-progress"), True),
            ((1, "jobs", "inspect", "if"), "always()"),
            ((1, "jobs", "publish-development", "environment"), "other"),
            (
                (
                    1,
                    "jobs",
                    "publish-development",
                    "steps",
                    2,
                    "with",
                    "digest-mismatch",
                ),
                "warn",
            ),
        ):
            mutated = deepcopy(self.flows)
            node = mutated
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.check_flows(*mutated)
