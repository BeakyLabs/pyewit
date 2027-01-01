import coverage from "istanbul-lib-coverage";
import reports from "istanbul-reports";
import libReport from "istanbul-lib-report";
import { globSync, readFileSync, mkdirSync, mkdtempSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { join, resolve } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { assertFull } from "./thresholds.mjs";
import { rmSync } from "node:fs";
const bin = (name) => resolve("node_modules/.bin", name);
const root = resolve(process.argv[3] ?? "../reports/web");
const load = (file) => JSON.parse(readFileSync(file, "utf8"));
function measure(temp) {
  const environment = { ...process.env, PYEWIT_COVERAGE: temp };
  const run = (name, args) =>
    execFileSync(bin(name), args, { stdio: "inherit", env: environment });
  for (const mode of ["lab", "production"])
    run("vite", ["build", "--mode", mode]);
  run("playwright", ["test"]);
  const map = coverage.createCoverageMap({});
  for (const file of globSync("*.json", { cwd: temp }))
    map.merge(load(join(temp, file)));
  const context = libReport.createContext({ dir: root, coverageMap: map });
  for (const report of ["json", "json-summary", "text-summary"])
    reports.create(report).execute(context);
}
function verify() {
  const expected = globSync(["app/**/*.vue", "app/**/*.ts", "shared/**/*.ts"]);
  const raw = load(join(root, "coverage-final.json"));
  const map = coverage.createCoverageMap(raw);
  const summary = load(join(root, "coverage-summary.json"));
  for (const file of [...expected, "total"]) {
    const actual =
      file === "total"
        ? map.getCoverageSummary()
        : map.fileCoverageFor(file).toSummary();
    assertFull(file, actual, summary[file]);
  }
  if (map.files().length !== expected.length)
    throw Error("Coverage source set mismatch");
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (!process.argv.includes("--verify")) {
    mkdirSync(root, { recursive: true });
    const temp = mkdtempSync(join(tmpdir(), "pyewit-web-"));
    try {
      measure(temp);
    } finally {
      rmSync(temp, { recursive: true, force: true });
    }
  }
  verify();
}
