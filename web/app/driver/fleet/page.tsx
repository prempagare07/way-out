import { requireRole } from "@/lib/auth";
import { Fleet } from "./Fleet";

export default async function Page() {
  await requireRole("operator", "admin");
  return <Fleet />;
}
