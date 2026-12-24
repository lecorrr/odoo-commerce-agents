import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import styles from "@/app/info/[topic]/info.module.css";
import { AskButton } from "@/chat/AskButton";
import { articles } from "@/server/hub";
import { type Block, blocks } from "@/shop/article";
import { isTopic, TOPICS } from "@/shop/topics";

type Props = { params: Promise<{ topic: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { topic } = await params;
  return isTopic(topic) ? { title: TOPICS[topic] } : {};
}

/** The same articles that the assistant answers from, so the two cannot disagree. */
export default async function Page({ params }: Props) {
  const { topic } = await params;
  if (!isTopic(topic)) notFound();
  const found = (await articles()).filter((article) => article.topic === topic);
  return (
    <div className={styles.page}>
      <nav aria-label="Теми">
        {Object.entries(TOPICS).map(([name, title]) => (
          <Link
            key={name}
            href={`/info/${name}`}
            aria-current={name === topic ? "page" : undefined}
          >
            {title}
          </Link>
        ))}
      </nav>
      <div>
        {found.length === 0 && <p>Про це ще нічого не написано. Спитайте в чаті.</p>}
        {found.map((article) => (
          <article key={article.id}>
            <h1>{article.title}</h1>
            {blocks(article.text).map((block, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: an article does not change on a page
              <Part key={index} block={block} />
            ))}
          </article>
        ))}
        <AskButton className="button quiet">Не знайшли відповіді? Спитайте</AskButton>
      </div>
    </div>
  );
}

function Part({ block }: { block: Block }) {
  if (block.kind === "heading") return <h2>{block.text}</h2>;
  if (block.kind === "text") return <p>{block.text}</p>;
  return (
    <ul>
      {block.items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  );
}
