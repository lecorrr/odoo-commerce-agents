import { NextRequest } from "next/server";
import { afterAll, beforeAll, beforeEach, describe, expect, test, vi } from "vitest";
import { GET, POST } from "@/app/api/chat/messages/route";
import { DELETE } from "@/app/api/chat/route";
import { GET as follow } from "@/app/api/chat/stream/route";
import { environmentWith, json, type Stub, startStub, status } from "../stub";

const PAGE = "http://shop.example";
const MESSAGE = { id: "0f5ae1a4-93c9-4b8c-a1a7-3d8a4bb0d8a1", text: "Є намети?" };
const VIEW = {
  messages: [
    {
      id: "1",
      seq: 5,
      author: "assistant",
      text: "Так!",
      buttons: [],
      created_at: "2026-12-24T09:00:00Z",
    },
  ],
  answering: false,
  with_person: false,
};

let hub: Stub;

beforeAll(async () => {
  hub = await startStub();
  Object.assign(process.env, environmentWith(hub.url));
});
afterAll(() => hub.stop());
beforeEach(() => {
  hub.reset();
  hub.on("POST /chat/sessions", json({ token: "new-token" }, 201));
  hub.on("POST /chat/messages", status(202));
  hub.on("GET /chat/messages", json(VIEW));
});

type Given = { token?: string; headers?: Record<string, string>; signal?: AbortSignal };

function ask(path: string, { token, headers, signal }: Given = {}): NextRequest {
  return new NextRequest(PAGE + path, {
    headers: { ...(token ? { cookie: `chat=${token}` } : {}), ...headers },
    ...(signal ? { signal } : {}),
  });
}

function say(body: unknown, { token, headers }: Given = {}): NextRequest {
  return new NextRequest(`${PAGE}/api/chat/messages`, {
    method: "POST",
    body: JSON.stringify(body),
    headers: {
      host: "shop.example",
      origin: PAGE,
      "content-type": "application/json",
      ...(token ? { cookie: `chat=${token}` } : {}),
      ...headers,
    },
  });
}

const paths = () => hub.asked.map((asked) => `${asked.method} ${asked.path}`);

describe("the first message", () => {
  test("begins a conversation, whose key no script can read", async () => {
    const answer = await POST(say(MESSAGE, { headers: { "x-forwarded-for": "203.0.113.7" } }));

    expect(answer.status).toBe(202);
    expect(paths()).toEqual(["POST /chat/sessions", "POST /chat/messages"]);
    const [session, message] = hub.asked;
    expect(message?.headers.authorization).toBe("Bearer new-token");
    expect(JSON.parse(message?.body ?? "")).toEqual(MESSAGE);
    // The hub counts messages by address, so it has to see the visitor's.
    expect(session?.headers["x-forwarded-for"]).toBe("203.0.113.7");
    expect(message?.headers["x-forwarded-for"]).toBe("203.0.113.7");
    expect(answer.headers.get("set-cookie")).toMatch(
      /^chat=new-token; Path=\/api\/chat; .*Max-Age=2592000; HttpOnly; SameSite=lax$/,
    );
  });

  test("gets a key for safe connections only, where the shop has one", async () => {
    const answer = await POST(say(MESSAGE, { headers: { "x-forwarded-proto": "https" } }));
    expect(answer.headers.get("set-cookie")).toContain("; Secure;");
  });

  test("leaves no key behind when the hub did not take it", async () => {
    hub.on("POST /chat/messages", status(503));
    const answer = await POST(say(MESSAGE));
    expect(answer.status).toBe(503);
    expect(answer.headers.has("set-cookie")).toBe(false);
  });
});

describe("a later message", () => {
  test("goes on in the same conversation", async () => {
    const answer = await POST(say({ ...MESSAGE, action: "confirm:1" }, { token: "known" }));
    expect(answer.status).toBe(202);
    expect(paths()).toEqual(["POST /chat/messages"]);
    expect(hub.asked[0]?.headers.authorization).toBe("Bearer known");
    expect(JSON.parse(hub.asked[0]?.body ?? "").action).toBe("confirm:1");
    expect(answer.headers.has("set-cookie")).toBe(false);
  });

  test("begins a new conversation when the hub has forgotten the old one", async () => {
    hub.on("POST /chat/messages", (response, asked) =>
      response.writeHead(asked.headers.authorization === "Bearer new-token" ? 202 : 401).end(),
    );
    const answer = await POST(say(MESSAGE, { token: "old" }));
    expect(answer.status).toBe(202);
    expect(answer.headers.get("set-cookie")).toMatch(/^chat=new-token;/);
    expect(paths()).toEqual(["POST /chat/messages", "POST /chat/sessions", "POST /chat/messages"]);
  });

  test("that is one too many says how long to wait", async () => {
    hub.on("POST /chat/messages", status(429, { "retry-after": "17" }));
    const answer = await POST(say(MESSAGE, { token: "known" }));
    expect(answer.status).toBe(429);
    expect(answer.headers.get("retry-after")).toBe("17");
  });
});

describe("a message is refused", () => {
  test.each([
    ["another site", { origin: "http://evil.example" }],
    ["a page without an address", { origin: "null" }],
  ])("from %s", async (_, headers) => {
    const answer = await POST(say(MESSAGE, { token: "known", headers }));
    expect(answer.status).toBe(403);
    expect(hub.asked).toEqual([]);
  });

  test("when nothing says where it is from", async () => {
    const request = say(MESSAGE);
    request.headers.delete("origin");
    expect((await POST(request)).status).toBe(403);
  });

  test.each([
    ["without words", { ...MESSAGE, text: "   " }],
    ["with too many words", { ...MESSAGE, text: "я".repeat(2001) }],
    ["without an id", { text: "Є намети?" }],
    ["with something unknown in it", { ...MESSAGE, author: "operator" }],
  ])("%s", async (_, body) => {
    expect((await POST(say(body))).status).toBe(422);
    expect(hub.asked).toEqual([]);
  });
});

describe("a look at the conversation", () => {
  test("shows a new visitor nothing, and the hub is not asked", async () => {
    const answer = await GET(ask("/api/chat/messages"));
    expect(await answer.json()).toEqual({ messages: [], answering: false, with_person: false });
    expect(hub.asked).toEqual([]);
  });

  test("brings what came after the last seen message, and nobody may keep a copy", async () => {
    const answer = await GET(ask("/api/chat/messages?after=4", { token: "known" }));
    expect(await answer.json()).toEqual(VIEW);
    expect(answer.headers.get("cache-control")).toBe("no-store");
    expect(paths()).toEqual(["GET /chat/messages?after=4"]);
  });

  test("with a key that the hub does not know shows nothing and drops the key", async () => {
    hub.on("GET /chat/messages", status(401));
    const answer = await GET(ask("/api/chat/messages", { token: "old" }));
    expect((await answer.json()).messages).toEqual([]);
    expect(answer.headers.get("set-cookie")).toMatch(/^chat=; Path=\/api\/chat;.*Max-Age=0/);
  });

  test("cannot carry anything but a number to the hub", async () => {
    const answer = await GET(ask("/api/chat/messages?after=1%26x=2", { token: "known" }));
    expect(answer.status).toBe(422);
    expect(hub.asked).toEqual([]);
  });

  test("says so when the hub does not answer, and the log knows why", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    hub.on("GET /chat/messages", (response) => response.destroy());
    const answer = await GET(ask("/api/chat/messages", { token: "known" }));
    expect(answer.status).toBe(503);
    expect(log.mock.calls[0]?.[1]).toContain("/chat/messages: no answer from the hub");
  });
});

describe("the stream", () => {
  test("passes each event on as it comes, and ends when the visitor leaves", async () => {
    const isLeft = new Promise<void>((left) => {
      hub.on("GET /chat/stream", (response) => {
        response.writeHead(200, { "content-type": "text/event-stream" });
        response.write("event: chat\nid: 5\ndata: {}\n\n");
        response.on("close", left);
      });
    });
    const visitor = new AbortController();
    const answer = await follow(
      ask("/api/chat/stream?after=4", { token: "known", signal: visitor.signal }),
    );

    expect(answer.headers.get("content-type")).toContain("text/event-stream");
    expect(answer.headers.get("cache-control")).toContain("no-transform");
    const reader = answer.body?.getReader();
    const first = await reader?.read();
    expect(new TextDecoder().decode(first?.value)).toBe("event: chat\nid: 5\ndata: {}\n\n");
    expect(paths()).toEqual(["GET /chat/stream?after=4"]);

    visitor.abort();
    await isLeft;
  });

  test("goes on where the browser lost it", async () => {
    hub.on("GET /chat/stream", (response) => response.writeHead(200).end());
    await follow(
      ask("/api/chat/stream?after=4", { token: "known", headers: { "last-event-id": "9" } }),
    );
    expect(paths()).toEqual(["GET /chat/stream?after=9"]);
  });

  test("tells a browser without a conversation not to ask again", async () => {
    expect((await follow(ask("/api/chat/stream"))).status).toBe(204);
    hub.on("GET /chat/stream", status(401));
    expect((await follow(ask("/api/chat/stream", { token: "old" }))).status).toBe(204);
  });

  test("passes on that there are too many of them", async () => {
    hub.on("GET /chat/stream", status(429));
    expect((await follow(ask("/api/chat/stream", { token: "known" }))).status).toBe(429);
  });
});

describe("forgetting the conversation", () => {
  const forget = (origin: string) =>
    DELETE(
      new NextRequest(`${PAGE}/api/chat`, {
        method: "DELETE",
        headers: { host: "shop.example", origin, cookie: "chat=known" },
      }),
    );

  test("takes the key out of the browser", async () => {
    const answer = await forget(PAGE);
    expect(answer.status).toBe(204);
    expect(answer.headers.get("set-cookie")).toMatch(/^chat=; Path=\/api\/chat;.*Max-Age=0/);
  });

  test("cannot be done by another site", async () => {
    expect((await forget("http://evil.example")).status).toBe(403);
  });
});
