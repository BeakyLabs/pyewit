import { expect, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";

const steps = [
  "width-transition",
  "down",
  "up",
  "up-outside",
  "click",
  "click-outside",
  "submit",
  "invalid",
  "validated",
  "busy",
  "prepare",
  "toBlob",
  "decode",
  "held",
  "disabled-down",
  "disposed",
  "released",
  "encoded",
  "decoded",
  "rejected",
  "committed",
  "settled",
] as const;
type Step = (typeof steps)[number];
type Operation = "encode" | "decode" | "reject";

declare global {
  interface Window {
    recordImageStep: (step: Step) => void;
    finishImage: () => void;
  }
}

// Install before selection: even a visible canvas can still have a moving frame.
export function observeImage(
  save: HTMLElement | SVGElement,
  operation: Operation,
) {
  const record = window.recordImageStep;
  const form = save.closest("form")!;
  form.addEventListener("submit", () => record("submit"), true);
  form.addEventListener("invalid", () => record("invalid"), true);
  save.addEventListener("pointerdown", () =>
    record(save.hasAttribute("disabled") ? "disabled-down" : "down"),
  );
  for (const event of ["pointerup", "click"] as const) {
    document.addEventListener(
      event,
      (e) => {
        if (!save.isConnected || save.hasAttribute("disabled")) return;
        const hit = save.contains(e.target as Node);
        if (event === "click") record(hit ? "click" : "click-outside");
        else record(hit ? "up" : "up-outside");
      },
      true,
    );
  }
  new MutationObserver(() => {
    if (save.hasAttribute("disabled")) record("busy");
  }).observe(save, { attributes: true, attributeFilter: ["disabled"] });
  if (operation === "encode") {
    const preview = new MutationObserver(() => {
      const area = form.querySelector("canvas")?.parentElement;
      if (!area) return;
      preview.disconnect();
      if (
        area
          .getAnimations()
          .some(
            (a) =>
              a instanceof CSSTransition && a.transitionProperty === "width",
          )
      )
        record("width-transition");
    });
    preview.observe(form, { childList: true, subtree: true });
    const original = HTMLCanvasElement.prototype.toBlob;
    HTMLCanvasElement.prototype.toBlob = function (cb, type, quality) {
      record("toBlob");
      original.call(
        this,
        (blob) => {
          window.finishImage = () => {
            record("released");
            if (blob?.type === "image/webp") record("encoded");
            cb(blob);
          };
          record("held");
        },
        type,
        quality,
      );
    };
  } else {
    const decode = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = function () {
      record("decode");
      return new Promise<void>((success, fail) => {
        window.finishImage = () => {
          record("released");
          if (operation === "reject") {
            record("rejected");
            fail(Error("invalid"));
          } else {
            void decode.call(this).then(() => {
              record("decoded");
              success();
            }, fail);
          }
        };
        record("held");
      });
    };
  }
}

export async function lateImage(
  page: Page,
  operation: Operation,
  run: (events: Step[]) => Promise<void>,
) {
  const events: Step[] = [];
  const mode = process.env.FORGIA_COVERAGE ? "coverage" : "normal";
  const path = "../reports/image-" + mode + "-" + operation + ".json";
  mkdirSync("../reports", { recursive: true });
  let complete = false;
  try {
    await page.exposeFunction("recordImageStep", (event: Step) => {
      if (steps.includes(event)) events.push(event);
    });
    await run(events);
    // Decoding may start on either side of the submit. Both conversions
    // must be held before the second press and released only after disposal.
    const conversion = operation === "encode" ? "toBlob" : "decode";
    const outcome = {
      encode: "encoded",
      decode: "decoded",
      reject: "rejected",
    }[operation];
    const sequence = [
      "down",
      "up",
      "click",
      "submit",
      "validated",
      "prepare",
      "busy",
      ...(operation === "encode" ? ["toBlob", "held"] : []),
      "disabled-down",
      "disposed",
      "released",
      outcome,
      "settled",
    ];
    expect(
      events.filter(
        (step) =>
          step === conversion || step === "held" || step === "disabled-down",
      ),
    ).toEqual([conversion, "held", "disabled-down"]);
    const ordered =
      operation === "encode"
        ? events
        : events.filter((step) => step !== "decode" && step !== "held");
    expect(ordered).toEqual(sequence);
    complete = true;
  } finally {
    writeFileSync(path, JSON.stringify({ complete, events }) + "\n");
  }
}
