import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";

export type Asked = {
  readonly method: string;
  readonly path: string;
  readonly headers: IncomingMessage["headers"];
  readonly body: string;
};
export type Answer = (response: ServerResponse, asked: Asked) => void;

/** Something the website talks to, over real HTTP. What a test does not expect answers 500. */
export async function startStub() {
  const asked: Asked[] = [];
  const answers = new Map<string, Answer>();
  const server = createServer(async (request, response) => {
    let body = "";
    for await (const piece of request) body += piece;
    const one = {
      method: request.method ?? "",
      path: request.url ?? "",
      headers: request.headers,
      body,
    };
    asked.push(one);
    const answer = answers.get(`${one.method} ${one.path.split("?")[0]}`);
    if (answer) answer(response, one);
    else response.writeHead(500).end();
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    asked,
    on: (route: string, answer: Answer) => answers.set(route, answer),
    reset: () => {
      asked.length = 0;
      answers.clear();
    },
    stop: () => {
      server.closeAllConnections();
      server.close();
    },
  };
}

export type Stub = Awaited<ReturnType<typeof startStub>>;

export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Answer {
  return (response) =>
    response
      .writeHead(status, { "content-type": "application/json", ...headers })
      .end(JSON.stringify(body));
}

export function status(code: number, headers: Record<string, string> = {}): Answer {
  return (response) => response.writeHead(code, headers).end();
}

/** What the website needs to start, with the stub in the place of everything around it. */
export function environmentWith(url: string): Record<string, string> {
  return {
    SHOP_NAME: "Небокрай",
    TIME_ZONE: "Europe/Kyiv",
    HUB_URL: url,
    LEAD_URL: `${url}/webhook/lead`,
    LEAD_FORM_TOKEN: "lead-token-".repeat(4),
    SANDBOX: "yes",
  };
}
