import type { Metadata } from "next";
import { requireRole } from "@/lib/auth";
import { Me } from "./Me";

export const metadata: Metadata = { title: "Your household" };

export default async function Page() {
  await requireRole("resident", "driver");
  return <Me />;
}
