import type { Product } from "@/server/hub";

/** In the order in which people pack. A category that is not here comes after these. */
const ORDER = ["Намети", "Рюкзаки", "Спальники", "Килимки", "Кухня", "Світло й заряд", "Аксесуари"];

export type Shelf = {
  readonly category: string;
  readonly anchor: string;
  readonly products: readonly Product[];
};

export function shelves(products: readonly Product[]): Shelf[] {
  const place = (category: string) => {
    const known = ORDER.indexOf(category);
    return known < 0 ? ORDER.length : known;
  };
  const categories = [...new Set(products.map((product) => product.category))].sort(
    (a, b) => place(a) - place(b) || a.localeCompare(b, "uk"),
  );
  return categories.map((category, index) => ({
    category,
    anchor: `shelf-${index + 1}`,
    products: products.filter((product) => product.category === category),
  }));
}
