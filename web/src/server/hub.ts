import { cache } from "react";
import { z } from "zod";

import { settings } from "@/server/settings";

const ANSWER_MS = 10_000;

const Variant = z.object({
  sku: z.string(),
  name: z.string(),
  attributes: z.record(z.string(), z.string()),
  price: z.string().regex(/^\d+(\.\d+)?$/),
  currency: z.string(),
  available: z.int().nullable(),
});

const Product = z.object({
  id: z.string(),
  name: z.string(),
  category: z.string(),
  description: z.string(),
  variants: z.array(Variant).min(1),
});

const Article = z.object({
  id: z.string(),
  title: z.string(),
  topic: z.string(),
  text: z.string(),
});

export type Variant = z.infer<typeof Variant>;
export type Product = z.infer<typeof Product>;
export type Article = z.infer<typeof Article>;

/** The hub is down or answers nonsense. The visitor hears that the shop is busy, the log hears why. */
export class HubError extends Error {}

// `cache` lasts for one page: its parts may ask for the same thing.
export const products = cache(() => read("/shop/products", z.array(Product)));
export const articles = cache(() => read("/shop/articles", z.array(Article)));

export async function product(id: string): Promise<Product | null> {
  const answer = await askHub(`/shop/products/${encodeURIComponent(id)}`);
  return answer.status === 404 ? null : checked(answer, Product);
}

export async function askHub(path: string, init: RequestInit = {}): Promise<Response> {
  const url = new URL(path, settings().HUB_URL);
  try {
    // The hub keeps prices for a minute, so nothing is kept here.
    return await fetch(url, {
      signal: AbortSignal.timeout(ANSWER_MS),
      ...init,
      cache: "no-store",
    });
  } catch (error) {
    throw new HubError(`${url.pathname}: no answer from the hub`, { cause: error });
  }
}

async function read<Shape extends z.ZodType>(path: string, shape: Shape): Promise<z.infer<Shape>> {
  return checked(await askHub(path), shape);
}

async function checked<Shape extends z.ZodType>(
  answer: Response,
  shape: Shape,
): Promise<z.infer<Shape>> {
  const where = new URL(answer.url).pathname;
  if (!answer.ok) throw new HubError(`${where}: the hub answered ${answer.status}`);
  const found = shape.safeParse(await answer.json());
  if (!found.success) throw new HubError(`${where}: ${z.prettifyError(found.error)}`);
  return found.data;
}
