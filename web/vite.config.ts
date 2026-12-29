import instrument from "./scripts/instrument.mjs";
import vue from "@vitejs/plugin-vue";
import ui from "@nuxt/ui/vite";
import { defineConfig } from "vite";
import { icons as lucide } from "@iconify-json/lucide";
import { globSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import config from "./app.config.ts";
export default defineConfig(({ mode }) => {
  const measuring = Boolean(process.env.FORGIA_COVERAGE);
  const lab = mode === "lab";
  const output = lab ? "dist-lab" : "dist";
  const icons = new Set<string>();
  for (const source of globSync(
    lab
      ? ["app/**/*.vue", "app/**/*.ts", "tests/lab/**/*.vue"]
      : ["app/**/*.vue", "app/**/*.ts"],
  ))
    for (const [, name] of readFileSync(source, "utf8").matchAll(
      /i-lucide-([a-z0-9-]+)/g,
    )) {
      if (!name || !(lucide.icons[name] || lucide.aliases?.[name]))
        throw Error("Unknown icon " + name);
      icons.add("lucide:" + name);
    }
  return {
    cacheDir: ".nuxt-ui/vite",
    plugins: [
      vue(),
      measuring && instrument(),
      ui({
        root: resolve(".nuxt-ui"),
        ui: config.ui,
        router: false,
        colorMode: false,
        dts: false,
        icon: { mode: "svg", clientBundle: { icons: [...icons] } },
      }),
    ],
    resolve: {
      alias: {
        "~": resolve("app"),
        "#shared": resolve("shared"),
        "#entry": resolve(lab ? "tests/lab/AppLab.vue" : "app/AppWelcome.vue"),
      },
    },
    build: {
      outDir: measuring ? "dist-coverage/" + mode : output,
      rolldownOptions: {
        output: {
          codeSplitting: {
            groups: [
              { name: "reka", test: /node_modules\/reka-ui/ },
              { name: "ui", test: /node_modules\/@nuxt/ },
              { name: "vue", test: /node_modules\/@vue/ },
            ],
          },
        },
      },
    },
  };
});
