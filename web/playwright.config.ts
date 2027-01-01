import { defineConfig } from "@playwright/test";
const coverage = Boolean(process.env.PYEWIT_COVERAGE);
export default defineConfig({
  testDir: "tests",
  use: {
    actionTimeout: 4500,
    baseURL: "http://127.0.0.1:39186",
    reducedMotion: "reduce",
    viewport: { width: 1440, height: 900 },
  },
  expect: { timeout: 3500 },
  workers: 1,
  timeout: 20000,
  webServer: [
    {
      stderr: "ignore",
      command:
        "python3 -m http.server 39186 --bind 127.0.0.1 --directory " +
        (coverage ? "dist-coverage/lab" : "dist-lab"),
      url: "http://127.0.0.1:39186",
    },
    {
      stderr: "ignore",
      command:
        "python3 -m http.server 39187 --bind 127.0.0.1 --directory " +
        (coverage ? "dist-coverage/production" : "dist"),
      url: "http://127.0.0.1:39187",
    },
  ],
});
