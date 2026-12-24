import { AxeBuilder } from "@axe-core/playwright";
import { test as base, expect, type Locator, type Page } from "@playwright/test";

/** Every visitor has an address of its own, because the shop counts messages by address. */
function newAddress(): string {
  const part = () => 1 + Math.floor(Math.random() * 254);
  return `10.${part()}.${part()}.${part()}`;
}

export class Chat {
  readonly window: Locator;
  readonly field: Locator;
  readonly log: Locator;

  constructor(readonly page: Page) {
    this.window = page.getByRole("dialog");
    this.field = this.window.getByRole("textbox", { name: "Ваше повідомлення" });
    this.log = this.window.getByRole("log");
  }

  async open(): Promise<void> {
    await this.page.getByRole("button", { name: "Запитати помічника" }).last().click();
    await expect(this.window).toBeVisible();
  }

  async say(text: string): Promise<void> {
    await this.field.fill(text);
    await this.field.press("Enter");
  }

  from(author: "Помічник" | "Менеджер" | "Ви"): Locator {
    const heading = this.page.getByRole("heading", { name: author, exact: true });
    return this.log.getByRole("article").filter({ has: heading });
  }
}

type Fixtures = { chat: Chat; expectAccessible: () => Promise<void> };

export const test = base.extend<Fixtures>({
  extraHTTPHeaders: async ({ extraHTTPHeaders }, use) => {
    await use({ ...extraHTTPHeaders, "x-forwarded-for": newAddress() });
  },
  // A page that works and complains in the console does not pass.
  page: async ({ page }, use) => {
    const complaints: string[] = [];
    page.on("pageerror", (error) => complaints.push(error.message));
    page.on("console", (line) => {
      if (line.type() === "error") complaints.push(line.text());
    });
    await use(page);
    expect(complaints).toEqual([]);
  },
  chat: async ({ page }, use) => use(new Chat(page)),
  expectAccessible: async ({ page }, use) =>
    use(async () => {
      const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
      const { violations } = await new AxeBuilder({ page }).withTags(tags).analyze();
      expect(violations.map((found) => [found.id, found.nodes.map((node) => node.html)])).toEqual(
        [],
      );
    }),
});

export { expect };
