"use client";

import styles from "@/app/message.module.css";

export default function Problem({ retry }: { retry: () => void }) {
  return (
    <div className={styles.message}>
      <h1>Магазин зараз не відповідає</h1>
      <p>Спробуйте, будь ласка, за хвилину.</p>
      <button type="button" className="button" onClick={retry}>
        Спробувати ще раз
      </button>
    </div>
  );
}
