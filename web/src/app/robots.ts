import type { MetadataRoute } from "next";
import { connection } from "next/server";

import { settings } from "@/server/settings";

export default async function robots(): Promise<MetadataRoute.Robots> {
  await connection();
  return settings().SANDBOX
    ? { rules: { userAgent: "*", disallow: "/" } }
    : { rules: { userAgent: "*", disallow: "/api/" } };
}
