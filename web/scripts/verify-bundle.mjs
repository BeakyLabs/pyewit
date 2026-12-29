import { globSync, readFileSync } from "node:fs";
import assert from "node:assert/strict";
const sources = globSync("dist/assets/*.js");
assert(sources.length > 0, "Empty UI bundle");
for (const file of sources) {
  const source = readFileSync(file, "utf8");
  for (const marker of [
    "Ada Rossi",
    "Luca Verdi",
    "Studio Alfa",
    "AppSamples",
    "AppInventory",
    "__coverage__",
    "forgia-lab-",
  ])
    assert(!source.includes(marker), "Test content in product bundle");
}
for (const file of [
  "Inter-LICENSE.txt",
  "Lucide-LICENSE.txt",
  "brand/mark.svg",
  "brand/auth-background.jpg",
  "favicon.svg",
])
  assert.deepEqual(
    readFileSync("dist/" + file),
    readFileSync("public/" + file),
  );
