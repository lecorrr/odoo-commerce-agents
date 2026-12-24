import type { ChatMessage, ChatView, NewMessage } from "@/chat/contract";

export type Problem = "too often" | "not sent";

/** A message of the visitor that the hub has not confirmed yet. */
export type Outgoing = { readonly message: NewMessage; readonly problem: Problem | null };

export type ChatState = {
  readonly messages: readonly ChatMessage[];
  readonly outgoing: readonly Outgoing[];
  readonly answering: boolean;
  readonly withPerson: boolean;
  /** Until this message the visitor has seen everything. */
  readonly seen: number;
};

export type ChatEvent =
  | { type: "shown"; view: ChatView }
  | { type: "sending"; message: NewMessage }
  | { type: "sent"; id: string; view: ChatView }
  | { type: "failed"; id: string; problem: Problem }
  | { type: "seen"; until: number }
  | { type: "forgotten" };

export const EMPTY: ChatState = {
  messages: [],
  outgoing: [],
  answering: false,
  withPerson: false,
  seen: 0,
};

export function reduce(state: ChatState, event: ChatEvent): ChatState {
  switch (event.type) {
    case "shown":
      return withView(state, event.view);
    case "sending":
      return {
        ...state,
        outgoing: [
          ...without(state.outgoing, event.message.id),
          { message: event.message, problem: null },
        ],
      };
    case "sent":
      // The view has the message as the hub stored it, so it replaces ours in the same moment.
      return withView({ ...state, outgoing: without(state.outgoing, event.id) }, event.view);
    case "failed":
      return {
        ...state,
        outgoing: state.outgoing.map((sent) =>
          sent.message.id === event.id ? { ...sent, problem: event.problem } : sent,
        ),
      };
    case "seen":
      return { ...state, seen: Math.max(state.seen, event.until) };
    case "forgotten":
      return EMPTY;
  }
}

export function lastSeq(state: ChatState): number {
  return state.messages.at(-1)?.seq ?? 0;
}

export function unread(state: ChatState): number {
  return state.messages.filter((m) => m.author !== "customer" && m.seq > state.seen).length;
}

/** Buttons work under the last message only: after it the conversation has moved on. */
export function liveButtons(state: ChatState): ChatMessage["buttons"] {
  return state.outgoing.length ? [] : (state.messages.at(-1)?.buttons ?? []);
}

/** The answer to a request and the stream may both bring the same message, in any order. */
function withView(state: ChatState, view: ChatView): ChatState {
  const bySeq = new Map(state.messages.map((message) => [message.seq, message]));
  for (const message of view.messages) bySeq.set(message.seq, message);
  return {
    ...state,
    messages: [...bySeq.values()].sort((one, other) => one.seq - other.seq),
    answering: view.answering,
    withPerson: view.with_person,
  };
}

function without(outgoing: readonly Outgoing[], id: string): Outgoing[] {
  return outgoing.filter((sent) => sent.message.id !== id);
}
