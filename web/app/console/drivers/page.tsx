import type { Metadata } from "next";
import { requireRole } from "@/lib/auth";
import { Applications } from "./Applications";

export const metadata: Metadata = { title: "Driver applications" };

export default async function Page() {
  await requireRole("operator", "admin");
  return <Applications />;
}
