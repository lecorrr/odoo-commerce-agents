export type Sky = "dawn" | "day" | "dusk" | "night";

/** What the sky over the shop looks like now. The hours are those of a day in spring. */
export function skyAt(moment: Date, timeZone: string): Sky {
  const hour = Number(
    new Intl.DateTimeFormat("en", { hour: "numeric", hourCycle: "h23", timeZone }).format(moment),
  );
  if (hour >= 5 && hour < 9) return "dawn";
  if (hour >= 9 && hour < 17) return "day";
  if (hour >= 17 && hour < 21) return "dusk";
  return "night";
}
