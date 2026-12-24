import * as z from "zod/mini";

/** The words that the browser, the website and the hub have in common about a chat. */
const ChatButton = z.object({ title: z.string(), action: z.string() });

const ChatMessage = z.object({
  id: z.string(),
  seq: z.int(),
  author: z.enum(["customer", "assistant", "operator"]),
  text: z.string(),
  buttons: z.array(ChatButton),
  created_at: z.string(),
});

export const ChatView = z.object({
  messages: z.array(ChatMessage),
  answering: z.boolean(),
  with_person: z.boolean(),
});

export const LONGEST_MESSAGE = 2000;

export const NewMessage = z.strictObject({
  id: z.uuid(),
  text: z.string().check(z.trim(), z.minLength(1), z.maxLength(LONGEST_MESSAGE)),
  action: z.optional(z.string().check(z.maxLength(64))),
});

export type ChatButton = z.infer<typeof ChatButton>;
export type ChatMessage = z.infer<typeof ChatMessage>;
export type ChatView = z.infer<typeof ChatView>;
export type NewMessage = z.infer<typeof NewMessage>;
