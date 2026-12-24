import { expect, test } from "vitest";

import { pieces } from "@/chat/links";

test("a message without addresses is one piece", () => {
  expect(pieces("Намет «Карпати 2» є.")).toEqual([{ text: "Намет «Карпати 2» є.", address: null }]);
});

test("an address becomes a link and the words around it stay", () => {
  expect(pieces("Дивіться https://nebokrai.example/products/12. Підходить?")).toEqual([
    { text: "Дивіться ", address: null },
    { text: "nebokrai.example/products/12", address: "https://nebokrai.example/products/12" },
    { text: ". Підходить?", address: null },
  ]);
});

test.each([
  ["(https://a.example/x)", "https://a.example/x"],
  ["«https://a.example/x»", "https://a.example/x"],
  ["https://a.example/x, https://b.example", "https://a.example/x"],
  ["https://a.example/x?q=1&z=2!", "https://a.example/x?q=1&z=2"],
])("the punctuation around an address is not a part of it: %s", (text, address) => {
  expect(pieces(text).find((piece) => piece.address)?.address).toBe(address);
});

test.each([
  "javascript:alert(1)",
  "data:text/html,x",
  "//a.example",
  "https://",
  "ftp://a.example",
])("nothing but a web address becomes a link: %s", (text) => {
  expect(pieces(text).every((piece) => piece.address === null)).toBe(true);
});
