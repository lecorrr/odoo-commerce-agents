import { randomUUID } from "node:crypto";

import { expect, test } from "./visitor";

const ODOO = process.env.ODOO_PUBLIC_URL ?? "http://127.0.0.1:8069";

test("a person answers in Odoo, and the visitor reads it without a reload", async ({
  page,
  chat,
  browser,
}) => {
  const password = process.env.ODOO_ADMIN_PASSWORD ?? "";
  const matter = `справа ${randomUUID().slice(0, 8)}`;
  await page.goto("/");
  await chat.open();
  await chat.say(`Покличте, будь ласка, менеджера, ${matter}`);
  await expect(chat.from("Помічник").last()).toContainText("менеджер");

  const office = await browser.newPage({ baseURL: ODOO });
  await office.goto("/web/login");
  await office.locator("input[name=login]").fill("admin");
  await office.locator("input[name=password]").fill(password);
  await office.locator(".oe_login_form button[type=submit]").click();
  await office.locator(".o_main_navbar").waitFor();
  const id = await office.evaluate(async (words) => {
    const params = {
      model: "assistant.conversation",
      method: "search",
      args: [[["line_ids.text", "ilike", words]]],
      kwargs: {},
    };
    const answer = await fetch("/web/dataset/call_kw", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", method: "call", params }),
    });
    return (await answer.json()).result[0];
  }, matter);
  await office.goto(`/odoo/chats/${id}`);
  await office.locator("[name=draft_reply] textarea").fill("Добрий день, це Оксана. Слухаю вас.");
  await office.locator("button[name=action_send]").click();

  await expect(chat.from("Менеджер")).toContainText("це Оксана");
  await expect(chat.window).toContainText("Розмову веде менеджер");

  // And the other way round: the person sees what the visitor writes next.
  await chat.say("Дякую, чекаю на рахунок");
  await expect(office.locator(".o_assistant_customer").last()).toContainText("чекаю на рахунок");
  await office.close();
});
