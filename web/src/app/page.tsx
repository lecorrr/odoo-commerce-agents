import styles from "@/app/page.module.css";
import { products } from "@/server/hub";
import { settings } from "@/server/settings";
import { shelves } from "@/shop/catalogue";
import { Horizon } from "@/shop/Horizon";
import { LeadForm } from "@/shop/LeadForm";
import { ProductCard } from "@/shop/ProductCard";
import { skyAt } from "@/shop/sky";

export default async function Page() {
  const all = shelves(await products());
  return (
    <>
      <Horizon sky={skyAt(new Date(), settings().TIME_ZONE)} />
      <nav id="catalogue" className={styles.shelves} aria-label="Каталог">
        {all.map((shelf) => (
          <a key={shelf.category} href={`#${shelf.anchor}`}>
            {shelf.category} <span>{shelf.products.length}</span>
          </a>
        ))}
      </nav>
      {all.map((shelf) => (
        <section
          key={shelf.category}
          id={shelf.anchor}
          className={styles.shelf}
          aria-labelledby={`${shelf.anchor}-title`}
        >
          <h2 id={`${shelf.anchor}-title`}>{shelf.category}</h2>
          <ul>
            {shelf.products.map((product) => (
              <li key={product.id}>
                <ProductCard product={product} />
              </li>
            ))}
          </ul>
        </section>
      ))}
      <section className={styles.lead} aria-labelledby="lead-title">
        <div>
          <h2 id="lead-title">Збираєте гурт?</h2>
          <p>
            Для клубів, шкіл і компаній від десяти однакових речей є окрема ціна. Залиште телефон, і
            менеджер подзвонить.
          </p>
        </div>
        <LeadForm />
      </section>
    </>
  );
}
