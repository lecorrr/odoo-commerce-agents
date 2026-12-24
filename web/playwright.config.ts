import { existsSync } from "node:fs";

import { defineConfig, devices } from "@playwright/test";

/** Against the running demo: `make demo`, then `make test-browser`. */
const settings = new URL("../.env", import.meta.url);
if (existsSync(settings)) process.loadEnvFile(settings);
if (!process.env.SANDBOX) {
  throw new Error("The browser tests place orders, so they need the demo with its sandbox.");
}
const chromium = process.env.CHROMIUM_PATH; // where a system has a browser of its own

export default defineConfig({
  testDir: "e2e",
  timeout: 45_000,
  expect: { timeout: 20_000 }, // an answer goes through the queue, the assistant and Odoo
  forbidOnly: Boolean(process.env.CI),
  workers: 3,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${process.env.WEB_PORT ?? 3060}`,
    locale: "uk-UA",
    timezoneId: "Europe/Kyiv",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: chromium ? { executablePath: chromium } : {},
  },
  projects: [
    {
      name: "desktop",
      use: devices["Desktop Chrome"],
      testIgnore: ["phone.spec.ts", "outage.spec.ts"],
    },
    { name: "phone", use: devices["Pixel 7"], testMatch: "phone.spec.ts" },
    {
      name: "outage",
      use: devices["Desktop Chrome"],
      testMatch: "outage.spec.ts",
      dependencies: ["desktop", "phone"],
    },
  ],
});
