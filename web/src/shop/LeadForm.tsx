"use client";

import { usePathname } from "next/navigation";
import { useActionState, useId } from "react";

import { type LeadState, leaveLead } from "@/app/lead";
import styles from "@/shop/lead.module.css";

const WORDS: Partial<Record<LeadState["status"], string>> = {
  failed: "Заявку не передано. Спробуйте, будь ласка, за кілька хвилин або напишіть у чат.",
  "too often": "Ви вже залишили кілька заявок. Менеджер скоро подзвонить.",
};

export function LeadForm() {
  const [state, leave, isSending] = useActionState(leaveLead, { status: "new" });
  const page = usePathname();
  const problem = useId();

  if (state.status === "taken") {
    return (
      <p className={styles.taken} role="status">
        Дякуємо! Менеджер подзвонить{state.written && ` на ${state.written.phone}`} у робочий час.
      </p>
    );
  }
  const isWrong = (field: "name" | "phone") =>
    state.status === "wrong" && state.wrongField === field;
  return (
    <form className={styles.form} action={leave}>
      <label>
        Ім’я
        <input
          name="name"
          required
          maxLength={120}
          autoComplete="name"
          defaultValue={state.written?.name}
        />
      </label>
      <label>
        Телефон
        <input
          name="phone"
          type="tel"
          required
          minLength={5}
          maxLength={30}
          autoComplete="tel"
          placeholder="067 123 45 67"
          defaultValue={state.written?.phone}
          aria-invalid={isWrong("phone")}
          aria-describedby={isWrong("phone") ? problem : undefined}
        />
        {isWrong("phone") && (
          <span id={problem} className={styles.problem} role="alert">
            Перевірте номер: на такий не подзвонити.
          </span>
        )}
      </label>
      <label className={styles.wide}>
        Що потрібно
        <textarea name="message" rows={3} maxLength={1000} defaultValue={state.written?.message} />
      </label>
      <label className="only-for-programs" aria-hidden="true">
        Сайт
        <input name="website" tabIndex={-1} autoComplete="off" />
      </label>
      <input type="hidden" name="page" value={page} />
      <button type="submit" disabled={isSending}>
        {isSending ? "Передаємо…" : "Подзвоніть мені"}
      </button>
      {WORDS[state.status] && (
        <p className={styles.problem} role="alert">
          {WORDS[state.status]}
        </p>
      )}
    </form>
  );
}
