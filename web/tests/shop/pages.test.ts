import { readFileSync } from "node:fs";

import { describe, expect, test } from "vitest";

import type { Product } from "@/server/hub";
import { blocks } from "@/shop/article";
import { shelves } from "@/shop/catalogue";
import { shapeOf, tintOf } from "@/shop/shapes";
import { skyAt } from "@/shop/sky";
import { isTopic, TOPICS } from "@/shop/topics";

const DEMO = readFileSync(new URL("../../../demo/shop.toml", import.meta.url), "utf-8");

function product(category: string, name: string): Product {
  return { id: name, name, category, description: "", variants: [] };
}

describe("shelves", () => {
  test("stand in the order of packing, and new ones follow by name", () => {
    const found = shelves([
      product("Човни", "Каяк"),
      product("Кухня", "Термос"),
      product("Альпінізм", "Льодоруб"),
      product("Намети", "Карпати 2"),
      product("Кухня", "Газ"),
    ]);
    expect(found.map((shelf) => shelf.category)).toEqual(["Намети", "Кухня", "Альпінізм", "Човни"]);
    expect(found[1]?.products.map((one) => one.name)).toEqual(["Термос", "Газ"]);
  });

  test("have different anchors", () => {
    const anchors = shelves([product("Намети", "а"), product("Кухня", "б")]).map((s) => s.anchor);
    expect(new Set(anchors).size).toBe(2);
  });
});

test.each([
  ["2026-06-21T02:00:00Z", "dawn"], // 5:00 in Kyiv in summer
  ["2026-12-21T03:00:00Z", "dawn"], // 5:00 in winter
  ["2026-06-21T06:00:00Z", "day"],
  ["2026-06-21T14:00:00Z", "dusk"],
  ["2026-06-21T18:00:00Z", "night"],
  ["2026-06-20T21:00:00Z", "night"], // midnight
] as const)("at %s there is %s over Kyiv", (moment, sky) => {
  expect(skyAt(new Date(moment), "Europe/Kyiv")).toBe(sky);
});

test("an article falls into headings, paragraphs and lists", () => {
  const text = "Везе Нова Пошта.\n\n## Скільки коштує\nВід ваги.\nВід міста.\n\n- раз\n- два\n";
  expect(blocks(text)).toEqual([
    { kind: "text", text: "Везе Нова Пошта." },
    { kind: "heading", text: "Скільки коштує" },
    { kind: "text", text: "Від ваги.\nВід міста." },
    { kind: "list", items: ["раз", "два"] },
  ]);
});

test("only the shop's own topics have pages", () => {
  expect(Object.keys(TOPICS).every(isTopic)).toBe(true);
  expect(isTopic("constructor")).toBe(false);
});

test("everything in the demo has a drawing of its own", () => {
  const [, ...goods] = DEMO.split("[[products]]");
  const names = goods.map((product) => /^name = "(.+)"$/m.exec(product)?.[1] ?? "");
  expect(names.length).toBeGreaterThan(20);
  const unknown = shapeOf("щось невідоме");
  expect(names.filter((name) => shapeOf(name) === unknown)).toEqual([]);
});

test("a drawing takes the colour of the variant", () => {
  expect(tintOf({ Колір: "синій" })).toBe("blue");
  expect(tintOf({ Колір: "малиновий" })).toBeUndefined();
  expect(tintOf({})).toBeUndefined();
});
