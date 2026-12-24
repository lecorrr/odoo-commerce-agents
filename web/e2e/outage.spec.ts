import { execFileSync } from "node:child_process";

import { expect, test } from "@playwright/test";

/** It takes the hub away from everybody, so it runs last and alone: see playwright.config.ts. */
function compose(...command: string[]): void {
  execFileSync("docker", ["compose", "--progress=quiet", ...command], { cwd: ".." });
}

/** Not `start --wait`, which only the newest Compose knows. */
function startTheHub(): void {
  compose("up", "--detach", "--wait", "--no-deps", "--no-recreate", "api");
}

test.afterEach(startTheHub);

test("a visitor who came during an outage gets the shop with one click after it", async ({
  page,
}) => {
  compose("stop", "api");
  await page.goto("/");
  await expect(page.getByText("Магазин зараз не відповідає")).toBeVisible();
  // What Docker asks: the website itself is well.
  expect((await page.request.get("/robots.txt")).ok()).toBe(true);
  startTheHub();
  await page.getByRole("button", { name: "Спробувати ще раз" }).click();
  await expect(page.getByRole("link", { name: /Термос «Полонина»/ })).toBeVisible();
});
