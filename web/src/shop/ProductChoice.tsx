"use client";

import { useState } from "react";

import { AskButton } from "@/chat/AskButton";
import type { Product } from "@/server/hub";
import styles from "@/shop/choice.module.css";
import { Drawing } from "@/shop/Drawing";
import { choiceOf, money, stockOf } from "@/shop/format";

/** One product with its variants. The order itself is made in the chat. */
export function ProductChoice({ product }: { product: Product }) {
  const [sku, setSku] = useState(product.variants[0]?.sku);
  const chosen = product.variants.find((variant) => variant.sku === sku);
  if (!chosen) return null;
  const stock = stockOf([chosen]);
  return (
    <div className={styles.product}>
      <div className={styles.picture}>
        <Drawing variant={chosen} />
      </div>
      <div>
        <h1>{product.name}</h1>
        <p className={styles.description}>{product.description}</p>
        {product.variants.length > 1 && (
          <fieldset className={styles.variants}>
            <legend>Варіант</legend>
            {product.variants.map((variant) => (
              <label key={variant.sku}>
                <input
                  type="radio"
                  name="variant"
                  value={variant.sku}
                  checked={variant.sku === sku}
                  onChange={() => setSku(variant.sku)}
                />
                <span>{choiceOf(variant, product)}</span>
              </label>
            ))}
          </fieldset>
        )}
        <p className={styles.price}>{money(chosen.price, chosen.currency)}</p>
        <p className={styles.stock} data-level={stock.level}>
          {stock.words}
        </p>
        <p className={styles.actions}>
          {stock.level !== "none" && (
            <AskButton
              className="button"
              words={`Хочу замовити: ${chosen.name}, артикул ${chosen.sku}, 1 шт.`}
            >
              Замовити в чаті
            </AskButton>
          )}
          <AskButton className="button quiet" words={`${chosen.name}: `}>
            Спитати про товар
          </AskButton>
        </p>
        <dl className={styles.facts}>
          {Object.entries(chosen.attributes).map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
          <div>
            <dt>Артикул</dt>
            <dd>{chosen.sku}</dd>
          </div>
        </dl>
      </div>
    </div>
  );
}
