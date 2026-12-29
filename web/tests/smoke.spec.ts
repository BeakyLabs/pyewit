import { collect } from "./measure";
import { test, expect, type Page, type Locator } from "@playwright/test";
import {
  themePresets,
  encodeTheme,
  defaultThemes,
  contrast,
} from "../shared/appearance/themes";
import { join } from "node:path";
const errors: string[] = [];
const product = "http://127.0.0.1:39187/";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const dialog = (page: Page) => page.getByRole("dialog");
const field = (page: Page, name: string) =>
  page.getByRole("textbox", { name, exact: true });
const open = async (page: Page) => {
  await button(page, "Aspetto").click();
  await expect(button(page, "Grafite")).toBeVisible();
};
const save = async (page: Page) => {
  await button(page, "Salva tema").click();
  await expect(dialog(page)).toBeHidden();
};
async function shot(page: Page, name: string) {
  if (process.env.FORGIA_COVERAGE) return;
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: join("../reports/screens", name + ".png"),
    animations: "disabled",
  });
}
test.beforeEach(({ page }) => {
  errors.length = 0;
  page.on("pageerror", (err) => errors.push(err.message));
  page.on("console", (msg) => {
    if (["warning", "error"].includes(msg.type())) errors.push(msg.text());
  });
  page.on("request", (req) => {
    if (
      /^https?:/.test(req.url()) &&
      new URL(req.url()).hostname !== "127.0.0.1"
    )
      errors.push("External asset");
  });
  page.on("response", (response) => {
    if (response.status() >= 400) errors.push(response.url());
  });
});
test.afterEach(async ({ page }) => {
  await collect(page);
  expect(errors).toEqual([]);
});
const custom = {
  sidebar: "#172338",
  selected: "#345577",
  accent: "#64deba",
  background: "#131620",
};
const profiles = [
  ["dark", "compact", "it", 13],
  ["light", "standard", "en", 14],
  ["dark", "large", "it", 16],
] as const;
for (const [width, height] of [
  [1440, 900],
  [390, 844],
] as const) {
  for (const [mode, density, lang, body] of profiles) {
    const stem = [width, mode, density, lang].join("-");
    test(stem, async ({ page, context }) => {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: mode });
      const entries: Record<string, string> = {
        language: lang,
        density,
        "color-mode": mode,
      };
      if (density === "large")
        Object.assign(entries, {
          palette: "custom",
          "custom-theme": JSON.stringify(custom),
        });
      await context.addCookies(
        Object.entries(entries).flatMap(([name, value]) =>
          ["forgia-", "forgia-lab-"].map((prefix) => ({
            name: prefix + name,
            value: encodeURIComponent(value),
            url: product,
          })),
        ),
      );
      await page.goto(product);
      await expect(page.locator("body")).toHaveCSS("font-size", body + "px");
      await expect(page.locator("html")).toHaveAttribute("lang", lang);
      await expect(page.locator("aside")).toHaveCount(0);
      await collect(page);
      await shot(page, stem + "-shell");
      await button(page, lang === "it" ? "Aspetto" : "Appearance").click();
      await expect(button(page, "Grafite")).toBeVisible();
      await shot(page, stem + "-colors");
      const box = await dialog(page).boundingBox();
      await page.getByRole("tab").nth(1).click();
      await shot(page, stem + "-size");
      await collect(page);
      expect((await dialog(page).boundingBox())?.height).toBe(box?.height);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width);
      await page.keyboard.press("Escape");
      await expect(
        button(page, lang === "it" ? "Aspetto" : "Appearance"),
      ).toBeFocused();
      await collect(page);
      await page.goto("/");
      await expect(page.getByText("Studio 01")).toBeVisible();
      await shot(page, stem + "-list");
    });
  }
}
const defaults = { light: "Porcellana", dark: "Grafite" } as const;
async function expectDraft(page: Page, mode: keyof typeof defaults) {
  const colors = defaultThemes[mode];
  const code = encodeTheme(colors);
  await expect(field(page, "Codice del tema")).toHaveValue(code);
  await expect(button(page, defaults[mode])).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(dialog(page).locator('[aria-pressed="true"]')).toHaveCount(1);
  await expect(
    page.getByLabel("Anteprima del tema", { exact: true }),
  ).toHaveCSS("--forgia-sidebar", colors.sidebar);
  await expect(
    page.getByLabel("Anteprima delle dimensioni", { exact: true }),
  ).toHaveCSS("--forgia-bg", colors.background);
  for (const [index, color] of code.split(",").entries())
    await expect(page.locator("input[type=color]").nth(index)).toHaveValue(
      color,
    );
}
for (const mode of ["light", "dark"] as const) {
  test(
    "effective theme, copy and persistence in " + mode,
    async ({ page, context }) => {
      await context.grantPermissions(["clipboard-read", "clipboard-write"]);
      await page.emulateMedia({ colorScheme: mode });
      await page.goto(product);
      const root = page.locator("html");
      const code = field(page, "Codice del tema");
      await open(page);
      await expectDraft(page, mode);
      await expect(root).toHaveCSS(
        "--forgia-sidebar",
        defaultThemes[mode].sidebar,
      );
      await expect(page.locator(".ds-shell")).toHaveAttribute(
        "data-ds-mode",
        "dark",
      );
      await button(page, "Copia codice del tema").click();
      await expect
        .poll(() => page.evaluate(() => navigator.clipboard.readText()))
        .toBe(encodeTheme(defaultThemes[mode]));
      await button(page, "Cielo").click();
      await button(page, "Annulla").click();
      expect(await context.cookies()).toEqual([]);
      await open(page);
      await expectDraft(page, mode);
      await page.getByRole("tab", { name: "Dimensioni" }).click();
      await page.getByText("Standard", { exact: true }).click();
      await save(page);
      await collect(page);
      await page.reload();
      await expect(root).toHaveAttribute("data-density", "standard");
      await expect(root).toHaveAttribute("data-palette", "mint");
      await open(page);
      await expectDraft(page, mode);
      await expectActiveFocus(page);
      await code.fill(encodeTheme(defaultThemes.dark));
      await button(page, "Applica codice").click();
      await expectDraft(page, "dark");
      await expect(root).toHaveAttribute("data-palette", "mint");
      await save(page);
      await collect(page);
      await page.reload();
      await expect(root).toHaveAttribute("data-palette", "custom");
      await expect(root).toHaveClass(/dark/);
      await expect(root).toHaveCSS(
        "--forgia-bg",
        defaultThemes.dark.background,
      );
      await open(page);
      await expectDraft(page, "dark");
      await button(page, defaults[mode]).click();
      await button(page, "Ripristina menta").click();
      await save(page);
      await collect(page);
      await page.reload();
      await expect(root).toHaveAttribute("data-palette", "mint");
      await expect(root).toHaveCSS(
        "--forgia-sidebar",
        defaultThemes[mode].sidebar,
      );
      await open(page);
      await expectDraft(page, mode);
    },
  );
}
test("effective theme after invalid code and identical selections", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  await open(page);
  const code = field(page, "Codice del tema");
  for (const action of ["Grafite", "Ripristina menta"]) {
    await code.fill("bad");
    await button(page, "Applica codice").click();
    await expect(page.getByText(/Inserisci quattro/)).toBeVisible();
    await button(page, action).click();
    await expect(page.getByText(/Inserisci quattro/)).toBeHidden();
    await expectDraft(page, "dark");
  }
  await button(page, "Applica codice").click();
  await save(page);
  await expect(page.locator("html")).toHaveAttribute("data-palette", "custom");
});

test("effective theme code can be applied immediately after copying on mobile", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(product);
  await open(page);
  await button(page, "Copia codice del tema").click();
  await expect(
    page.locator(".forgia-notification").getByText("Copiato"),
  ).toBeVisible();
  await field(page, "Codice del tema").fill(
    encodeTheme(defaultThemes.dark).toUpperCase(),
  );
  await button(page, "Applica codice").click();
  await expectDraft(page, "dark");
  await expect(page.locator(".forgia-notification")).toBeVisible();
});

async function tabPixels(tab: Locator) {
  const image = await tab.screenshot({ animations: "disabled" });
  return tab.evaluate(async (_, png) => {
    const img = new Image();
    img.src = "data:image/png;base64," + png;
    await img.decode();
    const canvas = document.createElement("canvas");
    canvas.width = img.width;
    canvas.height = img.height;
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    ctx.drawImage(img, 0, 0);
    // Sample the straight top edge away from the rounded corners and label.
    const pixel = (y: number) => {
      const rgb = ctx
        .getImageData(Math.floor(img.width / 2), y, 1, 1)
        .data.slice(0, 3);
      return {
        css: "rgb(" + rgb.join(", ") + ")",
        hex:
          "#" +
          Array.from(rgb, (v) => v.toString(16).padStart(2, "0")).join(""),
      };
    };
    return [pixel(1), pixel(4)] as const;
  }, image.toString("base64"));
}
async function expectActiveFocus(page: Page) {
  const tab = page.getByRole("tab", { name: "Colori" });
  const indicator = page
    .getByRole("tablist")
    .locator('[data-slot="indicator"]');
  await tab.click();
  await page.mouse.move(1, 1);
  await page.keyboard.press("Tab");
  await expect(tab).not.toBeFocused();
  await expect(tab).toHaveAttribute("aria-selected", "true");
  const box = await tab.boundingBox();
  const [rest, surface] = await tabPixels(tab);
  expect(rest).toEqual(surface);
  await expect(indicator).toHaveCSS("background-color", surface.css);
  await page.keyboard.press("Shift+Tab");
  await expect(tab).toBeFocused();
  await expect(tab).toHaveCSS("outline-style", "solid");
  await expect(tab).toHaveCSS("outline-width", "2px");
  await expect(tab).toHaveCSS("outline-offset", "-2px");
  const [focus, adjacent] = await tabPixels(tab);
  expect(await tab.boundingBox()).toEqual(box);
  expect(adjacent).toEqual(surface);
  await expect(tab).toHaveCSS("outline-color", focus.css);
  expect
    .soft(contrast(focus.hex, adjacent.hex), String(page.viewportSize()!.width))
    .toBeGreaterThanOrEqual(3);
}
const extreme = "#ffffff,#000000,#000000,#ffffff";
for (const preset of [...themePresets.map((item) => item.name), extreme]) {
  test("active tab focus on " + preset, async ({ page }) => {
    await page.goto(product);
    await open(page);
    if (preset === extreme) {
      await field(page, "Codice del tema").fill(extreme);
      await button(page, "Applica codice").click();
    } else await button(page, preset).click();
    await save(page);
    await collect(page);
    await page.reload();
    await open(page);
    for (const viewport of [
      { width: 1440, height: 900 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(viewport);
      await expectActiveFocus(page);
    }
  });
}

test("draft, preset, custom, import and reset", async ({ page, context }) => {
  await page.goto("/");
  await open(page);
  const code = field(page, "Codice del tema");
  for (const preset of themePresets) {
    await button(page, preset.name).click();
    await expect(code).toHaveValue(encodeTheme(preset.colors));
  }
  await button(page, "Genera palette casuale").click();
  await expect(code).toHaveValue(/^#[a-f0-9]{6}(,#[a-f0-9]{6}){3}$/);
  await code.fill("bad");
  await button(page, "Applica codice").click();
  await expect(page.getByText(/Inserisci quattro/)).toBeVisible();
  await button(page, "Annulla").click();
  expect(await context.cookies()).toEqual([]);
  await open(page);
  await code.fill(encodeTheme(custom));
  await button(page, "Applica codice").click();
  await expect(field(page, "Codice colore Sidebar")).toHaveValue(
    custom.sidebar,
  );
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await button(page, "Copia codice del tema").click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(encodeTheme(custom));
  await page.getByRole("tab", { name: "Dimensioni" }).click();
  await page.getByText("Confortevole", { exact: true }).click();
  await save(page);
  await collect(page);
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-density", "large");
  await expect(page.locator("html")).toHaveCSS(
    "--forgia-bg",
    custom.background,
  );
  await open(page);
  await button(page, "Cielo").click();
  await save(page);
  await open(page);
  await button(page, "Palette personalizzata").click();
  await expect(code).toHaveValue(encodeTheme(custom));
  await button(page, "Ripristina menta").click();
  await save(page);
  await expect(page.locator("html")).toHaveAttribute("data-palette", "mint");
});
test("validated first frame and malformed preferences", async ({
  page,
  context,
}) => {
  await context.addCookies(
    Object.entries({
      "forgia-lab-density": "wide",
      "forgia-lab-language": "%ZZ",
      "forgia-lab-palette": "custom",
      "forgia-lab-sidebar": "none",
      "forgia-lab-custom-theme": "%7B%7D",
    }).map(([name, value]) => ({ name, value, url: product })),
  );
  await page.addInitScript(() => {
    new MutationObserver((_, observer) => {
      if (
        document.documentElement &&
        !document.documentElement.hidden &&
        document.querySelector("main")
      ) {
        document.documentElement.dataset.first =
          document.documentElement.dataset.density;
        observer.disconnect();
      }
    }).observe(document, { subtree: true, attributes: true, childList: true });
  });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-first", "compact");
  await expect(page.locator("html")).toHaveAttribute("data-palette", "mint");
  await expect(button(page, "Comprimi sidebar")).toBeVisible();
});
test("navigation shortcuts and focus", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  const version = button(page, "Informazioni sulla versione");
  await version.press("Enter");
  await expect(dialog(page)).toContainText("0.3.0");
  await page.keyboard.press("Alt+2");
  await page.keyboard.press("Escape");
  await expect(version).toBeFocused();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Elenco");
  await button(page, "Comprimi sidebar").click();
  await collect(page);
  await page.reload();
  await expect(button(page, "Espandi sidebar")).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  await page.keyboard.press("Alt+2");
  await expect(field(page, "Nome")).toBeVisible();
  await page.keyboard.press("Alt+0");
  await expect(page.getByText("Studio 01")).toBeVisible();
});
test("search, history, no results and retry", async ({ page }) => {
  await page.goto("/");
  const search = page.getByRole("searchbox");
  await search.fill("Studio 25");
  await search.press("Enter");
  await expect(page.getByText("Studio 25")).toBeVisible();
  await expect(page).toHaveURL(/q=Studio\+25/);
  await collect(page);
  await page.reload();
  await expect(search).toHaveValue("Studio 25");
  await search.fill("Δ<invalid>");
  await expect(page.getByText("Nessun risultato")).toBeVisible();
  await page.goBack();
  await expect(page.getByText("Studio 25")).toBeVisible();
  await button(page, "Altre azioni").press("Enter");
  await page.getByRole("menuitem", { name: "Simula errore" }).click();
  await button(page, "Riprova").click();
  await expect(page.getByText("Studio 25")).toBeVisible();
});
test("masked input, translated validation and intact values", async ({
  page,
}) => {
  await page.goto("/");
  await button(page, "Modulo").click();
  const password = page.locator("input[autocomplete=off]").last();
  await password.fill("synthetic 🧪 &");
  await password.selectText();
  await button(page, "Mostra contenuto").click();
  await expect(password).toHaveAttribute("type", "text");
  expect(
    await password.evaluate((el: HTMLInputElement) => el.selectionEnd),
  ).toBe(14);
  await button(page, "Nascondi contenuto").click();
  await button(page, "Salva").click();
  await expect(page.getByText("Controlla questo campo.")).toBeVisible();
  await page.getByLabel("Lingua", { exact: true }).click();
  await page.getByRole("option", { name: "English" }).click();
  await expect(page.getByText("Check this field.")).toBeVisible();
  await expect(password).toHaveValue("synthetic 🧪 &");
  await collect(page);
  await page.reload();
  await expect(button(page, "Form")).toBeVisible();
});
test("batch confirmation and busy guard", async ({ page }) => {
  await page.goto("/");
  await button(page, "Altre azioni").click();
  await page.getByRole("menuitem", { name: "Conferma multipla" }).click();
  const edit = dialog(page).getByRole("textbox").last();
  const confirm = button(page, "Conferma");
  for (const invalid of ["ELIMINA", "ELIMINA 24"]) {
    await edit.fill(invalid);
    await expect(confirm).toBeDisabled();
  }
  await edit.fill("ELIMINA 25");
  await confirm.click();
  await page.keyboard.press("Escape");
  await page.mouse.click(1, 1);
  await expect(dialog(page)).toBeVisible();
  await expect(button(page, "Annulla")).toBeDisabled();
  await expect(dialog(page)).toBeHidden();
  await expect(page.locator(".forgia-notification")).toContainText(
    "Operazione completata",
  );
});
test("transient notices and switching context", async ({ page, context }) => {
  await page.goto("/");
  await button(page, "Notifiche").click();
  const issue = button(page, "Simula errore");
  for (let i = 0; i < 4; i++) await issue.click();
  const toasts = page.locator(".forgia-notification-error");
  await expect(toasts).toHaveCount(3);
  await expect(issue).toBeFocused();
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await button(page, "Copia").last().click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toContain("Operazione");
  await expect(toasts).toHaveCount(3);
  await button(page, "Menu account").click();
  await page.getByRole("menuitem", { name: "Cambia contesto" }).click();
  await expect(page.getByText("Luca Verdi")).toBeVisible();
  await expect(toasts).toHaveCount(0);
});

test("browser rejects persistence and clipboard", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(document, "cookie", {
      get: () => "forgia-lab-appearance=invalid",
      set: () => {
        throw Error("blocked");
      },
    });
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: () => Promise.reject(Error("denied")) },
    });
  });
  await page.goto("/");
  await open(page);
  await button(page, "Copia codice del tema").click();
  await expect(
    page.locator(".forgia-notification").getByText("Copia non disponibile."),
  ).toBeVisible();
  await button(page, "Salva tema").click();
  await expect(
    page
      .locator(".forgia-notification")
      .getByText("Impossibile salvare le preferenze."),
  ).toBeVisible();
  await expect(dialog(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await button(page, "Notifiche").click();
  await button(page, "Simula errore").click();
  await button(page, "Copia").last().click();
  await expect(
    page.locator(".forgia-notification").getByText("Copia non disponibile."),
  ).toBeVisible();
  await expect(dialog(page)).toBeHidden();
});
test("manual colors, invalid input and extreme palettes", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  await open(page);
  await field(page, "Codice colore Sidebar").fill("bad");
  await button(page, "Salva tema").click();
  await expect(dialog(page)).toBeVisible();
  await expect(button(page, "Copia codice del tema")).toBeDisabled();
  const color = page.locator("input[type=color]").first();
  await color.fill("#fafafa");
  await expect(field(page, "Codice colore Sidebar")).toHaveValue("#fafafa");
  await color.evaluate((input) => {
    Object.defineProperty(input, "value", { value: "bad", configurable: true });
    input.dispatchEvent(new Event("input", { bubbles: true }));
    Reflect.deleteProperty(input, "value");
  });
  const code = field(page, "Codice del tema");
  for (const value of [
    "#ffffff,#000000,#000000,#ffffff",
    "#777777,#777777,#777777,#777777",
    "#757575,#757575,#757575,#757575",
    "#000000,#000000,#ffffff,#737373",
  ]) {
    await code.fill(value);
    await button(page, "Applica codice").click();
    await expect(code).toHaveValue(value);
  }
  for (const n of [0.02, 0.97]) {
    await page.evaluate((value) => {
      Math.random = () => value;
    }, n);
    await button(page, "Genera palette casuale").click();
    await expect(code).toHaveValue(/^#[a-f0-9]{6},/);
  }
  await save(page);
  await open(page);
  await save(page);
});
test("multi-select, pagination and unknown totals", async ({ page }) => {
  await page.goto("/?page=2&size=10&state=active&state=pending&state=invalid");
  await expect(page.getByText("Studio 11")).toBeVisible();
  await expect(page.getByText("+1", { exact: true })).toBeVisible();
  const state = page.getByLabel("Stato", { exact: true }).first();
  await state.click();
  await page.getByRole("option", { name: "Attivo" }).click();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/size=10&state=pending/);
  await expect(page.getByText("Totale: 15")).toBeVisible();
  await page.getByRole("button", { name: "Pagina seguente" }).first().click();
  await expect(page).toHaveURL(/page=2/);
  await button(page, "Altre azioni").click();
  await page.getByRole("menuitem", { name: "Totale sconosciuto" }).click();
  await button(page, "Pagina precedente").click();
  await expect(button(page, "Pagina precedente")).toBeDisabled();
  await button(page, "Pagina successiva").click();
  await expect(button(page, "Pagina successiva")).toBeDisabled();
  await page.getByLabel("Righe per pagina", { exact: true }).first().click();
  await page.getByRole("option", { name: "50", exact: true }).click();
  await expect(page).toHaveURL(/size=50/);
});
test("row confirmation with clipboard, keyboard and cancel", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  const row = button(page, "Azioni per Studio 01");
  await row.hover();
  await expect(page.getByRole("tooltip")).toContainText("Azioni per Studio 01");
  await row.press("Enter");
  await page.keyboard.press("ArrowDown");
  await page.getByRole("menuitem", { name: "Rimuovi" }).press("Enter");
  await button(page, "Copia").click();
  await expect(button(page, "Copiato")).toBeVisible();
  const input = dialog(page).getByRole("textbox").last();
  await input.press("Control+v");
  await expect(input).toHaveValue("Studio 01");
  await expect(button(page, "Conferma")).toBeEnabled();
  await button(page, "Annulla").click();
  await expect(dialog(page)).toBeHidden();
  await page.getByText("Studio 01").click();
  await expect(input).toHaveValue("");
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toBeHidden();
});
test("reveal accelerators, focus and hidden documents", async ({ page }) => {
  await page.goto("/");
  const alt = async () => {
    await page.keyboard.down("Alt");
    await expect(page.locator("kbd").first()).toBeVisible();
  };
  await alt();
  await page.keyboard.press("n");
  await expect(page.getByText("Caricamento…").first()).toBeAttached();
  await page.keyboard.up("Alt");
  await page.keyboard.press("Alt+9");
  await button(page, "Comprimi sidebar").click();
  await alt();
  await page.keyboard.up("Alt");
  await button(page, "Espandi sidebar").click();
  await button(page, "Modulo").click();
  await alt();
  await page.evaluate(() => {
    for (const hidden of [true, false]) {
      Object.defineProperty(document, "hidden", {
        value: hidden,
        configurable: true,
      });
      document.dispatchEvent(new Event("visibilitychange"));
    }
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Alt" }));
    window.dispatchEvent(new Event("blur"));
  });
  await page.keyboard.up("Alt");
  await expect(page.locator("kbd")).toHaveCount(0);
  await field(page, "Nome").press("Alt+1");
  await expect(field(page, "Nome")).toBeVisible();
});
test("variant slots, independent groups, confirmation reset and focus API", async ({
  page,
}) => {
  await page.goto("/?samples");
  await expect(page.getByRole("status").first()).toContainText('["a2","a10"]');
  await page.keyboard.press("Alt+8");
  await expect(page.locator("output")).toContainText("· 8 ·");
  await button(page, "Conferma").click();
  await dialog(page).getByRole("textbox").last().fill("Beta");
  await dialog(page).getByRole("button", { name: "Salva" }).click();
  await expect(dialog(page)).toBeHidden();
  await button(page, "C").click();
  await page.getByPlaceholder(/Alpha/).fill("Alpha");
  await button(page, "Aggiorna").click();
  await expect(page.getByPlaceholder(/Beta/)).toHaveValue("");
  for (const [key, target] of [
    ["D", "Salva"],
    ["E", "Salva"],
    ["F", "Altre azioni"],
  ] as const) {
    await button(page, key).click();
    await expect(button(page, target)).toBeFocused();
  }
  await button(page, "Annulla").click();
  await button(page, "Salva").click();
  await button(page, "Riprova").click();
  await expect(dialog(page)).toContainText("Alpha");
  await button(page, "X").click();
  await expect(dialog(page)).toBeVisible();
  await button(page, "Y").click();
  await page.keyboard.press("Escape");
});

async function fixture(
  page: Page,
  width = 512,
  height = 256,
  mimeType = "image/png",
) {
  const data = await page.evaluate(
    ([w, h, type]: [number, number, string]) => {
      const canvas = document.createElement("canvas");
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = "red";
      ctx.fillRect(0, 0, w / 2, h);
      ctx.fillStyle = "blue";
      ctx.fillRect(w / 2, 0, w / 2, h);
      return canvas.toDataURL(type).split(",")[1]!;
    },
    [width, height, mimeType] as [number, number, string],
  );
  return { name: "synthetic", mimeType, buffer: Buffer.from(data, "base64") };
}
async function editor(page: Page) {
  await page.goto("/");
  await button(page, "Modulo").click();
  await field(page, "Nome").fill("Studio A");
  return page.locator("input[type=file]");
}
test("crop, zoom, discard, WebP roundtrip and named removal", async ({
  page,
}) => {
  const file = await editor(page);
  const image = await fixture(page);
  const canvas = page.locator("canvas");
  const crop = page.getByLabel(/Area di ritaglio/);
  const color = () =>
    canvas.evaluate((el: HTMLCanvasElement) =>
      Array.from(
        el.getContext("2d")!.getImageData(el.width / 2, 10, 1, 1).data,
      ),
    );
  await file.setInputFiles([]);
  const chooser = page.waitForEvent("filechooser");
  await button(page, "Carica immagine").click();
  await (await chooser).setFiles(image);
  await expect(canvas).toHaveAttribute("width", "512");
  await crop.hover();
  await page.mouse.wheel(0, -1000);
  await expect(canvas).toHaveAttribute("width", "128");
  for (const key of ["ArrowUp", "ArrowDown", "x", "-", "+"])
    await crop.press(key);
  for (let i = 0; i < 6; i++) await crop.press("Shift+ArrowLeft");
  expect(await color()).toEqual([0, 0, 255, 255]);
  for (let i = 0; i < 11; i++) await crop.press("Shift+ArrowRight");
  expect(await color()).toEqual([255, 0, 0, 255]);
  const box = (await canvas.boundingBox())!;
  await page.mouse.move(box.x + 25, box.y + 25);
  await page.mouse.down();
  await page.mouse.move(box.x + 55, box.y + 30);
  await page.mouse.up();
  await button(page, "Salva").click();
  await expect(button(page, "Scarta modifiche")).toHaveCount(0);
  await expect(canvas).toHaveAttribute("width", "128");
  expect((await color())[0]).toBeGreaterThan(240);
  await button(page, "Ritaglia e ridimensiona").click();
  await file.setInputFiles(await fixture(page, 300, 240, "image/jpeg"));
  await expect(canvas).toHaveAttribute("width", "300");
  await button(page, "Scarta modifiche").click();
  await expect(canvas).toHaveAttribute("width", "128");
  const remove = button(page, "Rimuovi immagine");
  await remove.click();
  await button(page, "Annulla").click();
  await expect(canvas).toBeVisible();
  await remove.click();
  const name = dialog(page).getByRole("textbox").last();
  await name.fill("Studio a");
  await expect(button(page, "Rimuovi")).toBeDisabled();
  await name.fill("Studio A");
  await button(page, "Rimuovi").click();
  await expect(canvas).toHaveCount(0);
  await button(page, "Scarta modifiche").click();
  await expect(canvas).toBeVisible();
  await button(page, "Salva").click();
});
test("invalid or animated content, size, abort and recovery", async ({
  page,
}) => {
  const file = await editor(page);
  const sample = await fixture(page);
  const header = Buffer.from(sample.buffer.subarray(0, 33));
  const animated = Buffer.from(sample.buffer);
  animated.write("acTL", 37);
  const webp = Buffer.alloc(24);
  webp.write("RIFF");
  webp.write("WEBPVP8X", 8);
  webp[20] = 2;
  for (const invalid of [
    { ...sample, buffer: Buffer.alloc(2 * 1024 * 1024 + 1) },
    { ...sample, mimeType: "image/svg+xml" },
  ]) {
    await file.setInputFiles(invalid);
    await expect(
      page
        .locator(".forgia-notification")
        .getByText("Usa PNG, JPEG o WebP fino a 2 MB.")
        .first(),
    ).toBeVisible();
  }
  for (const invalid of [
    { ...sample, buffer: Buffer.from("invalid content") },
    { ...sample, buffer: header },
    { ...sample, buffer: animated },
    { ...sample, mimeType: "image/webp", buffer: webp },
    await fixture(page, 8193, 1),
    await fixture(page, 1, 8193),
    await fixture(page, 4001, 4000),
  ]) {
    await file.setInputFiles(invalid);
    await expect(button(page, "Scarta modifiche")).toBeVisible();
    await expect(page.locator("canvas")).toHaveCount(0);
    await button(page, "Scarta modifiche").click();
  }
  await file.setInputFiles(sample);
  await expect(page.locator("canvas")).toBeVisible();
  await button(page, "Rimuovi immagine").click();
  await expect(page.locator("canvas")).toHaveCount(0);
  await button(page, "Salva").click();
});
test.describe("touch", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test("pinch gestures and touch sizing", async ({ page }) => {
    const file = await editor(page);
    await file.setInputFiles(await fixture(page));
    const crop = page.getByLabel(/Area di ritaglio/);
    await crop.scrollIntoViewIfNeeded();
    const bounds = (await crop.boundingBox())!;
    const y = bounds.y + bounds.height / 2;
    const x = bounds.x + bounds.width / 2;
    const session = await page.context().newCDPSession(page);
    const points = (delta: number) => [
      { x: x - delta, y, id: 0 },
      { x: x + delta, y, id: 1 },
    ];
    await session.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: points(12),
    });
    await session.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: points(48),
    });
    await session.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [],
    });
    await expect
      .poll(async () =>
        Number(await page.locator("canvas").getAttribute("width")),
      )
      .toBeLessThan(512);
    expect(
      (await button(page, "Salva").boundingBox())!.height,
    ).toBeGreaterThanOrEqual(44);
    await collect(page);
  });
});

test("busy clipboard, language before validation, URL idempotence", async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: () => new Promise((resolve) => setTimeout(resolve, 300)),
      },
    });
  });
  await page.goto("/");
  await open(page);
  await button(page, "Copia codice del tema").dblclick();
  await expect(
    page.locator(".forgia-notification").getByText("Copiato"),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  const historyLength = await page.evaluate(() => {
    history.replaceState(null, "", "/?q=same");
    return history.length;
  });
  await page.getByRole("searchbox").fill("same");
  await page.getByRole("searchbox").press("Enter");
  await expect(page.getByText("Nessun risultato")).toBeVisible();
  expect(await page.evaluate(() => history.length)).toBe(historyLength);
  await button(page, "Modulo").click();
  await button(page, "Mostra contenuto").press("Enter");
  await field(page, "Nome").fill("a".repeat(130) + " — <Beta> è");
  await page.getByLabel("Lingua", { exact: true }).click();
  await page.getByRole("option", { name: "English" }).click();
  await field(page, "Password").fill("b".repeat(121));
  await button(page, "Save").click();
  await expect(page.getByText("Check this field.")).toBeVisible();
});
test("recover after conversion failure and retain form on retry", async ({
  page,
}) => {
  const file = await editor(page);
  const sample = await fixture(page);
  const area = page.locator(".ds-dropzone > div").first();
  for (const type of ["pointerdown", "wheel", "keydown"])
    await area.dispatchEvent(type);
  await file.setInputFiles({ ...sample, buffer: Buffer.from("bad") });
  await expect(button(page, "Scarta modifiche")).toBeVisible();
  await button(page, "Salva").click();
  await expect(
    page
      .locator(".forgia-notification")
      .getByText("Immagine non disponibile.")
      .first(),
  ).toBeVisible();
  await file.setInputFiles(sample);
  const canvas = page.locator("canvas");
  await expect(canvas).toBeVisible();
  await canvas.hover();
  await page.mouse.down();
  await page.mouse.move(150, 180);
  await page.mouse.up();
  await canvas.evaluate((el) =>
    Object.defineProperty(el, "toBlob", {
      value: (cb: BlobCallback) => setTimeout(() => cb(null), 650),
      configurable: true,
    }),
  );
  await button(page, "Salva").click();
  await expect(button(page, "Rimuovi immagine")).toBeDisabled();
  for (const type of ["pointermove", "keydown", "wheel"])
    await area.dispatchEvent(type);
  await expect(button(page, "Rimuovi immagine")).toBeEnabled();
  await expect(field(page, "Nome")).toHaveValue("Studio A");
  await canvas.evaluate((el) => Reflect.deleteProperty(el, "toBlob"));
  await button(page, "Salva").click();
  await expect(button(page, "Scarta modifiche")).toHaveCount(0);
});
for (const operation of ["encode", "decode", "reject"]) {
  test(
    "discard late " + operation + " after switching context",
    async ({ page }) => {
      const file = await editor(page);
      const sample = await fixture(page);
      if (operation === "encode") {
        await file.setInputFiles(sample);
        await expect(page.locator("canvas")).toBeVisible();
        await page.evaluate(() => {
          const original = HTMLCanvasElement.prototype.toBlob;
          HTMLCanvasElement.prototype.toBlob = function (cb, type, quality) {
            original.call(
              this,
              (blob) => {
                Reflect.set(window, "finish", () => cb(blob));
              },
              type,
              quality,
            );
          };
        });
      } else {
        await page.evaluate((reject) => {
          const decode = HTMLImageElement.prototype.decode;
          HTMLImageElement.prototype.decode = function () {
            return new Promise<void>((success, fail) => {
              Reflect.set(window, "finish", () =>
                reject
                  ? fail(Error("invalid"))
                  : decode.call(this).then(success, fail),
              );
            });
          };
        }, operation === "reject");
        await file.setInputFiles(sample);
      }
      await button(page, "Salva").click();
      await expect(button(page, "Salva")).toBeDisabled();
      await page.waitForFunction(() => Reflect.has(window, "finish"));
      await button(page, "Menu account").click();
      await page.getByRole("menuitem", { name: "Cambia contesto" }).click();
      await expect(field(page, "Nome")).toHaveValue("");
      await page.evaluate(async () => await Reflect.get(window, "finish")());
      await expect(page.locator("canvas")).toHaveCount(0);
      await expect(page.locator(".forgia-notification")).toHaveCount(0);
    },
  );
}

test("browser preference namespaces", async ({ page, browser }) => {
  await page.goto("/");
  await page.getByLabel("Lingua", { exact: true }).click();
  await page.getByRole("option", { name: "English" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await collect(page);
  await page.goto(product);
  await expect(page.locator("html")).toHaveAttribute("lang", "it");
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  const fresh = await browser.newPage();
  await fresh.goto(page.url());
  await expect(fresh.locator("html")).toHaveAttribute("lang", "it");
  await fresh.close();
});
test("320 pixel reflow and enlarged type", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 680 });
  await page.goto("/?long");
  await expect(page.getByText(/Δοκιμή/)).toBeVisible();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 320);
  await open(page);
  await page.getByRole("tab", { name: "Lingua" }).click();
  await expect(
    dialog(page).getByRole("button", { name: "Lingua", exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 720, height: 500 });
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  await open(page);
  await expect(button(page, "Annulla")).toBeInViewport();
  await expect(page.locator("html")).toHaveJSProperty("scrollWidth", 720);
  await page.keyboard.press("Escape");
  await expect(button(page, "Aspetto")).toBeFocused();
});
test("duplicate notice, hover pause and separate lifetimes", async ({
  page,
}) => {
  await page.clock.install();
  await page.goto("/");
  await button(page, "Notifiche").click();
  await button(page, "Operazione completata").dblclick();
  const messages = page.locator(".forgia-notification");
  await expect(messages).toHaveCount(1);
  await messages.hover();
  await page.clock.fastForward(8000);
  await expect(messages).toHaveCount(1);
  await button(page, "Simula errore").click();
  await expect(messages).toHaveCount(2);
  await page.clock.fastForward(7000);
  await expect(messages).toHaveCount(1);
  await expect(messages).toContainText("Operazione 1");
  await page.clock.fastForward(9000);
  await expect(messages).toHaveCount(0);
});

test("cancel batch on scope history change even when count is unchanged", async ({
  page,
}) => {
  await page.goto("/?size=10&scope=organization");
  await expect(page.getByText("Studio Alfa").first()).toBeVisible();
  await expect(page.getByText("Officina 01")).toHaveCount(0);
  await button(page, "Pagina seguente").click();
  await button(page, "Altre azioni").click();
  await page.getByRole("menuitem", { name: "Conferma multipla" }).click();
  await dialog(page).getByRole("textbox").last().fill("ELIMINA 25");
  await expect(button(page, "Conferma")).toBeEnabled();
  await page.goBack();
  await expect(dialog(page)).toBeHidden();
  await button(page, "Altre azioni").click();
  await page.getByRole("menuitem", { name: "Conferma multipla" }).click();
  await expect(button(page, "Conferma")).toBeDisabled();
  await page.keyboard.press("Escape");
});
test("copy full error and retry from table independently of notices", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/?long");
  await button(page, "Notifiche").click();
  const issue = button(page, "Simula errore");
  await issue.click();
  const message = page.locator(".forgia-notification-error").first();
  const details = await message.locator("[data-slot=description]").innerText();
  expect(details.length).toBeGreaterThan(300);
  await button(page, "Copia").click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe("Errore\n" + details);
  await issue.click();
  await issue.click();
  await button(page, "Elenco").click();
  await button(page, "Altre azioni").click();
  await page.getByRole("menuitem", { name: "Simula errore" }).click();
  await expect(page.locator(".forgia-notification-error")).toHaveCount(3);
  await button(page, "Riprova").click();
  await expect(page.getByText("Studio 01")).toBeVisible();
});
