import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests", fullyParallel: false, retries: 0, workers: 1,
  timeout: 210_000, expect: { timeout: 25_000 },
  reporter: [["list"]],
  use: { baseURL: "http://127.0.0.1:3000", trace: "retain-on-failure", screenshot: "only-on-failure", ...devices["Desktop Chrome"] },
});
