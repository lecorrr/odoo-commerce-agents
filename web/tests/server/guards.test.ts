import { describe, expect, test } from "vitest";

import { readJson } from "@/server/body";
import { Limit } from "@/server/limits";
import { readSettings } from "@/server/settings";

const GOOD = {
  SHOP_NAME: "Небокрай",
  TIME_ZONE: "Europe/Kyiv",
  HUB_URL: "http://api:8060",
  LEAD_URL: "http://n8n:5678/webhook/lead",
  LEAD_FORM_TOKEN: "t".repeat(32),
  SANDBOX: "yes",
};

describe("settings", () => {
  test("that are complete are taken", () => {
    expect(readSettings({ ...GOOD, PATH: "/bin" })).toEqual(GOOD);
    expect(readSettings({ ...GOOD, SANDBOX: undefined }).SANDBOX).toBe("");
  });

  test.each([
    ["SHOP_NAME", ""],
    ["TIME_ZONE", "Kyiv"],
    ["HUB_URL", "api:8060/"],
    ["LEAD_URL", undefined],
    ["LEAD_FORM_TOKEN", "too-short"],
  ])("stop the start when %s is %j, and the message names it", (name, value) => {
    expect(() => readSettings({ ...GOOD, [name]: value })).toThrow(new RegExp(`start\\. ${name}:`));
  });

  test("keep a secret out of the message", () => {
    expect(() => readSettings({ ...GOOD, LEAD_FORM_TOKEN: "sesame" })).toThrow(
      expect.objectContaining({ message: expect.not.stringContaining("sesame") }),
    );
  });
});

describe("a limit", () => {
  test("lets so many through and then waits", () => {
    let now = 0;
    const limit = new Limit(2, 60, () => now);
    expect([limit.allows("a"), limit.allows("a"), limit.allows("a")]).toEqual([true, true, false]);
    expect(limit.allows("b")).toBe(true);
    now = 59_999;
    expect(limit.allows("a")).toBe(false);
    now = 60_000;
    expect(limit.allows("a")).toBe(true);
  });
});

describe("a body", () => {
  function post(body: string, type = "application/json"): Request {
    return new Request("http://web/", { method: "POST", body, headers: { "content-type": type } });
  }

  test("in JSON is read", async () => {
    expect(await readJson(post('{"text":"Привіт"}'))).toEqual({ text: "Привіт" });
  });

  test.each([
    ["not JSON", post("text=1")],
    ["of another type", post("{}", "text/plain")],
    ["too long", post(JSON.stringify("x".repeat(16_384)))],
    ["missing", new Request("http://web/")],
  ])("that is %s is not", async (_, request) => {
    expect(await readJson(request)).toBeUndefined();
  });
});
