/** The pages with the shop's articles, by the topics that they have in the back office. */
export const TOPICS = {
  delivery: "Доставка",
  payment: "Оплата",
  returns: "Повернення",
  warranty: "Гарантія",
  choosing: "Як вибрати",
  care: "Догляд",
  shop: "Про магазин",
} as const;

export type Topic = keyof typeof TOPICS;

export function isTopic(name: string): name is Topic {
  return Object.hasOwn(TOPICS, name);
}
