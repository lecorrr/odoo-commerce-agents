import { expect, test } from "./visitor";

test("the catalogue leads to a product, and a variant changes the price", async ({
  page,
  expectAccessible,
}) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Зберемо вас у гори");
  await expectAccessible();

  await page.getByRole("link", { name: /Термос «Полонина»/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Термос «Полонина»");
  const price = page.getByText(/^[\d\s]+\sгрн$/).first();
  const small = await price.textContent();
  await page.getByRole("radio", { name: "1 л" }).check();
  await expect(price).not.toHaveText(small ?? "");
  await expectAccessible();
});

test("the rules of the shop have a page each", async ({ page, expectAccessible }) => {
  await page.goto("/info/delivery");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Доставка");
  await expectAccessible();
  await page.getByRole("navigation", { name: "Теми" }).getByText("Гарантія").click();
  await expect(page.getByRole("heading", { level: 1 }).first()).toContainText("Гарантія");
});

test("an address that leads nowhere says so and shows the way back", async ({ browser }) => {
  // The browser reports the 404 in its console, so this page is a plain one.
  const page = await browser.newPage();
  for (const path of ["/products/999999", "/info/secrets", "/nothing"]) {
    const answer = await page.goto(path);
    expect(answer?.status()).toBe(404);
    await expect(page.getByRole("link", { name: "До каталогу" })).toBeVisible();
  }
  await page.close();
});

test("a request to call back reaches the shop", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("textbox", { name: "Ім’я" }).fill("Ігор Лис");
  await page.getByRole("textbox", { name: "Телефон" }).fill("12345");
  await page.getByRole("textbox", { name: "Що потрібно" }).fill("Двадцять спальників для клубу");
  await page.getByRole("button", { name: "Подзвоніть мені" }).click();
  await expect(page.getByText("Перевірте номер")).toBeVisible();

  // What was written stays, and only the phone has to be written again.
  await expect(page.getByRole("textbox", { name: "Ім’я" })).toHaveValue("Ігор Лис");
  const phone = `067${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;
  await page.getByRole("textbox", { name: "Телефон" }).fill(phone);
  await page.getByRole("button", { name: "Подзвоніть мені" }).click();
  await expect(page.getByText(`Дякуємо! Менеджер подзвонить на ${phone}`)).toBeVisible();
});
