"use client";

/** /admin: invite an operator or admin by email (the one primary action), see who's in Way Out, jump to ops. */
import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { errorText, Field, fieldText, INPUT, Notice, useFocusFirstError } from "@/components/form";
import { AppHeader, Arrow } from "@/components/ui";
import { api, type Member } from "@/lib/api";

const ROLE_CHOICES = [
  { id: "operator", label: "Operator", text: "Runs the console, approves rides and driver applications." },
  { id: "admin", label: "Admin", text: "Everything an operator does, plus inviting people." },
] as const;

const ROLE_TEXT: Record<string, string> = {
  admin: "Admin",
  operator: "Operator",
  driver: "Driver",
  resident: "Resident",
};
const STATUS_TEXT: Record<string, string> = { active: "Active", inactive: "Switched off", pending: "Invited" };

function InviteForm() {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"operator" | "admin">("operator");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const formRef = useRef<HTMLFormElement>(null);
  useFocusFirstError(formRef, errors);
  const [problem, setProblem] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const groupId = useId();

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setProblem(null);
    setSent(null);
    if (!email.trim()) return setErrors({ email: "Enter the email address to invite." });
    setErrors({});
    setSending(true);
    try {
      const inv = await api.invite(email.trim(), role);
      const until = inv.expiresAt
        ? ` The link works until ${new Date(inv.expiresAt).toLocaleDateString(undefined, { month: "long", day: "numeric" })}.`
        : "";
      setSent(`Invite sent to ${inv.email} as ${ROLE_TEXT[inv.role].toLowerCase()}.${until}`);
      setEmail("");
    } catch (err) {
      setErrors(fieldText(err));
      setProblem(errorText(err, "send the invite", ["email"]));
    } finally {
      setSending(false);
    }
  }

  return (
    <form ref={formRef} onSubmit={send} noValidate className="space-y-5">
      <Field label="Email address" error={errors.email}>
        {({ id, describedBy, invalid }) => (
          <input
            id={id}
            type="email"
            autoComplete="off"
            placeholder="name@example.com"
            aria-describedby={describedBy}
            aria-invalid={invalid}
            aria-required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={INPUT}
          />
        )}
      </Field>
      <fieldset>
        <legend id={groupId} className="mb-1.5 text-base font-medium text-ink">
          Role
        </legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {ROLE_CHOICES.map((r) => (
            <label
              key={r.id}
              className="flex min-h-12 cursor-pointer items-start gap-3 rounded-2xl border border-muted bg-panel px-4 py-3 has-[:checked]:border-accent has-[:checked]:bg-accent/8 has-[:focus-visible]:ring-4 has-[:focus-visible]:ring-accent/25"
            >
              <input
                type="radio"
                name="role"
                value={r.id}
                checked={role === r.id}
                onChange={() => setRole(r.id)}
                className="mt-1 h-5 w-5 shrink-0 accent-[var(--color-accent)]"
              />
              <span>
                <span className="block text-base font-medium text-ink">{r.label}</span>
                <span className="block text-base text-muted">{r.text}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {problem && <Notice tone="error">{problem}</Notice>}
      {sent && <Notice tone="done">{sent}</Notice>}
      <button type="submit" disabled={sending} className="btn btn-primary btn-lg w-full text-base sm:w-auto">
        {sending ? "Sending…" : "Send invite"}
      </button>
    </form>
  );
}

function Members() {
  const [rows, setRows] = useState<Member[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const load = useCallback(async () => {
    setProblem(null);
    try {
      setRows(await api.members());
    } catch (err) {
      setProblem(errorText(err, "load the members"));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  if (problem)
    return (
      <Notice tone="error">
        {problem}{" "}
        <button type="button" className="font-medium underline underline-offset-4" onClick={() => void load()}>
          Try again
        </button>
      </Notice>
    );
  if (!rows)
    return <div role="status" aria-label="Loading members" className="h-48 animate-pulse rounded-2xl bg-panel-2" />;
  if (!rows.length) return <p className="text-base text-muted">No members yet. Invite someone to get started.</p>;
  const sorted = [...rows].sort(
    (a, b) => (a.role ?? "").localeCompare(b.role ?? "") || (a.email ?? "").localeCompare(b.email ?? ""),
  );
  return (
    <ul className="divide-y divide-line">
      {sorted.map((m) => {
        const name = [m.firstName, m.lastName].filter(Boolean).join(" ");
        const off = m.status && m.status !== "active";
        return (
          <li key={m.userId} className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 py-3">
            <div className="min-w-0">
              <p className="truncate text-base font-medium text-ink">{name || m.email || m.userId}</p>
              {name && m.email && <p className="truncate text-base text-muted">{m.email}</p>}
            </div>
            <p className="text-right text-base text-ink">
              {m.role ? (ROLE_TEXT[m.role] ?? m.role) : "No role"}
              {off && <span className="text-muted"> ({STATUS_TEXT[m.status!] ?? m.status})</span>}
            </p>
          </li>
        );
      })}
    </ul>
  );
}

const LINKS = [
  { href: "/console", label: "Console", text: "The live map and ride requests" },
  { href: "/console/drivers", label: "Driver applications", text: "Approve or reject new drivers" },
  { href: "/calls", label: "Calls", text: "Every call and what was said" },
];

export function Admin() {
  return (
    <>
      <AppHeader />
      <main className="min-h-dvh">
        <div className="mx-auto max-w-6xl px-4 pt-8 pb-16 sm:px-6 sm:pt-12">
          <h1 className="display text-[2rem] text-ink sm:text-[2.5rem]">Admin</h1>
          <div className="mt-8 grid items-start gap-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
            <div className="space-y-6">
              <section aria-labelledby="invite-title" className="card p-5 sm:p-7">
                <h2 id="invite-title" className="text-xl font-semibold tracking-[-0.01em] text-ink">
                  Invite a teammate
                </h2>
                <p className="mt-1 mb-5 text-base text-muted">They get an email with a link to join Way Out.</p>
                <InviteForm />
              </section>
              <nav aria-label="Operations screens" className="grid gap-2 sm:grid-cols-3">
                {LINKS.map((l) => (
                  <Link
                    key={l.href}
                    href={l.href}
                    className="card group flex min-h-12 flex-col justify-between gap-2 p-4 transition-colors hover:border-line-strong"
                  >
                    <span className="flex items-center justify-between gap-2 text-base font-medium text-ink">
                      {l.label}
                      <Arrow className="h-4 w-4 text-muted transition-transform group-hover:translate-x-0.5" />
                    </span>
                    <span className="text-base text-muted">{l.text}</span>
                  </Link>
                ))}
              </nav>
            </div>
            <section aria-labelledby="members-title" className="card p-5 sm:p-7">
              <h2 id="members-title" className="text-xl font-semibold tracking-[-0.01em] text-ink">
                Members
              </h2>
              <p className="mt-1 mb-3 text-base text-muted">Everyone with a Way Out account, by role.</p>
              <Members />
            </section>
          </div>
        </div>
      </main>
    </>
  );
}
