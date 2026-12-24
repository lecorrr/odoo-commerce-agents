import { describe, expect, test } from "vitest";

import type { ChatMessage, ChatView } from "@/chat/contract";
import { type ChatState, EMPTY, lastSeq, liveButtons, reduce, unread } from "@/chat/state";

const CONFIRM = { title: "Підтвердити", action: "confirm:1" };

function message(seq: number, author: ChatMessage["author"], given: Partial<ChatMessage> = {}) {
  return {
    id: `hub-${seq}`,
    seq,
    author,
    text: `№ ${seq}`,
    buttons: [],
    created_at: "2026-12-24T09:00:00Z",
    ...given,
  };
}

function view(messages: ChatMessage[], given: Partial<ChatView> = {}): ChatView {
  return { messages, answering: false, with_person: false, ...given };
}

function stateAfter(...events: Parameters<typeof reduce>[1][]): ChatState {
  return events.reduce(reduce, EMPTY);
}

const OURS = { id: "browser-1", text: "Є намети?" };

describe("messages", () => {
  test("stand in the hub's order and once each, however they arrive", () => {
    const state = stateAfter(
      { type: "shown", view: view([message(3, "assistant")]) },
      { type: "shown", view: view([message(1, "customer"), message(3, "assistant")]) },
      { type: "shown", view: view([message(2, "assistant")]) },
    );
    expect(state.messages.map((shown) => shown.seq)).toEqual([1, 2, 3]);
    expect(lastSeq(state)).toBe(3);
  });

  test("of the visitor show at once, and the hub's copy takes their place", () => {
    const sending = stateAfter({ type: "sending", message: OURS });
    expect(sending.outgoing).toEqual([{ message: OURS, problem: null }]);

    const sent = reduce(sending, {
      type: "sent",
      id: OURS.id,
      view: view([message(1, "customer", { text: OURS.text })], { answering: true }),
    });
    expect(sent.outgoing).toEqual([]);
    expect(sent.messages.map((shown) => shown.text)).toEqual([OURS.text]);
    expect(sent.answering).toBe(true);
  });

  test("that did not get through stay, and another try clears the problem", () => {
    const failed = stateAfter(
      { type: "sending", message: OURS },
      { type: "failed", id: OURS.id, problem: "too often" },
    );
    expect(failed.outgoing).toEqual([{ message: OURS, problem: "too often" }]);
    const again = reduce(failed, { type: "sending", message: OURS });
    expect(again.outgoing).toEqual([{ message: OURS, problem: null }]);
  });

  test("are all gone once the conversation is forgotten", () => {
    const state = stateAfter(
      { type: "shown", view: view([message(1, "operator")], { with_person: true }) },
      { type: "forgotten" },
    );
    expect(state).toEqual(EMPTY);
  });
});

test("only what others wrote after the last look is unread", () => {
  const shown = stateAfter({
    type: "shown",
    view: view([message(1, "assistant"), message(2, "customer"), message(3, "operator")]),
  });
  expect(unread(shown)).toBe(2);
  expect(unread(reduce(shown, { type: "seen", until: 1 }))).toBe(1);
  const seen = reduce(shown, { type: "seen", until: 3 });
  expect(unread(seen)).toBe(0);
  expect(unread(reduce(seen, { type: "seen", until: 1 }))).toBe(0);
});

describe("buttons", () => {
  const offer = message(1, "assistant", { buttons: [CONFIRM] });

  test("work under the last message", () => {
    expect(liveButtons(stateAfter({ type: "shown", view: view([offer]) }))).toEqual([CONFIRM]);
  });

  test("are gone when the conversation has moved on", () => {
    const state = stateAfter({ type: "shown", view: view([offer, message(2, "customer")]) });
    expect(liveButtons(state)).toEqual([]);
  });

  test("are gone while an answer is on its way, so nobody confirms twice", () => {
    const state = stateAfter(
      { type: "shown", view: view([offer]) },
      { type: "sending", message: OURS },
    );
    expect(liveButtons(state)).toEqual([]);
  });
});
