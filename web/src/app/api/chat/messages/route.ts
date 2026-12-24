import { type NextRequest, NextResponse } from "next/server";
import { z } from "zod";

import { type ChatView, NewMessage } from "@/chat/contract";
import { readJson } from "@/server/body";
import { askHub, HubError } from "@/server/hub";
import { forget, isFromOurPage, onBehalfOf, remember, tokenOf } from "@/server/visitor";

const NOTHING_YET: ChatView = { messages: [], answering: false, with_person: false };
const NO_STORE = { "cache-control": "no-store" };
const Session = z.object({ token: z.string().min(1) });

/** What was said after a message. It takes a moment, and the stream goes on from there. */
export async function GET(request: NextRequest): Promise<NextResponse> {
  const token = tokenOf(request);
  if (!token) return NextResponse.json(NOTHING_YET, { headers: NO_STORE });
  const after = request.nextUrl.searchParams.get("after") ?? "0";
  if (!/^\d{1,15}$/.test(after)) return problem(422);
  return orUnavailable(async () => {
    const answer = await askHub(`/chat/messages?after=${after}`, {
      headers: { authorization: `Bearer ${token}`, ...onBehalfOf(request.headers) },
    });
    if (answer.status === 401) {
      const response = NextResponse.json(NOTHING_YET, { headers: NO_STORE });
      forget(response, request);
      return response;
    }
    return answer.ok
      ? NextResponse.json(await answer.json(), { headers: NO_STORE })
      : problem(answer.status, answer);
  });
}

/** The first message begins the conversation: nothing is stored for those who only look. */
export async function POST(request: NextRequest): Promise<NextResponse> {
  if (!isFromOurPage(request.headers)) return problem(403);
  const message = NewMessage.safeParse(await readJson(request));
  if (!message.success) return problem(422);
  return orUnavailable(async () => {
    const token = tokenOf(request);
    const answer = token ? await send(request, token, message.data) : null;
    if (answer && answer.status !== 401) {
      return answer.ok ? new NextResponse(null, { status: 202 }) : problem(answer.status, answer);
    }
    return inNewSession(request, message.data);
  });
}

async function inNewSession(request: NextRequest, message: NewMessage): Promise<NextResponse> {
  const session = await askHub("/chat/sessions", {
    method: "POST",
    headers: onBehalfOf(request.headers),
  });
  if (!session.ok) return problem(session.status, session);
  const { token } = Session.parse(await session.json());
  const answer = await send(request, token, message);
  if (!answer.ok) return problem(answer.status, answer);
  const response = new NextResponse(null, { status: 202 });
  remember(response, request, token);
  return response;
}

function send(request: NextRequest, token: string, message: NewMessage): Promise<Response> {
  return askHub("/chat/messages", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      authorization: `Bearer ${token}`,
      ...onBehalfOf(request.headers),
    },
    body: JSON.stringify(message),
  });
}

function problem(status: number, answer?: Response): NextResponse {
  const wait = answer?.headers.get("retry-after");
  return new NextResponse(null, { status, headers: wait ? { "retry-after": wait } : {} });
}

async function orUnavailable(work: () => Promise<NextResponse>): Promise<NextResponse> {
  try {
    return await work();
  } catch (error) {
    if (!(error instanceof HubError)) throw error;
    console.error("chat:", error.message, error.cause ?? "");
    return problem(503);
  }
}
