import type { NextRequest, NextResponse } from "next/server";

const COOKIE = "chat";
const REMEMBERED_SECONDS = 30 * 24 * 60 * 60;

/** The key to the visitor's own conversation. Scripts of the page cannot read it. */
export function tokenOf(request: NextRequest): string | undefined {
  return request.cookies.get(COOKIE)?.value;
}

export function remember(response: NextResponse, request: NextRequest, token: string): void {
  response.cookies.set(COOKIE, token, { ...cookieFor(request), maxAge: REMEMBERED_SECONDS });
}

export function forget(response: NextResponse, request: NextRequest): void {
  response.cookies.set(COOKIE, "", { ...cookieFor(request), maxAge: 0 });
}

function cookieFor(request: NextRequest) {
  const isSecure = request.headers.get("x-forwarded-proto")?.split(",")[0] === "https";
  return { httpOnly: true, sameSite: "lax", secure: isSecure, path: "/api/chat" } as const;
}

/** Another site can make a browser send this request, but cannot make it lie about where from. */
export function isFromOurPage(headers: Headers): boolean {
  const origin = headers.get("origin");
  const host = headers.get("x-forwarded-host") ?? headers.get("host");
  return origin !== null && URL.canParse(origin) && new URL(origin).host === host;
}

/** The hub counts messages per address, so it has to hear the visitor's and not ours. */
export function onBehalfOf(headers: Headers): Record<string, string> {
  const address = headers.get("x-forwarded-for");
  return address ? { "x-forwarded-for": address } : {};
}
