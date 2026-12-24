import type { NextRequest } from "next/server";

import { askHub, HubError } from "@/server/hub";
import { stopping } from "@/server/stopping";
import { onBehalfOf, tokenOf } from "@/server/visitor";

/** 204 tells the browser's EventSource not to come back. */
const NOTHING_TO_FOLLOW = 204;

/** New messages as they come: the hub's own stream, with the visitor's key added on the way. */
export async function GET(request: NextRequest): Promise<Response> {
  const token = tokenOf(request);
  if (!token) return new Response(null, { status: NOTHING_TO_FOLLOW });
  const after = request.headers.get("last-event-id") ?? request.nextUrl.searchParams.get("after");
  const from = after && /^\d{1,15}$/.test(after) ? after : "0";
  try {
    const answer = await askHub(`/chat/stream?after=${from}`, {
      headers: { authorization: `Bearer ${token}`, ...onBehalfOf(request.headers) },
      signal: AbortSignal.any([request.signal, stopping()]),
    });
    if (answer.status === 401) return new Response(null, { status: NOTHING_TO_FOLLOW });
    if (!answer.ok) return new Response(null, { status: answer.status });
    return new Response(answer.body, {
      headers: {
        "content-type": "text/event-stream; charset=utf-8",
        // "no-transform" keeps compression away: it would hold messages back until there are enough.
        "cache-control": "no-cache, no-transform",
        "x-accel-buffering": "no",
      },
    });
  } catch (error) {
    if (!(error instanceof HubError)) throw error;
    return new Response(null, { status: 503 });
  }
}
