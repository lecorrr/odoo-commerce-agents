import "@fontsource-variable/geologica/shrp.css";
import "@/app/globals.css";

import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import type { ReactNode } from "react";

import styles from "@/app/layout.module.css";
import { ChatProvider } from "@/chat/ChatProvider";
import { settings } from "@/server/settings";
import { TOPICS } from "@/shop/topics";

export async function generateMetadata(): Promise<Metadata> {
  await connection();
  const { SHOP_NAME, SANDBOX } = settings();
  return {
    title: { default: `${SHOP_NAME}: спорядження для походів`, template: `%s | ${SHOP_NAME}` },
    description:
      "Намети, рюкзаки, спальники й кухня для походу. Помічник у чаті підкаже, що взяти.",
    ...(SANDBOX ? { robots: { index: false, follow: false } } : {}),
  };
}

export default async function Layout({ children }: { children: ReactNode }) {
  await connection(); // the settings come from the container and not from the build
  const { SHOP_NAME, SANDBOX } = settings();
  return (
    <html lang="uk">
      <body>
        <a className={styles.skip} href="#content">
          До змісту
        </a>
        <ChatProvider>
          <header className={styles.header}>
            <Link href="/" className={styles.logo}>
              <span className="blaze" aria-hidden="true" />
              {SHOP_NAME}
            </Link>
            <nav aria-label="Головне">
              <Link href="/#catalogue">Каталог</Link>
              <Link href="/info/delivery">Доставка</Link>
              <Link href="/info/payment">Оплата</Link>
              <Link href="/info/choosing">Як вибрати</Link>
            </nav>
          </header>
          <main id="content">{children}</main>
          <footer className={styles.footer}>
            <nav aria-label="Правила магазину">
              {Object.entries(TOPICS).map(([topic, title]) => (
                <Link key={topic} href={`/info/${topic}`}>
                  {title}
                </Link>
              ))}
            </nav>
            {SANDBOX && (
              <p>
                Це демонстрація. Магазину «{SHOP_NAME}», його товарів і цін не існує, замовлення
                нікуди не їдуть.
              </p>
            )}
          </footer>
        </ChatProvider>
      </body>
    </html>
  );
}
