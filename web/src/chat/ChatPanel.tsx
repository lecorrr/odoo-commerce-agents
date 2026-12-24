import { type FormEvent, type KeyboardEvent, useEffect, useId, useRef, useState } from "react";

import styles from "@/chat/chat.module.css";
import { type ChatMessage, LONGEST_MESSAGE, type NewMessage } from "@/chat/contract";
import { MessageText } from "@/chat/MessageText";
import { type ChatState, liveButtons, type Outgoing } from "@/chat/state";

const FIRST_QUESTIONS = [
  "Який намет узяти вдвох на літо до 5000 грн?",
  "Скільки коштує доставка?",
  "Де моє замовлення?",
];
const WRITTEN_BY = { assistant: "Помічник", operator: "Менеджер", customer: "Ви" } as const;
const PROBLEMS = {
  "too often": "Забагато повідомлень за хвилину.",
  "not sent": "Не надіслано.",
} as const;

type Props = {
  state: ChatState;
  draft: string;
  onDraft: (text: string) => void;
  onSend: (text: string, action?: string) => void;
  onRetry: (message: NewMessage) => void;
  onClose: () => void;
  onForget: () => Promise<void>;
};

export function ChatPanel(props: Props) {
  const { state, draft, onDraft, onSend, onRetry, onClose, onForget } = props;
  const title = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  const isEmpty = state.messages.length + state.outgoing.length === 0;

  useEffect(() => {
    const input = field.current;
    input?.focus();
    input?.setSelectionRange(input.value.length, input.value.length);
  }, []);

  function submit(event?: FormEvent): void {
    event?.preventDefault();
    const text = draft.trim();
    if (!text) return;
    onSend(text);
    onDraft("");
  }

  function onKeyDown(event: KeyboardEvent): void {
    // While a word is being composed, Enter belongs to the keyboard and not to the chat.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    submit();
  }

  return (
    <section
      role="dialog"
      aria-labelledby={title}
      className={styles.panel}
      onKeyDown={(event) => event.key === "Escape" && onClose()}
    >
      <header className={styles.head}>
        <div>
          <h2 id={title}>{state.withPerson ? "Розмову веде менеджер" : "Помічник магазину"}</h2>
          <p>
            {state.withPerson
              ? "Він бачить усе, що ви написали."
              : "Програма зі штучним інтелектом. Менеджера можна покликати будь-коли."}
          </p>
        </div>
        <button type="button" className={styles.close} onClick={onClose} aria-label="Закрити чат">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </header>
      <Lines state={state} onSend={onSend} onRetry={onRetry} />
      {isEmpty && (
        <ul className={styles.questions} aria-label="З чого почати">
          {FIRST_QUESTIONS.map((question) => (
            <li key={question}>
              <button type="button" onClick={() => onSend(question)}>
                {question}
              </button>
            </li>
          ))}
        </ul>
      )}
      <form className={styles.write} onSubmit={submit}>
        <textarea
          ref={field}
          rows={2}
          value={draft}
          maxLength={LONGEST_MESSAGE}
          aria-label="Ваше повідомлення"
          placeholder="Напишіть, що шукаєте"
          enterKeyHint="send"
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" className={styles.send} disabled={!draft.trim()}>
          Надіслати
        </button>
      </form>
      {!isEmpty && <Forget onForget={onForget} />}
    </section>
  );
}

type LinesProps = Pick<Props, "state" | "onSend" | "onRetry">;

function Lines({ state, onSend, onRetry }: LinesProps) {
  const end = useRef<HTMLDivElement>(null);
  const count = state.messages.length + state.outgoing.length;
  const buttons = liveButtons(state);

  // biome-ignore lint/correctness/useExhaustiveDependencies: a new line is the reason to scroll
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [count, state.answering]);

  return (
    // biome-ignore lint/a11y/noNoninteractiveTabindex: the arrow keys scroll it once it has the focus
    <section className={styles.lines} tabIndex={0} aria-label="Розмова">
      <div role="log" aria-live="polite" aria-label="Повідомлення">
        {state.messages.map((message, index) => (
          <Line key={message.seq} message={message} after={state.messages[index - 1]} />
        ))}
        {state.outgoing.map((sent) => (
          <Unconfirmed key={sent.message.id} sent={sent} onRetry={onRetry} />
        ))}
      </div>
      {buttons.length > 0 && (
        <div className={styles.buttons}>
          {buttons.map((button) => (
            <button
              key={button.action}
              type="button"
              onClick={() => onSend(button.title, button.action)}
            >
              {button.title}
            </button>
          ))}
        </div>
      )}
      {state.answering && (
        <p className={styles.typing} role="status">
          <span className="only-for-readers">Помічник пише</span>
          <i />
          <i />
          <i />
        </p>
      )}
      <div ref={end} />
    </section>
  );
}

function Line({ message, after }: { message: ChatMessage; after: ChatMessage | undefined }) {
  // The place of a line says that it is the visitor's own, or of the same author as the one before.
  const isClear = message.author === "customer" || message.author === after?.author;
  return (
    <article className={styles.line} data-author={message.author}>
      <h3 className={isClear ? "only-for-readers" : undefined}>{WRITTEN_BY[message.author]}</h3>
      <MessageText text={message.text} />
    </article>
  );
}

function Unconfirmed({ sent, onRetry }: { sent: Outgoing; onRetry: Props["onRetry"] }) {
  return (
    <article className={styles.line} data-author="customer" data-unconfirmed>
      <h3 className="only-for-readers">{WRITTEN_BY.customer}</h3>
      <p>{sent.message.text}</p>
      {sent.problem && (
        <p className={styles.problem} role="alert">
          {PROBLEMS[sent.problem]}{" "}
          <button type="button" onClick={() => onRetry(sent.message)}>
            Надіслати ще раз
          </button>
        </p>
      )}
    </article>
  );
}

function Forget({ onForget }: { onForget: Props["onForget"] }) {
  const [hasFailed, setHasFailed] = useState(false);
  return (
    <button
      type="button"
      className={styles.forget}
      onClick={() => onForget().catch(() => setHasFailed(true))}
    >
      {hasFailed ? "Не вийшло. Спробувати ще раз" : "Забути розмову на цьому пристрої"}
    </button>
  );
}
