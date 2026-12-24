import { type NextRequest, NextResponse } from "next/server";

import { forget, isFromOurPage } from "@/server/visitor";

/** On a borrowed phone: this browser loses the key to the conversation. */
export async function DELETE(request: NextRequest): Promise<NextResponse> {
  if (!isFromOurPage(request.headers)) return new NextResponse(null, { status: 403 });
  const response = new NextResponse(null, { status: 204 });
  forget(response, request);
  return response;
}
