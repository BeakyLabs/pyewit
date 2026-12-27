"""Exact integer gates over application code; Go tests also count for duplication."""

import collections
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from process import exercise

REPORTS = Path("reports")
METRICS = ("lines", "functions", "branches", "statements")


def run(*args, **opts):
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
    return total > 0 and copies * 200 <= total


def duplicates(items):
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
    result = {k: [len(matches[k]), len(v)] for k, v in counts.items()}
    save("duplication", result)
    if not all(within_limit(*row) for row in result.values()):
        raise RuntimeError("duplication exceeds 0.5%")


def save(name, table):
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / (name + ".json")).write_text(json.dumps(table, indent=2) + "\n")
    for component, row in table.items():
        print(name, component, row)


def instrument(work, items):
    """Wrap each Boolean expression on an isolated copy without changing short circuiting."""
    observed = work / "observed"
    observed.mkdir()
    for name in ("cmd", "internal"):
        shutil.copytree(name, work / name)
    for name in ("go.mod", "go.sum"):
        shutil.copy(name, work)
    probes = collections.defaultdict(list)
    for component, item in items:
        path = work / item["File"]
        data = path.read_bytes()
        edits = collections.defaultdict(list)
        for index, cond in enumerate(item["Conditions"] or []):
            key = item["File"].replace("/", "_") + str(index)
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
    exercise(binaries, {"OBSERVED": str(observed)})
    return {
        k: [sum((observed / key).exists() for key in v), len(v)]
        for k, v in probes.items()
    }


def validate(result, names):
    if set(result) != names or not result:
        raise ValueError("missing component report")
    for component, metrics in result.items():
        if set(metrics) != set(METRICS):
            raise ValueError("missing metric")
        for key, (hits, total) in metrics.items():
            if hits != total or (not total and key != "branches"):
                raise ValueError(f"{component}: incomplete {key}")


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
    exercise(binary, {"GOCOVERDIR": str(counters)})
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
    validate(
        result, {"platform", "runner", "gateway", "sandboxmanager", "shared", "total"}
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        rows = list(sources(folder))
        duplicates(rows)
        if "--quick" not in sys.argv:
            coverage(folder, rows)
