"""Read-only admission checks for the two stages of development publication."""

import datetime as dt
import json
import re
from pathlib import Path

from scripts.registry import BRANCH, REPO, current, digest, request

OWNER = "MarcoCastano"
OWNER_ID = 20561555
REPOSITORY_ID = 1493759870
ENVIRONMENT = "ghcr-development"
REF = "refs/heads/" + BRANCH


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def owner(user):
    return user["login"] == OWNER and user["id"] == OWNER_ID


def number(value):
    require(re.fullmatch(r"[1-9][0-9]{0,14}", value), "invalid run or attempt")
    return int(value)


def trusted(env, event, sha):
    repo = event["repository"]
    return (
        env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
        and env["GITHUB_REPOSITORY"] == repo["full_name"] == REPO
        and repo["id"] == REPOSITORY_ID
        and repo["fork"] is False
        and env["GITHUB_REF"] == REF
        and env["GITHUB_ACTOR"] == env["GITHUB_TRIGGERING_ACTOR"] == OWNER
        and env["GITHUB_ACTOR_ID"] == str(OWNER_ID)
        and owner(event["sender"])
        and env["GITHUB_RUN_ATTEMPT"] == "1"
        and sha == event["inputs"]["sha"] == env["GITHUB_SHA"] == env["VERIFIED_SHA"]
        and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", sha) is not None
    )


def github(token, path):
    _, headers, data = request(
        "api.github.com", "Bearer " + token, "GET", f"/repos/{REPO}/{path}", [200]
    )
    require('rel="next"' not in headers.get("Link", ""), "incomplete GitHub response")
    return json.loads(data)


def protection(get, approval):
    for branch in ("main", BRANCH.replace("/", "%2F")):
        rules = get("rules/branches/" + branch)
        require(
            {"deletion", "non_fast_forward"} <= {r["type"] for r in rules},
            "branch safeguards missing",
        )

    path = "environments/" + ENVIRONMENT
    env = get(path)
    rules = [r for r in env["protection_rules"] if r["type"] == "required_reviewers"]
    require(
        len(rules) == 1 and len(rules[0]["reviewers"]) == 1, "review policy changed"
    )
    rule = rules[0]
    reviewer = rule["reviewers"][0]
    # The bypass switch is not always exposed. Independently demand a real review.
    require(
        env["name"] == ENVIRONMENT
        and env["id"] > 0
        and env.get("can_admins_bypass", False) is False
        and rule["prevent_self_review"] is False
        and reviewer["type"] == "User"
        and owner(reviewer["reviewer"])
        and env["deployment_branch_policy"]
        == {"protected_branches": False, "custom_branch_policies": True},
        "unsafe environment",
    )
    policies = get(path + "/deployment-branch-policies")
    (branch,) = policies["branch_policies"]
    require(
        policies["total_count"] == 1
        and branch["type"] == "branch"
        and branch["name"] == BRANCH,
        "unsafe deployment ref",
    )
    if approval:
        (review,) = get(f"actions/runs/{approval}/approvals")
        (target,) = review["environments"]
        require(
            review["state"] == "approved"
            and owner(review["user"])
            and target["id"] == env["id"]
            and target["name"] == ENVIRONMENT,
            "approval missing",
        )
    return {
        "environment": env["id"],
        "updated": env["updated_at"],
        "policy": branch["id"],
        "review": rule["id"],
    }


def jobs(get, path, sha, attempt, manual):
    result = get(f"{path}/attempts/{attempt}/jobs?per_page=100")
    jobs = {j["name"]: j for j in result["jobs"]}
    cold = jobs["cold-setup-amd64"]["conclusion"]
    require(
        cold == "success" or (cold == "skipped" and not manual), "invalid cold setup"
    )
    ready = "native-ready (" + ("true" if cold == "success" else "false") + ")"
    expected = {
        "verify (amd64)",
        "verify (arm64)",
        "select-cold",
        "cold-setup-amd64",
        ready,
    }
    require(
        result["total_count"] == len(result["jobs"]) == len(jobs)
        and jobs.keys() == expected,
        "incomplete native jobs",
    )
    for name, job in jobs.items():
        require(
            job["run_attempt"] == attempt
            and job["head_sha"] == sha
            and job["status"] == "completed"
            and job["conclusion"]
            == (cold if name == "cold-setup-amd64" else "success"),
            "unverified job",
        )
        if name.startswith("verify "):
            label = "ubuntu-24.04-arm" if name == "verify (arm64)" else "ubuntu-latest"
            steps = {s["name"] for s in job["steps"] if s["conclusion"] == "success"}
            require(
                job["labels"] == [label]
                and {
                    "Preflight including negative fixtures",
                    "Test development setup and local Git hooks",
                    "Save tested native images",
                }
                <= steps,
                "unverified native platform",
            )
    return cold


def quality(get, inputs, sha):
    run_id = number(inputs["quality_run"])
    attempt = number(inputs["quality_attempt"])
    path = f"actions/runs/{run_id}"
    run = get(path)
    require(
        run["id"] == run_id
        and run["run_attempt"] == attempt
        and run["path"] == ".github/workflows/quality.yml"
        and run["workflow_id"] == get("actions/workflows/quality.yml")["id"]
        and run["repository"]["id"] == run["head_repository"]["id"] == REPOSITORY_ID
        and run["head_sha"] == sha
        and run["head_branch"] == BRANCH
        and run["event"] in ("push", "workflow_dispatch")
        and run["status"] == "completed"
        and run["conclusion"] == "success"
        and owner(run["actor"])
        and owner(run["triggering_actor"]),
        "ineligible Quality run",
    )
    cold = jobs(get, path, sha, attempt, run["event"] == "workflow_dispatch")
    listing = get(path + "/artifacts?per_page=100")
    require(
        listing["total_count"] == len(listing["artifacts"]), "partial artifact list"
    )
    artifacts = {}
    for arch in ("amd64", "arm64"):
        name = f"native-{attempt}-{arch}"
        (artifact,) = [a for a in listing["artifacts"] if a["name"] == name]
        source = artifact["workflow_run"]
        require(
            source["id"] == run_id
            and source["head_sha"] == sha
            and source["head_branch"] == BRANCH
            and source["repository_id"] == source["head_repository_id"] == REPOSITORY_ID
            and artifact["expired"] is False
            and artifact["size_in_bytes"] > 0
            and dt.datetime.fromisoformat(artifact["expires_at"])
            > dt.datetime.now(dt.UTC)
            and re.fullmatch("sha256:[0-9a-f]{64}", artifact["digest"])
            and type(artifact["id"]) is int
            and artifact["id"] > 0,
            "invalid artifact",
        )
        artifacts[arch] = {
            k: artifact[k] for k in ("name", "id", "digest", "expires_at")
        }
    require(artifacts["amd64"]["id"] != artifacts["arm64"]["id"], "duplicate artifact")
    return {
        "sha": sha,
        "run": run_id,
        "attempt": attempt,
        "cold": cold,
        "artifacts": artifacts,
    }


def authorize(env, sha, *, approved):
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    require(trusted(env, event, sha), "unauthorized request")
    token = env["GITHUB_TOKEN"]
    request_id = number(env["GITHUB_RUN_ID"])

    def get(path):
        return github(token, path)

    current(token, sha)
    dispatch = get(f"actions/runs/{request_id}")
    require(
        dispatch["id"] == request_id
        and dispatch["event"] == "workflow_dispatch"
        and dispatch["path"] == ".github/workflows/publish.yml"
        and dispatch["head_sha"] == sha
        and dispatch["head_branch"] == BRANCH
        and dispatch["run_attempt"] == 1
        and dispatch["status"] == "in_progress"
        and dispatch["conclusion"] is None
        and owner(dispatch["actor"])
        and owner(dispatch["triggering_actor"]),
        "invalid dispatch",
    )
    rules = protection(get, request_id if approved else None)
    plan = quality(get, event["inputs"], sha)
    plan.update(request=request_id, rules=rules)
    fingerprint = digest(json.dumps(plan, sort_keys=True).encode())
    current(token, sha)
    if approved:
        require(env["REVIEW_PLAN"] == fingerprint, "reviewed evidence changed")
        return
    url = f"https://github.com/{REPO}/actions/runs/{plan['run']}/attempts/{plan['attempt']}"
    with (
        open(env["GITHUB_OUTPUT"], "a") as out,
        open(env["GITHUB_STEP_SUMMARY"], "a") as summary,
    ):
        print("plan=" + fingerprint, file=out)
        print(
            f"## Development candidate\n\nCommit {sha}\n\nQuality {url}\n", file=summary
        )
        print(
            f"Native preflights, setup and selector passed. Cold setup {plan['cold']}.\n",
            file=summary,
        )
        for arch, data in plan["artifacts"].items():
            print(f"{arch}={data['id']}", file=out)
            print(
                f"- Linux {arch} · {data['name']} · ID {data['id']} · {data['digest']} · expires {data['expires_at']}",
                file=summary,
            )
        print(f"\nReview plan {fingerprint}", file=summary)
