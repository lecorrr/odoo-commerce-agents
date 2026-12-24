import Link from "next/link";

import styles from "@/app/message.module.css";

export default function NotFound() {
  return (
    <div className={styles.message}>
      <h1>Стежка тут закінчується</h1>
      <p>Такої сторінки немає. Можливо, товар уже не продається.</p>
      <Link href="/#catalogue" className="button">
        До каталогу
      </Link>
    </div>
  );
}
