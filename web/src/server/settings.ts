import { z } from "zod";

/** What the website is told from outside. Nothing here ever reaches a browser. */
const Settings = z.object({
  SHOP_NAME: z.string().min(1),
  TIME_ZONE: z.string().refine(isTimeZone, "not a time zone"),
  HUB_URL: z.url({ protocol: /^https?$/ }), // «api:8060» would pass for an address too
  LEAD_URL: z.url({ protocol: /^https?$/ }),
  LEAD_FORM_TOKEN: z.string().min(32),
  // Set while the stand-ins of the sandbox run. Every page then says that the shop is invented,
  // and search engines stay out.
  SANDBOX: z.string().default(""),
});

export type Settings = z.infer<typeof Settings>;

export class SettingsError extends Error {}

export function readSettings(environment: Record<string, string | undefined>): Settings {
  const read = Settings.safeParse(environment);
  if (read.success) return read.data;
  // The names of the variables and never their values: one of them is a secret.
  const problems = read.error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`);
  throw new SettingsError(`The website cannot start. ${problems.join("; ")}`);
}

let known: Settings | undefined;

export function settings(): Settings {
  known ??= readSettings(process.env);
  return known;
}

function isTimeZone(name: string): boolean {
  try {
    new Intl.DateTimeFormat("uk", { timeZone: name });
    return true;
  } catch {
    return false;
  }
}
