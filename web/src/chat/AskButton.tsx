"use client";

import type { ReactNode } from "react";

import { useChat } from "@/chat/ChatProvider";

type Props = { words?: string; className?: string | undefined; children: ReactNode };

export function AskButton({ words, className, children }: Props) {
  const { ask } = useChat();
  return (
    <button type="button" className={className} onClick={() => ask(words)}>
      {children}
    </button>
  );
}
