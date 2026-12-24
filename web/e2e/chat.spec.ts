import { expect, test } from "./visitor";

test("a question gets an answer without a reload, and the conversation stays", async ({
  page,
  chat,
  expectAccessible,
}) => {
  await page.goto("/");
  await chat.open();
  await expect(chat.window).toContainText("Програма зі штучним інтелектом");
  await expectAccessible();

  await chat.window.getByRole("button", { name: "Скільки коштує доставка?" }).click();
  await expect(chat.from("Помічник").last()).toContainText("3000 грн");
  await expectAccessible();

  await page.goto("/info/payment");
  await chat.open();
  await expect(chat.from("Ви")).toHaveText(/Скільки коштує доставка\?/);
  await expect(chat.from("Помічник").last()).toContainText("3000 грн");
});

test("an order is made from a product's page, and the visitor confirms it", async ({
  page,
  chat,
}) => {
  await page.goto("/");
  await page.getByRole("link", { name: /Газовий балон 230 г/ }).click();
  await page.getByRole("button", { name: "Замовити в чаті" }).click();
  // The words are ready, and nothing is sent until the visitor sends it.
  await expect(chat.field).toHaveValue(/Хочу замовити: Газовий балон 230 г.*, 1 шт\./);
  await expect(chat.log.getByRole("article")).toHaveCount(0);

  const words = await chat.field.inputValue();
  await chat.say(`${words}\nОлена Коваль 0671234567\nЛьвів, відділення 5, при отриманні`);
  await expect(chat.from("Помічник").last()).toContainText(
    "Отримувач: Олена Коваль, +380671234567",
  );
  const confirm = chat.window.getByRole("button", { name: "Підтвердити" });
  await confirm.click();
  await expect(chat.from("Помічник").last()).toContainText(/S\d{5}/);
  await expect(confirm).toBeHidden(); // an old button would order a second time
});

test("links to the shop open here, and the others in a new tab", async ({ page, chat }) => {
  await page.goto("/");
  await chat.open();
  await chat.say("Який у вас намет на двох?");
  const link = chat.from("Помічник").last().getByRole("link").first();
  await expect(link).toHaveAttribute("href", /^\/products\/\d+$/);
  await link.click();
  await expect(page).toHaveURL(/\/products\/\d+$/);
  await expect(chat.window).toBeVisible(); // the chat stays open beside the product

  await chat.say("Я бачив такий на https://example.com/tent");
  const other = chat.from("Ви").last().getByRole("link");
  await expect(other).toHaveAttribute("target", "_blank");
  await expect(other).toHaveAttribute("rel", "noopener noreferrer nofollow");
});

test("the chat works from the keyboard", async ({ page, chat }) => {
  await page.goto("/");
  const launcher = page.getByRole("button", { name: "Запитати помічника" }).last();
  await launcher.focus();
  await page.keyboard.press("Enter");
  await expect(chat.field).toBeFocused();
  await page.keyboard.type("Перший рядок");
  await page.keyboard.press("Shift+Enter");
  await page.keyboard.type("другий");
  await expect(chat.field).toHaveValue("Перший рядок\nдругий");
  await page.keyboard.press("Enter");
  await expect(chat.from("Ви")).toContainText("Перший рядок\nдругий");
  await expect(chat.field).toHaveValue("");
  await page.keyboard.press("Escape");
  await expect(chat.window).toBeHidden();
  await expect(launcher).toBeFocused();
});

test("two messages written quickly on a slow line are one conversation", async ({ page, chat }) => {
  await page.goto("/");
  await chat.open();
  const line = await page.context().newCDPSession(page);
  await line.send("Network.enable");
  await line.send("Network.emulateNetworkConditions", {
    offline: false,
    latency: 1000, // of every answer, in milliseconds
    downloadThroughput: -1,
    uploadThroughput: -1,
  });
  await chat.say("Добрий день!");
  await chat.say("Скільки коштує доставка?");
  await expect(chat.from("Ви")).toHaveCount(2); // on the screen at once, sent or not
  await expect(chat.from("Помічник").last()).toContainText("3000 грн", { timeout: 20_000 });
  await page.reload();
  await chat.open();
  await expect(chat.from("Ви")).toContainText(["Добрий день!", "Скільки коштує доставка?"]);
});

test("a message that did not get through can be sent again, and arrives once", async ({
  browser,
  chat,
  page,
}) => {
  await page.goto("/");
  await chat.open();
  await chat.say("Перше повідомлення");
  await expect(chat.from("Помічник").last()).toBeVisible();
  await page.close();

  // The console complains of the lost connection, so this page is a plain one.
  const lost = await browser.newPage({ extraHTTPHeaders: { "x-forwarded-for": "10.9.8.7" } });
  await lost.goto("/");
  const again = new (chat.constructor as new (page: typeof lost) => typeof chat)(lost);
  await again.open();
  let isDown = true;
  await lost.route("**/api/chat/messages", (route) => {
    if (isDown && route.request().method() === "POST") return route.abort();
    return route.continue();
  });
  await again.say("Чи є газовий балон?");
  await expect(again.window.getByRole("alert")).toContainText("Не надіслано.");
  isDown = false;
  await again.window.getByRole("button", { name: "Надіслати ще раз" }).click();
  await expect(again.from("Помічник").last()).toContainText("Газовий балон");
  await expect(again.from("Ви")).toHaveCount(1);
  await lost.close();
});

test("the browser forgets the conversation when it is told to", async ({ page, chat, context }) => {
  await page.goto("/");
  await chat.open();
  await chat.say("Доброго дня!");
  await expect(chat.from("Помічник").last()).toBeVisible();
  expect((await context.cookies()).map((cookie) => cookie.name)).toEqual(["chat"]);
  await chat.window.getByRole("button", { name: "Забути розмову" }).click();
  await expect(chat.log.getByRole("article")).toHaveCount(0);
  expect(await context.cookies()).toEqual([]);
  await page.reload();
  await chat.open();
  await expect(chat.window.getByRole("button", { name: "Де моє замовлення?" })).toBeVisible();
});
