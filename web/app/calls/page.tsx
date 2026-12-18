import { requireRole } from "@/lib/auth";
import { Calls } from "./Calls";

export default async function Page() {
  await requireRole("operator", "admin");
  return <Calls />;
}
