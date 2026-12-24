import { describe, expect, test } from "vitest";

import type { Product, Variant } from "@/server/hub";
import { choiceOf, money, priceOf, stockOf } from "@/shop/format";

function variant(given: Partial<Variant> = {}): Variant {
  return {
    sku: "TENT-K2-GRN",
    name: "Намет «Карпати 2» (зелений)",
    attributes: {},
    price: "4200.00",
    currency: "UAH",
    available: 10,
    ...given,
  };
}

function product(...variants: Variant[]): Product {
  return { id: "1", name: "Намет «Карпати 2»", category: "Намети", description: "", variants };
}

test.each([
  ["95.00", "95\u00a0грн"],
  ["4200.00", "4\u00a0200\u00a0грн"],
  ["1234567.50", "1\u00a0234\u00a0567,50\u00a0грн"],
  ["0.05", "0,05\u00a0грн"],
  ["12", "12\u00a0грн"],
])("%s is written as %s", (amount, written) => {
  expect(money(amount, "UAH")).toBe(written);
});

test("money in another currency keeps its code", () => {
  expect(money("10.00", "EUR")).toBe("10\u00a0EUR");
});

test("a product with several prices shows the lowest, compared as numbers", () => {
  const several = product(variant({ price: "10000.00" }), variant({ price: "9500.00" }));
  expect(priceOf(several)).toBe("від 9\u00a0500\u00a0грн");
  expect(priceOf(product(variant(), variant()))).toBe("4\u00a0200\u00a0грн");
});

describe("stock", () => {
  test.each([
    [[6], "enough", "Є в наявності"],
    [[5], "few", "Лишилося 5"],
    [[1, 2], "few", "Лишилося 3"],
    [[0, 0], "none", "Немає в наявності"],
    [[-2, 3], "few", "Лишилося 3"], // sold twice: what is missing is not taken from the others
    [[null, 0], "enough", "Є в наявності"], // nobody counts it
  ])("%j is %s", (available, level, words) => {
    const variants = available.map((count) => variant({ available: count }));
    expect(stockOf(variants)).toEqual({ level, words });
  });
});

test("a variant is called by what makes it different", () => {
  const green = variant({ attributes: { Колір: "зелений", Вага: "2,4 кг" } });
  const orange = variant({ attributes: { Колір: "помаранчевий", Вага: "2,4 кг" } });
  expect(choiceOf(green, product(green, orange))).toBe("зелений");
  expect(choiceOf(green, product(green))).toBe(green.name);
});
