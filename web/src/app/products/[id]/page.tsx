import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache } from "react";

import styles from "@/app/products/[id]/product.module.css";
import { product, products } from "@/server/hub";
import { ProductCard } from "@/shop/ProductCard";
import { ProductChoice } from "@/shop/ProductChoice";

type Props = { params: Promise<{ id: string }> };

const productOnce = cache(product);

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const found = await productOnce((await params).id);
  return found ? { title: found.name, description: found.description.slice(0, 160) } : {};
}

export default async function Page({ params }: Props) {
  const found = await productOnce((await params).id);
  if (!found) notFound();
  const nearby = (await products()).filter(
    (other) => other.category === found.category && other.id !== found.id,
  );
  return (
    <div className={styles.page}>
      <nav aria-label="Де ви">
        <Link href="/#catalogue">Каталог</Link> / {found.category}
      </nav>
      <ProductChoice product={found} />
      {nearby.length > 0 && (
        <section className={styles.nearby} aria-labelledby="nearby-title">
          <h2 id="nearby-title">Ще {found.category.toLocaleLowerCase("uk")}</h2>
          <ul>
            {nearby.slice(0, 4).map((other) => (
              <li key={other.id}>
                <ProductCard product={other} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
