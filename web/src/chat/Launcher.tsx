import type { Ref } from "react";

import styles from "@/chat/chat.module.css";

type Props = {
  ref: Ref<HTMLButtonElement>;
  isOpen: boolean;
  unread: number;
  onOpen: () => void;
};

export function Launcher({ ref, isOpen, unread, onOpen }: Props) {
  return (
    <button
      ref={ref}
      type="button"
      className={styles.launcher}
      aria-expanded={isOpen}
      aria-haspopup="dialog"
      hidden={isOpen}
      onClick={onOpen}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M4 5h16v11H11l-5 4v-4H4z" />
      </svg>
      <span className={styles.words}>Запитати помічника</span>
      {unread > 0 && (
        <span className={styles.unread}>
          {unread}
          <span className="only-for-readers"> нових повідомлень</span>
        </span>
      )}
    </button>
  );
}
