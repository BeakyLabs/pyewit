import { mkdirSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { createInstrumenter } from "istanbul-lib-instrument";
import { relative } from "node:path";
export default function instrument() {
  return {
    name: "forgia-coverage",
    enforce: "post",
    transform(source, id) {
      const file = relative(process.cwd(), id).replace(
        /\.vue\?vue&type=script.*/,
        ".vue",
      );
      if (!/^(app|shared)\/[^?]+\.(ts|vue)$/.test(file)) return;
      if (!source.trim() || /^import _sfc_main from/.test(source)) return;
      const path = "../reports/web/generated/" + file;
      mkdirSync(dirname(path), { recursive: true });
      writeFileSync(path, source);
      const instrumenter = createInstrumenter({
        esModules: true,
        compact: false,
        coverageGlobalScope: "window",
        coverageGlobalScopeFunc: false,
      });
      return { code: instrumenter.instrumentSync(source, file), map: null };
    },
  };
}
