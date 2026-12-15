import { Suspense } from "react";
import { requireRole } from "@/lib/auth";
import { Driver } from "./Driver";

export default async function Page() {
  // Operators and admins may open a simulated vehicle here (outside prod); the API decides which.
  const { role } = await requireRole("driver", "operator", "admin");
  return (
    <Suspense fallback={<main className="p-4 text-muted">Loading…</main>}>
      <Driver role={role} />
    </Suspense>
  );
}
