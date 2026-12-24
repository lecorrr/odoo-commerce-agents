import Link from "next/link";

import type { Product } from "@/server/hub";
import styles from "@/shop/card.module.css";
import { Drawing } from "@/shop/Drawing";
import { choiceOf, priceOf, stockOf } from "@/shop/format";

export function ProductCard({ product }: { product: Product }) {
  const [first] = product.variants;
  const stock = stockOf(product.variants);
  const choices = product.variants.map((variant) => choiceOf(variant, product));
  return (
    <Link href={`/products/${product.id}`} className={styles.card}>
      {first && <Drawing variant={first} />}
      <h3>{product.name}</h3>
      {choices.length > 1 && <p className={styles.choices}>{choices.join(" / ")}</p>}
      <p className={styles.price}>{priceOf(product)}</p>
      <p className={styles.stock} data-level={stock.level}>
        {stock.words}
      </p>
    </Link>
  );
}
