import type { Variant } from "@/server/hub";
import styles from "@/shop/drawing.module.css";
import { shapeOf, tintOf } from "@/shop/shapes";

/** Of a product in the colour of a variant. The name stands beside it, so readers skip it. */
export function Drawing({ variant }: { variant: Variant }) {
  const shape = shapeOf(variant.name);
  return (
    <svg
      className={styles.drawing}
      data-tint={tintOf(variant.attributes) ?? shape.tint}
      viewBox="0 0 160 120"
      aria-hidden="true"
    >
      <path d="M0 104h160" stroke="var(--line-dark)" />
      {shape.drawing}
    </svg>
  );
}
