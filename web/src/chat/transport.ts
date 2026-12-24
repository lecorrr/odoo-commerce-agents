import { ChatView, type NewMessage } from "@/chat/contract";
import type { Problem } from "@/chat/state";

const MESSAGES = "/api/chat/messages";
const ANSWER_MS = 15_000;

export async function look(after: number): Promise<ChatView> {
  const answer = await fetch(`${MESSAGES}?after=${after}`, {
    signal: AbortSignal.timeout(ANSWER_MS),
  });
  if (!answer.ok) throw new Error(`the chat answered ${answer.status}`);
  return ChatView.parse(await answer.json());
}

/** Null when it arrived. The same message may be sent again: its id lets the hub take it once. */
export async function send(message: NewMessage): Promise<Problem | null> {
  try {
    const answer = await fetch(MESSAGES, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(message),
      signal: AbortSignal.timeout(ANSWER_MS),
    });
    if (answer.ok) return null;
    return answer.status === 429 ? "too often" : "not sent";
  } catch {
    return "not sent";
  }
}

export async function forget(): Promise<void> {
  const answer = await fetch("/api/chat", { method: "DELETE" });
  if (!answer.ok) throw new Error(`the chat answered ${answer.status}`);
}

let latest: Promise<unknown> = Promise.resolve();

/**
 * Does one thing after another, in the order in which they were asked for. The answer to the first
 * message brings the key to the conversation, and a second one sent before it would begin another.
 */
export function inTurn<Result>(work: () => Promise<Result>): Promise<Result> {
  const done = latest.then(work, work);
  latest = done;
  return done;
}

const FIRST_WAIT_MS = 2_000;
const LONGEST_WAIT_MS = 60_000;

/** New messages as they come, until the returned function is called. */
export function follow(after: () => number, onView: (view: ChatView) => void): () => void {
  let source: EventSource | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let wait = FIRST_WAIT_MS;

  function open(): void {
    source = new EventSource(`/api/chat/stream?after=${after()}`);
    source.addEventListener("open", () => {
      wait = FIRST_WAIT_MS;
    });
    source.addEventListener("chat", (event) => onView(ChatView.parse(JSON.parse(event.data))));
    source.addEventListener("error", () => {
      // After a lost connection the browser comes back by itself. After a refusal it does not.
      if (source?.readyState !== EventSource.CLOSED) return;
      timer = setTimeout(open, wait);
      wait = Math.min(wait * 2, LONGEST_WAIT_MS);
    });
  }

  open();
  return () => {
    clearTimeout(timer);
    source?.close();
  };
}
