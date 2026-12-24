import type { Product, Variant } from "@/server/hub";

/** «4200.00» becomes «4 200 грн», and kopecks show only when there are some. */
export function money(amount: string, currency: string): string {
  const [whole = "0", part = ""] = amount.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+$)/g, "\u00a0");
  const kopecks = part.replace(/0+$/, "") ? `,${part.padEnd(2, "0")}` : "";
  return `${grouped}${kopecks}\u00a0${currency === "UAH" ? "грн" : currency}`;
}

/** Of a product with several prices, the lowest one. */
export function priceOf(product: Product): string {
  const [first, ...others] = [...product.variants].sort(
    (a, b) => Number(a.price) - Number(b.price),
  );
  if (!first) return "";
  const from = others.some((variant) => variant.price !== first.price) ? "від " : "";
  return from + money(first.price, first.currency);
}

const FEW = 5;

export type Stock = { readonly level: "enough" | "few" | "none"; readonly words: string };

export function stockOf(variants: readonly Variant[]): Stock {
  const left = variants.map((variant) => variant.available);
  // The back office of some shops does not count this product: it is there whenever it is asked for.
  if (left.includes(null)) return { level: "enough", words: "Є в наявності" };
  const total = left.reduce<number>((sum, count) => sum + Math.max(count ?? 0, 0), 0);
  if (total === 0) return { level: "none", words: "Немає в наявності" };
  if (total <= FEW) return { level: "few", words: `Лишилося ${total}` };
  return { level: "enough", words: "Є в наявності" };
}

/** What makes this variant different from the others: «зелений», «до 185 см». */
export function choiceOf(variant: Variant, product: Product): string {
  const own = Object.entries(variant.attributes).filter(([name, value]) =>
    product.variants.some((other) => other.attributes[name] !== value),
  );
  return own.map(([, value]) => value).join(", ") || variant.name;
}
