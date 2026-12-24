export type Block =
  | { readonly kind: "heading"; readonly text: string }
  | { readonly kind: "text"; readonly text: string }
  | { readonly kind: "list"; readonly items: readonly string[] };

/** An article of the shop. It has headings, paragraphs and lists, and no other marks. */
export function blocks(text: string): Block[] {
  const parts = text.split(/\n\s*\n|\n(?=## )|(?<=^## .*)\n/m).map((part) => part.trim());
  return parts.filter(Boolean).map((part): Block => {
    if (part.startsWith("## ")) return { kind: "heading", text: part.slice(3) };
    const lines = part.split("\n");
    if (lines.every((line) => /^[-*•] /.test(line))) {
      return { kind: "list", items: lines.map((line) => line.slice(2)) };
    }
    return { kind: "text", text: part };
  });
}
