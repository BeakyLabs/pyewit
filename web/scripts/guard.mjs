import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import {
  designSystemIssues,
  inspectDesignSource,
} from "./check-design-system.mjs";
import { assertFull } from "./thresholds.mjs";
import {
  contrast,
  customThemeSchema,
  encodeTheme,
  decodeTheme,
  themePresets,
  themeVariables,
  defaultThemes,
} from "../shared/appearance/themes.ts";
import catalog from "../shared/en.json" with { type: "json" };
const read = (path) => readFileSync(path, "utf8");
const all = (patterns) => globSync(patterns).map(read).join("\n");
function tokens(css) {
  const aliases = new Map();
  for (const [, key, value] of css.matchAll(
    /(--(?:ds|pyewit)-[\w-]+):([^;]+);/g,
  )) {
    const refs = aliases.get(key) ?? new Set();
    for (const [, name] of value.matchAll(/var\((--(?:ds|pyewit)-[\w-]+)/g))
      refs.add(name);
    aliases.set(key, refs);
  }
  function resolve(key, stack) {
    assert(aliases.has(key), "Missing " + key);
    assert(!stack.has(key), "Cycle " + key);
    for (const name of aliases.get(key))
      resolve(name, new Set([...stack, key]));
  }
  for (const [, key] of css.matchAll(/var\((--(?:ds|pyewit)-[\w-]+)/g))
    resolve(key, new Set());
}
const placeholders = (value) =>
  [...value.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
function translations(source, dictionary) {
  for (const [, , key] of source.matchAll(/\btx\(\s*(["'])(.*?)\1/gs)) {
    assert(
      Object.hasOwn(dictionary, key) && dictionary[key].trim(),
      "Missing " + key,
    );
    assert.deepEqual(placeholders(key), placeholders(dictionary[key]), key);
  }
}
function checkTheme(colors) {
  assert.deepEqual(decodeTheme(encodeTheme(colors)).data, colors);
  const values = themeVariables(colors);
  const check = (fg, bg, min = 4.5) =>
    assert(contrast(values[fg], values[bg]) >= min, fg + " on " + bg);
  for (const role of ["bg", "panel", "raised", "input"]) {
    const bg = "--pyewit-" + role;
    for (const text of [
      "--pyewit-text",
      "--pyewit-muted",
      "--pyewit-link",
      "--ds-placeholder",
    ])
      check(text, bg);
    for (const border of ["--ds-focus", "--pyewit-border-strong"])
      check(border, bg, 3);
  }
  for (const role of ["info", "neutral", "success", "danger", "warning"]) {
    check("--ds-" + role + "-text", "--ds-" + role + "-bg");
    check("--ds-" + role + "-border", "--ds-" + role + "-bg", 3);
  }
  for (const role of ["primary", "primary-hover"])
    check("--pyewit-on-primary", "--pyewit-" + role);
  for (const role of ["--pyewit-sidebar", "--ds-nav-hover"])
    check("--pyewit-sidebar-text", role);
  check("--pyewit-selected-text", "--pyewit-selected");
  check("--ds-focus-selected", "--pyewit-selected", 3);
  check("--pyewit-selected", "--pyewit-sidebar", 3);
}
assert.deepEqual(await designSystemIssues(), []);
for (const text of [
  "<UInput/>",
  "<div style='color:red'/>",
  "<div class='p-4'/>",
  "<div class='ds-unknown'/>",
  "<USelectMenu/>",
  "<UModal/>",
  "<table/>",
]) {
  assert(
    inspectDesignSource(
      "app/Probe.vue",
      "<template>" + text + "</template>",
      new Set(["ds-control"]),
    ).length,
  );
}
const source = all(["app/**/*.vue", "app/**/*.ts", "tests/lab/**/*.vue"]);
translations(source, catalog);
for (const value of [{}, { "{n} elementi": "items" }])
  assert.throws(() => translations('tx("{n} elementi")', value));
tokens(
  all("app/assets/**/*.css") + "\n" + source + "\n" + read("app.config.ts"),
);
for (const css of [
  "color:var(--ds-gap);",
  "--ds-a:var(--ds-b);--ds-b:var(--ds-a);",
])
  assert.throws(() => tokens(css));
assert.equal(new Set(themePresets.map((item) => item.id)).size, 18);
for (const { colors } of themePresets) checkTheme(colors);
for (const colors of Object.values(defaultThemes)) checkTheme(colors);
checkTheme({
  sidebar: "#ffffff",
  selected: "#000000",
  accent: "#000000",
  background: "#ffffff",
});
for (let i = 0; i < 256; i++) {
  const color = "#" + i.toString(16).padStart(2, "0").repeat(3);
  checkTheme({
    accent: color,
    sidebar: color,
    background: color,
    selected: color,
  });
}
for (const value of ["", "red", "var(--color)", "#fff", "#zz8822", "#12345678"])
  assert(
    !customThemeSchema.safeParse({ ...defaultThemes.dark, accent: value })
      .success,
  );
for (const key of ["functions", "branches", "lines", "statements"]) {
  const metrics = Object.fromEntries(
    ["functions", "branches", "lines", "statements"].map((name) => [
      name,
      { total: 1, covered: 1 },
    ]),
  );
  metrics[key].covered = 0;
  assert.throws(() => assertFull("fixture", metrics, metrics));
}
console.log("Design system, localization and negative fixtures OK");
