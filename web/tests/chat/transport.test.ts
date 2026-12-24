import { afterEach, expect, test, vi } from "vitest";

import { inTurn, send } from "@/chat/transport";

const message = (text: string) => ({ id: crypto.randomUUID(), text });

afterEach(() => vi.unstubAllGlobals());

test("a second message waits for the answer to the first, which brings the key", async () => {
  const sent: string[] = [];
  let answerFirst = (_: Response): void => {};
  vi.stubGlobal("fetch", (_: string, { body }: { body: string }) => {
    sent.push(JSON.parse(body).text);
    return sent.length > 1
      ? Promise.resolve(new Response(null, { status: 202 }))
      : new Promise<Response>((answer) => {
          answerFirst = answer;
        });
  });

  const first = inTurn(() => send(message("Добрий день!")));
  const second = inTurn(() => send(message("Є намети?")));
  await vi.waitFor(() => expect(sent).toEqual(["Добрий день!"]));
  await Promise.resolve();
  expect(sent).toEqual(["Добрий день!"]);

  answerFirst(new Response(null, { status: 202 }));
  expect(await Promise.all([first, second])).toEqual([null, null]);
  expect(sent).toEqual(["Добрий день!", "Є намети?"]);
});

test("what fails does not hold up what comes after it", async () => {
  const failed = inTurn(() => Promise.reject(new Error("the chat answered 503")));
  const later = inTurn(() => Promise.resolve("done"));
  await expect(failed).rejects.toThrow("503");
  expect(await later).toBe("done");
});

test.each([
  [202, null],
  [429, "too often"],
  [503, "not sent"],
])("an answer %i to a message means %s", async (status, problem) => {
  vi.stubGlobal("fetch", async () => new Response(null, { status }));
  expect(await send(message("Є намети?"))).toBe(problem);
});

test("a message without an answer counts as not sent", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  expect(await send(message("Є намети?"))).toBe("not sent");
});
