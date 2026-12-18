import { requireRole } from "@/lib/auth";
import { Console } from "./Console";

export default async function Page() {
  await requireRole("operator", "admin");
  return <Console />;
}
