import { NextRequest } from "next/server";
import { afterAll, beforeAll, beforeEach, describe, expect, test, vi } from "vitest";

import { type LeadState, leaveLead } from "@/app/lead";
import { proxy } from "@/proxy";
import { HubError, product, products } from "@/server/hub";
import { environmentWith, json, type Stub, startStub, status } from "../stub";

const address = { current: "203.0.113.1" };
vi.mock("next/headers", () => ({
  headers: async () => new Headers({ "x-forwarded-for": address.current }),
}));

const TENT = {
  id: "1",
  name: "Намет «Карпати 2»",
  category: "Намети",
  description: "Для двох.",
  variants: [
    {
      sku: "TENT-K2-GRN",
      name: "Намет «Карпати 2» (зелений)",
      attributes: { Колір: "зелений" },
      price: "4200.00",
      currency: "UAH",
      available: 10,
    },
  ],
};

let outside: Stub;

beforeAll(async () => {
  outside = await startStub();
  Object.assign(process.env, environmentWith(outside.url));
});
afterAll(() => outside.stop());
beforeEach(() => outside.reset());

describe("the catalogue", () => {
  test("comes from the hub", async () => {
    outside.on("GET /shop/products", json([TENT]));
    expect(await products()).toEqual([TENT]);
  });

  test("with a price that is no number is not shown", async () => {
    const [variant] = TENT.variants;
    outside.on("GET /shop/products", json([{ ...TENT, variants: [{ ...variant, price: "∞" }] }]));
    await expect(products()).rejects.toThrow(HubError);
  });

  test("has no page for a product that is gone, and an error for a hub that is down", async () => {
    outside.on("GET /shop/products/1", status(404));
    expect(await product("1")).toBeNull();
    outside.on("GET /shop/products/2", status(503));
    await expect(product("2")).rejects.toThrow("/shop/products/2: the hub answered 503");
  });

  test("cannot be used to reach other addresses of the hub", async () => {
    await expect(product("../../metrics")).rejects.toThrow(HubError);
    expect(outside.asked[0]?.path).toBe("/shop/products/..%2F..%2Fmetrics");
  });
});

describe("the callback form", () => {
  const NEW: LeadState = { status: "new" };
  const WRITTEN = { name: "Ігор", phone: "067 123 45 67", message: "20 спальників" };

  function form(given: Partial<Record<string, string>> = {}): FormData {
    const filled = new FormData();
    const all = { ...WRITTEN, page: "/", website: "", ...given };
    for (const [name, value] of Object.entries(all)) filled.set(name, value ?? "");
    return filled;
  }

  beforeEach(() => {
    address.current = `203.0.113.${Math.floor(Math.random() * 1e9)}`;
  });

  test("passes the lead on with the key that n8n expects", async () => {
    outside.on("POST /webhook/lead", json({ created: true }, 201));
    expect(await leaveLead(NEW, form())).toEqual({ status: "taken", written: WRITTEN });
    const [asked] = outside.asked;
    expect(JSON.parse(asked?.body ?? "")).toEqual({ ...WRITTEN, page: "/" });
    expect(asked?.headers.authorization).toBe(`Bearer ${process.env.LEAD_FORM_TOKEN}`);
  });

  test("gives back what was written when Odoo finds that the phone is wrong", async () => {
    outside.on("POST /webhook/lead", json({ error: "…" }, 422));
    expect(await leaveLead(NEW, form())).toEqual({
      status: "wrong",
      wrongField: "phone",
      written: WRITTEN,
    });
  });

  test.each([
    ["name", { name: "  " }],
    ["phone", { phone: "12" }],
  ])("asks for the %s before it bothers anybody", async (wrongField, given) => {
    expect(await leaveLead(NEW, form(given))).toMatchObject({ status: "wrong", wrongField });
    expect(outside.asked).toEqual([]);
  });

  test("does not say «thank you» when nobody took the lead", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    outside.on("POST /webhook/lead", status(502));
    expect((await leaveLead(NEW, form())).status).toBe("failed");
    outside.on("POST /webhook/lead", (response) => response.destroy());
    expect((await leaveLead(NEW, form())).status).toBe("failed");
    expect(log).toHaveBeenCalledTimes(2);
  });

  test("lets a program that fills in every field believe that it worked", async () => {
    expect(await leaveLead(NEW, form({ website: "http://spam.example" }))).toEqual({
      status: "taken",
    });
    expect(outside.asked).toEqual([]);
  });

  test("takes five leads an hour from one address", async () => {
    outside.on("POST /webhook/lead", json({ created: true }, 201));
    const answers: string[] = [];
    for (let time = 0; time < 6; time += 1) answers.push((await leaveLead(NEW, form())).status);
    expect(answers).toEqual([...Array(5).fill("taken"), "too often"]);
  });
});

test("every page has a policy with a number of its own", () => {
  const policyOf = () => proxy(new NextRequest("http://shop.example/")).headers;
  const policy = policyOf().get("content-security-policy") ?? "";
  const nonce = /'nonce-([^']+)'/.exec(policy)?.[1];
  expect(nonce?.length).toBeGreaterThan(20);
  expect(policy).toContain("default-src 'none'");
  expect(policy).toContain("frame-ancestors 'none'");
  expect(policy).not.toContain("unsafe");
  expect(policyOf().get("content-security-policy")).not.toBe(policy);
  // The framework puts the number on its scripts, and finds it in the headers of the request.
  expect(policyOf().get("x-middleware-request-content-security-policy")).toContain("'nonce-");
});
