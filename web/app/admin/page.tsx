import type { Metadata } from "next";
import { requireRole } from "@/lib/auth";
import { Admin } from "./Admin";

export const metadata: Metadata = { title: "Admin" };

export default async function Page() {
  await requireRole("admin");
  return <Admin />;
}
