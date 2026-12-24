export type Piece = { readonly text: string; readonly address: string | null };

const LINK = /https?:\/\/[^\s<>()"'«»]+[^\s<>()"'«».,;:!?]/g;

/** A message in pieces, where an address becomes a link. Only web addresses are recognised. */
export function pieces(text: string): Piece[] {
  const found: Piece[] = [];
  let from = 0;
  for (const match of text.matchAll(LINK)) {
    if (match.index > from) found.push({ text: text.slice(from, match.index), address: null });
    if (URL.canParse(match[0])) found.push({ text: shown(match[0]), address: match[0] });
    else found.push({ text: match[0], address: null });
    from = match.index + match[0].length;
  }
  if (from < text.length) found.push({ text: text.slice(from), address: null });
  return found;
}

function shown(address: string): string {
  return address.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
}
