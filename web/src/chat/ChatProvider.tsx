"use client";

import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { flushSync } from "react-dom";

import { ChatPanel } from "@/chat/ChatPanel";
import type { NewMessage } from "@/chat/contract";
import { Launcher } from "@/chat/Launcher";
import { EMPTY, lastSeq, reduce, unread } from "@/chat/state";
import { follow, forget, inTurn, look, send } from "@/chat/transport";

/** Its presence says that this browser has a conversation, its value how much of it was seen. */
const SEEN = "chat-seen";

type Chat = {
  /** Opens the chat with these words in the field. The visitor reads them and sends them. */
  ask: (words?: string) => void;
};

const ChatContext = createContext<Chat | null>(null);

export function useChat(): Chat {
  const chat = useContext(ChatContext);
  if (!chat) throw new Error("useChat works inside of ChatProvider");
  return chat;
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reduce, EMPTY);
  const [isOpen, setIsOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [hasChat, setHasChat] = useState(false);
  const launcher = useRef<HTMLButtonElement>(null);
  const newest = lastSeq(state);
  const last = useRef(newest);

  useEffect(() => {
    last.current = newest;
  }, [newest]);

  useEffect(() => {
    const seen = window.localStorage.getItem(SEEN);
    if (seen === null) return;
    dispatch({ type: "seen", until: Number(seen) || 0 });
    setHasChat(true);
  }, []);

  useEffect(() => {
    if (!hasChat) return;
    let stop: (() => void) | undefined;
    // A tab in the background does not need the connection, and a browser has few of them.
    function followWhileVisible(): void {
      stop?.();
      stop = document.hidden
        ? undefined
        : follow(
            () => last.current,
            (view) => dispatch({ type: "shown", view }),
          );
    }
    followWhileVisible();
    document.addEventListener("visibilitychange", followWhileVisible);
    return () => {
      document.removeEventListener("visibilitychange", followWhileVisible);
      stop?.();
    };
  }, [hasChat]);

  useEffect(() => {
    if (!isOpen || newest === 0) return;
    dispatch({ type: "seen", until: newest });
    window.localStorage.setItem(SEEN, String(newest));
  }, [isOpen, newest]);

  const deliver = useCallback(async (message: NewMessage) => {
    const problem = await send(message);
    if (problem) {
      dispatch({ type: "failed", id: message.id, problem });
      return;
    }
    setHasChat(true);
    try {
      dispatch({ type: "sent", id: message.id, view: await look(last.current) });
    } catch {
      // It arrived, and only the look at it failed. The stream will bring it.
      dispatch({
        type: "sent",
        id: message.id,
        view: { messages: [], answering: true, with_person: false },
      });
    }
  }, []);

  const say = useCallback(
    (message: NewMessage) => {
      dispatch({ type: "sending", message });
      void inTurn(() => deliver(message));
    },
    [deliver],
  );

  const close = useCallback(() => {
    flushSync(() => setIsOpen(false)); // hidden, the button could not take the focus
    launcher.current?.focus();
  }, []);

  const chat = useMemo<Chat>(
    () => ({
      ask: (words) => {
        if (words !== undefined) setDraft(words);
        setIsOpen(true);
      },
    }),
    [],
  );

  return (
    <ChatContext value={chat}>
      {children}
      <Launcher ref={launcher} isOpen={isOpen} unread={unread(state)} onOpen={() => chat.ask()} />
      {isOpen && (
        <ChatPanel
          state={state}
          draft={draft}
          onDraft={setDraft}
          onSend={(text, action) =>
            say({ id: crypto.randomUUID(), text, ...(action ? { action } : {}) })
          }
          onRetry={say}
          onClose={close}
          onForget={() =>
            inTurn(async () => {
              await forget();
              window.localStorage.removeItem(SEEN);
              setHasChat(false);
              dispatch({ type: "forgotten" });
            })
          }
        />
      )}
    </ChatContext>
  );
}
