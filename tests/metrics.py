"""Exact integer gates over application code; Go tests also count for duplication."""

import collections
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from git_lab import isolated
from postgres import IMAGE, integration_suite
from process import exercise

REPORTS = Path("reports")
METRICS = ("lines", "functions", "branches", "statements")


def run(*args, **opts):
    # Direct report inspection can start outside the environment of quality.sh.
    # Load the same offline tools before entering an instrumented source copy.
    if "cwd" in opts and Path(opts["cwd"]).resolve() != Path.cwd():
        opts["env"] = isolated(opts.get("env"))
    if args[0] == "go" and not shutil.which("go"):
        args = (
            "/bin/sh",
            "-ec",
            '. ./scripts/env.sh; pyewit_env quick; cd "$1"; shift; exec "$@"',
            "metrics",
            opts.pop("cwd", "."),
            *args,
        )
    return subprocess.check_output(args, text=True, **opts)


def sources(work):
    files = sorted(
        str(f) for tree in ("cmd", "internal") for f in Path(tree).rglob("*.go")
    )
    tool = work / "metadata"
    run("go", "build", "-o", tool, "./scripts/metadata.go")
    for line in run(tool, *files).splitlines():
        item = json.loads(line)
        yield item["File"].split("/")[1], item


def within_limit(copies, total):
    return (
        type(copies) is int
        and type(total) is int
        and total > 0
        and 0 <= copies * 200 <= total
    )


def duplication_counts(items):
    counts = collections.defaultdict(set)
    matches = collections.defaultdict(set)
    windows = {}
    for component, item in items:
        tokens = item["Tokens"]
        lines = [(item["File"], t["Line"]) for t in tokens]
        counts[component].update(lines)
        for start in range(len(tokens) - 99):
            key = tuple(t["Text"] for t in tokens[start : start + 100])
            extent = lines[start : start + 100]
            if key in windows:
                other, original = windows[key]
                matches[other].update(original)
                matches[component].update(extent)
            else:
                windows[key] = component, extent
    return {k: [len(matches[k]), len(v)] for k, v in counts.items()}


def duplicates(items):
    result = duplication_counts(items)
    save("duplication", result)
    if not all(within_limit(*row) for row in result.values()):
        raise RuntimeError("duplication exceeds 0.5%")


def save(name, table):
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / (name + ".json")).write_text(json.dumps(table, indent=2) + "\n")
    for component, row in table.items():
        print(name, component, row)


def storage_contract(work, directory, output, instrumented):
    test = work / "storage-test"
    options = [] if instrumented else ["-cover", "-covermode=set"]
    run(
        "go",
        "test",
        "-buildvcs=false",
        "-c",
        "-o",
        test,
        *options,
        "./internal/shared",
        cwd=work if instrumented else Path.cwd(),
    )

    def execute(binary, *args):
        invocation = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--cap-add",
            "CHOWN",
            "--cap-add",
            "DAC_OVERRIDE",
            "--cap-add",
            "FOWNER",
            "--security-opt",
            "no-new-privileges",
            "--tmpfs",
            "/tmp:rw,noexec",
            "--tmpfs",
            "/storage:rw,noexec",
            "--tmpfs",
            "/failure:rw,size=4096",
            "--tmpfs",
            "/check/runnerdata:rw,mode=0755",
            "--tmpfs",
            "/check/membership:rw,mode=0755",
            "--mount",
            f"type=bind,src={binary.resolve()},dst=/probe,readonly",
            "--mount",
            f"type=bind,src={output.resolve()},dst=/output",
            "-e",
            "OBSERVED=/output",
            "-e",
            "GOCOVERDIR=/output",
            "-e",
            "PYEWIT_PROJECT=probe",
            "-e",
            "PYEWIT_RUNNER_UID=10003",
            "-e",
            "PYEWIT_RUNNER_GID=10003",
            "--entrypoint",
            "/probe",
            IMAGE,
            *args,
        ]
        subprocess.run(invocation, check=True, timeout=60)

    execute(
        test,
        "-volumes",
        "-test.v",
        *([] if instrumented else ["-test.gocoverdir=/output"]),
    )
    for role in ("platform", "runner"):
        execute(directory / role, "check", "runner")


def instrument(work, items):
    """Wrap each Boolean expression on an isolated copy without changing short circuiting."""
    observed = work / "observed"
    observed.mkdir()
    for name in ("cmd", "internal"):
        shutil.copytree(name, work / name)
    for name in ("go.mod", "go.sum"):
        shutil.copy(name, work)
    locations = {}
    probes = collections.defaultdict(list)
    for component, item in items:
        path = work / item["File"]
        data = path.read_bytes()
        edits = collections.defaultdict(list)
        for index, cond in enumerate(item["Conditions"] or []):
            key = item["File"].replace("/", "_") + str(index)
            locations[key] = (item["File"], data.count(b"\n", 0, cond["Start"]) + 1)
            probes[component].extend([key + "true", key + "false"])
            edits[cond["Start"]].append(f'phaseProbe("{key}", '.encode())
            edits[cond["End"]].append(b")")
        if not edits:
            continue
        for offset in sorted(edits, reverse=True):
            data = data[:offset] + b"".join(edits[offset]) + data[offset:]
        path.write_bytes(data)
        pkg = re.search(rb"(?m)^package (\w+)", data)[1].decode()
        (path.parent / "phase_probe.go").write_text(
            f"package {pkg}\n"
            + """
import ("os"; "strconv")
func phaseProbe(id string, result bool) bool {
    if err := os.WriteFile(os.Getenv("OBSERVED")+"/"+id+strconv.FormatBool(result),nil,0600); err != nil { panic(err) }
    return result
}
"""
        )
    binaries = work / "instrumented"
    binaries.mkdir()
    run("go", "build", "-buildvcs=false", "-o", binaries, "./cmd/...", cwd=work)
    storage_contract(work, binaries, observed, True)
    exercise(binaries, {"OBSERVED": str(observed)})
    integration_suite(binaries / "platform", {"OBSERVED": str(observed)}, work, run)
    for key, loc in locations.items():
        for result in ("true", "false"):
            if not (observed / (key + result)).exists():
                print("missing probe", *loc, result, key)
    return {
        k: [sum((observed / key).exists() for key in v), len(v)]
        for k, v in probes.items()
    }


COMPONENTS = {"platform", "runner", "gateway", "sandboxmanager", "shared"}


def expected_counts(items):
    counts = {}
    for component, item in items:
        if item["File"].endswith("_test.go"):
            continue
        row = counts.setdefault(component, dict.fromkeys(METRICS, 0))
        row["lines"] += len(set(item["Lines"] or []))
        row["functions"] += len(item["Funcs"] or [])
        row["branches"] += 2 * len(item["Conditions"] or [])
        row["statements"] += item["Statements"]
    if set(counts) != COMPONENTS:
        raise ValueError("unexpected source components")
    return counts


def validate(result, expected):
    if (
        not isinstance(result, dict)
        or set(result) != set(expected) | {"total"}
        or not expected
    ):
        raise ValueError("missing component report")
    for component, metrics in result.items():
        if not isinstance(metrics, dict) or set(metrics) != set(METRICS):
            raise ValueError("missing metric")
        for key, pair in metrics.items():
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or any(type(n) is not int or n < 0 for n in pair)
            ):
                raise ValueError(f"{component}: invalid {key} count")
            hits, total = pair
            if hits != total or (not total and key != "branches"):
                raise ValueError(f"{component}: incomplete {key}")
            if component != "total" and total != expected[component][key]:
                raise ValueError(f"{component}: source mismatch for {key}")
    for key in METRICS:
        totals = [sum(result[c][key][index] for c in expected) for index in (0, 1)]
        if totals != result["total"][key]:
            raise ValueError(f"incorrect total for {key}")


def verify_profile(directory, items):
    """Check that the Go profile independently accounts for the application files."""
    profile = directory / "coverage.out"
    lines = profile.read_text().splitlines()
    if not lines or lines[0] != "mode: set":
        raise ValueError("unexpected profile mode")
    statements = collections.Counter()
    for block in lines[1:]:
        filename, raw = block.split(":", 1)
        first, start, last, end, count, hits = map(int, re.split("[., ]", raw))
        if (
            min(first, start, last, end) < 1
            or count < 0
            or hits not in (0, 1)
            or (count and not hits)
        ):
            raise ValueError("invalid or uncovered profile block")
        statements[filename.split("/", 3)[-1]] += count
    files = {
        i["File"]: i["Statements"]
        for _, i in items
        if not i["File"].endswith("_test.go")
    }
    if dict(statements) != files:
        raise ValueError("profile counts differ from source")
    functions = run("go", "tool", "cover", f"-func={profile}")
    if functions != (directory / "functions.txt").read_text():
        raise ValueError("inconsistent function report")


def coverage(work, items):
    items = [(c, i) for c, i in items if not i["File"].endswith("_test.go")]
    binary, counters = work / "bin", work / "counters"
    counters.mkdir()
    binary.mkdir()
    run(
        "go",
        "build",
        "-buildvcs=false",
        "-cover",
        "-coverpkg=./...",
        "-o",
        binary,
        "./cmd/...",
    )
    storage_contract(work, binary, counters, False)
    exercise(binary, {"GOCOVERDIR": str(counters)})
    integration_suite(binary / "platform", {"GOCOVERDIR": str(counters)}, work, run)
    profile = REPORTS / "coverage.out"
    run("go", "tool", "covdata", "textfmt", f"-i={counters}", "-o", profile)
    functions = run("go", "tool", "cover", f"-func={profile}")
    (REPORTS / "functions.txt").write_text(functions)
    blocks = collections.defaultdict(list)
    for line in profile.read_text().splitlines()[1:]:
        filename, raw = line.split(":", 1)
        first, _, last, col, count, hits = map(int, re.split("[., ]", raw))
        blocks[filename.split("/", 3)[-1]].append(
            (first, last - (col == 1), count, hits)
        )
    branches = instrument(work, items)
    result = {}
    for component, item in items:
        name = item["File"]
        table = result.setdefault(component, {key: [0, 0] for key in METRICS})
        if not blocks[name]:
            raise RuntimeError("missing file " + name)
        for first, last, count, hits in blocks[name]:
            if count and not hits:
                print("missed", name, first, last)
            table["statements"][0] += count if hits else 0
            table["statements"][1] += count
        for line in set(item["Lines"] or []):
            table["lines"][1] += 1
            table["lines"][0] += any(
                a <= line <= b and h for a, b, _, h in blocks[name]
            )
        for line in item["Funcs"] or []:
            table["functions"][1] += 1
            table["functions"][0] += any(
                f"/{name}:{line}:" in x and not x.endswith("\t0.0%")
                for x in functions.splitlines()
            )
        table["branches"] = branches.get(component, [0, 0])
    result["total"] = {
        key: [sum(t[key][i] for t in result.values()) for i in (0, 1)]
        for key in METRICS
    }
    save("coverage", result)
    validate(result, expected_counts(items))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        rows = list(sources(folder))
        duplicates(rows)
        if "--quick" not in sys.argv:
            coverage(folder, rows)
