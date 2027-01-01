import { type Page } from "@playwright/test";
import { writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { join } from "node:path";
export async function collect(page: Page) {
  const directory = process.env.PYEWIT_COVERAGE;
  if (!directory) return;
  const data = await page.evaluate(() => Reflect.get(window, "__coverage__"));
  if (!data) throw Error("Coverage missing");
  writeFileSync(join(directory, randomUUID() + ".json"), JSON.stringify(data));
}
