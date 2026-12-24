import { expect, test } from "./visitor";

test("on a phone the chat takes the whole screen, and no page is wider than it", async ({
  page,
  chat,
  expectAccessible,
}) => {
  for (const path of ["/", "/info/choosing"]) {
    await page.goto(path);
    const extra = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(extra).toBe(0);
  }
  await chat.open();
  const screen = page.viewportSize();
  expect(await chat.window.boundingBox()).toEqual({ x: 0, y: 0, ...screen });
  await chat.window.getByRole("button", { name: "Скільки коштує доставка?" }).tap();
  await expect(chat.from("Помічник").last()).toContainText("3000 грн");
  await expectAccessible();
  await chat.window.getByRole("button", { name: "Закрити чат" }).tap();
  await expect(chat.window).toBeHidden();
});
