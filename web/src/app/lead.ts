"use server";

import { headers } from "next/headers";

import { Lead, passOnLead } from "@/server/leads";
import { Limit } from "@/server/limits";

export type LeadState = {
  readonly status: "new" | "taken" | "wrong" | "failed" | "too often";
  readonly wrongField?: "name" | "phone";
  /** The form is cleared after every answer, so it gets back what was written in it. */
  readonly written?: { readonly name: string; readonly phone: string; readonly message: string };
};

const perAddress = new Limit(5, 3600);

/** «Call me back». Odoo checks the phone and keeps the lead, n8n tells the team. */
export async function leaveLead(_: LeadState, form: FormData): Promise<LeadState> {
  const field = (name: string) => String(form.get(name) ?? "");
  // People do not see this field, and programs that fill in every form do.
  if (field("website")) return { status: "taken" };
  const written = { name: field("name"), phone: field("phone"), message: field("message") };
  const lead = Lead.safeParse({ ...written, page: field("page") });
  if (!lead.success) {
    const isPhone = lead.error.issues[0]?.path[0] === "phone";
    return { status: "wrong", wrongField: isPhone ? "phone" : "name", written };
  }
  const address = (await headers()).get("x-forwarded-for") ?? "unknown";
  if (!perAddress.allows(address)) return { status: "too often", written };
  switch (await passOnLead(lead.data)) {
    case "taken":
      return { status: "taken", written };
    case "wrong phone":
      return { status: "wrong", wrongField: "phone", written };
    case "not taken":
      return { status: "failed", written };
  }
}
