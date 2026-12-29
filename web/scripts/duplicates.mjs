import { getJscpdReport } from "jscpd";
import { mkdirSync, writeFileSync } from "node:fs";
const report = getJscpdReport([
  "app",
  "shared",
  "tests",
  "scripts",
  "app.config.ts",
  "eslint.config.mjs",
  "stylelint.config.mjs",
  "vite.config.ts",
  "playwright.config.ts",
]);
const { lines, duplicatedLines, sources } = report.statistics.total;
mkdirSync("../reports", { recursive: true });
writeFileSync("../reports/web-duplication.json", JSON.stringify(report));
console.log("Web duplication", duplicatedLines, lines, sources);
if (
  !sources ||
  !lines ||
  !Number.isInteger(duplicatedLines) ||
  duplicatedLines * 200 > lines
)
  throw Error("Web duplication exceeds 0.5%");
