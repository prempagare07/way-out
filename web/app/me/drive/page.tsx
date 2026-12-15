import type { Metadata } from "next";
import { requireRole } from "@/lib/auth";
import { DriveApplication } from "./DriveApplication";

export const metadata: Metadata = { title: "Drive for Way Out" };

export default async function Page() {
  await requireRole("resident", "driver");
  return <DriveApplication />;
}
