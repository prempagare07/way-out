"use client";

/**
 * Who is signed in, and the way out of the account. A round initial in the header; tapping it opens a small
 * panel with the name, email, role and "Sign out" (a POST server action, never a link).
 * A disclosure (button + aria-expanded/aria-controls), not a dialog: focus stays where it is and the panel
 * follows the button in tab order. Escape or a tap outside closes it; Escape puts focus back on the button.
 */
import { useAuth } from "@workos-inc/authkit-nextjs/components";
import { useEffect, useId, useRef, useState } from "react";
import { signOutAction } from "@/app/auth/actions";
import { isRole, type Role } from "@/lib/roles";

const ROLE_TEXT: Record<Role, string> = {
  admin: "Admin",
  operator: "Operator",
  driver: "Driver",
  resident: "Resident",
};

function initials(first?: string | null, last?: string | null, email?: string | null): string {
  const fromName = `${first?.[0] ?? ""}${last?.[0] ?? ""}`.trim();
  return (fromName || email?.[0] || "?").toUpperCase();
}

/** `large`: 48 px target for the driver app. */
export function AccountMenu({ large = false }: { large?: boolean }) {
  const { user, role, loading } = useAuth();
  const [open, setOpen] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const size = large ? "h-12 w-12 text-[15px]" : "h-9 w-9 text-[13px]";

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      trigger.current?.focus();
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  // Same footprint while the session loads, so the header doesn't jump.
  if (loading) return <span className={`${size} shrink-0 rounded-full border border-line bg-panel-2`} aria-hidden />;

  if (!user) {
    // A plain link: navigation, not a prefetch, starts sign-in.
    return (
      <a href="/login" className={`btn shrink-0 ${large ? "min-h-12" : ""}`}>
        Sign in
      </a>
    );
  }

  const name = [user.firstName, user.lastName].filter(Boolean).join(" ");
  const roleText = isRole(role) ? ROLE_TEXT[role] : "No role yet";

  return (
    <div ref={box} className="relative shrink-0">
      <button
        ref={trigger}
        type="button"
        aria-label={`Account: ${name || user.email}`}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
        className={`${size} grid place-items-center rounded-full border border-accent/40 bg-accent/12 font-semibold tracking-[-0.01em] text-ink transition-colors hover:border-accent/70 hover:bg-accent/20 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent`}
      >
        {initials(user.firstName, user.lastName, user.email)}
      </button>
      {open && (
        <div
          id={panelId}
          className="card absolute top-full right-0 z-50 mt-2 w-[min(17rem,calc(100vw-2rem))] p-4"
        >
          <div className="min-w-0">
            {name && <p className="truncate text-[15px] font-semibold tracking-[-0.01em] text-ink">{name}</p>}
            <p className={`truncate ${name ? "text-[13px] text-muted" : "text-[15px] font-semibold text-ink"}`}>{user.email}</p>
            <p className="mt-2 text-[13px] text-muted">
              Signed in as <span className="font-medium text-ink">{roleText.toLowerCase()}</span>
            </p>
          </div>
          <form action={signOutAction} onSubmit={() => setLeaving(true)} className="mt-4 border-t border-line pt-3">
            <button type="submit" disabled={leaving} className={`btn w-full ${large ? "min-h-12" : "min-h-10"}`}>
              {leaving ? "Signing out…" : "Sign out"}
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
