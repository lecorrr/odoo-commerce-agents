const LONGEST_BODY = 16_384;

/** The JSON of a small request. `undefined` when it is not JSON, or longer than any of ours. */
export async function readJson(request: Request): Promise<unknown> {
  if (!request.headers.get("content-type")?.startsWith("application/json")) return undefined;
  if (!request.body) return undefined;
  const pieces: Uint8Array[] = [];
  let length = 0;
  for await (const piece of request.body) {
    length += piece.byteLength;
    if (length > LONGEST_BODY) return undefined;
    pieces.push(piece);
  }
  try {
    return JSON.parse(Buffer.concat(pieces).toString("utf-8"));
  } catch {
    return undefined;
  }
}
