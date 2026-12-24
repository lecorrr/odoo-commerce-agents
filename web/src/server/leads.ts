import { z } from "zod";

import { settings } from "@/server/settings";

/** n8n answers after Odoo has the lead and the team was told. */
const ANSWER_MS = 40_000;

export const Lead = z.object({
  name: z.string().trim().min(1).max(120),
  phone: z.string().trim().min(5).max(30),
  message: z.string().trim().max(1000),
  page: z.string().trim().max(200),
});

export type Lead = z.infer<typeof Lead>;
export type LeadOutcome = "taken" | "wrong phone" | "not taken";

export async function passOnLead(lead: Lead): Promise<LeadOutcome> {
  const { LEAD_URL, LEAD_FORM_TOKEN } = settings();
  let status: number;
  try {
    const answer = await fetch(LEAD_URL, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${LEAD_FORM_TOKEN}` },
      body: JSON.stringify(lead),
      signal: AbortSignal.timeout(ANSWER_MS),
      cache: "no-store",
    });
    status = answer.status;
  } catch (error) {
    console.error("lead: no answer from n8n", error);
    return "not taken";
  }
  if (status === 201) return "taken";
  if (status === 422) return "wrong phone";
  console.error(`lead: n8n answered ${status}`);
  return "not taken";
}
