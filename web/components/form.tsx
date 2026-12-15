"use client";

/**
 * Form pieces for the signed-in screens (/me, /me/drive, /admin): a labelled field with its error, a ± stepper,
 * a large checkbox row, and the plain-language text for an API error. 48 px targets, 16 px text.
 */
import { useEffect, useId } from "react";
import { ApiError } from "@/lib/api";

export const INPUT =
  "min-h-12 w-full rounded-2xl border border-muted bg-panel px-4 text-base text-ink outline-none placeholder:text-muted focus:border-accent focus:ring-4 focus:ring-accent/15 aria-[invalid=true]:border-2 aria-[invalid=true]:border-ink";

// Red means fire or a person who needs help (AGENTS.md), so a form error is ink with a warning sign, not red.
function WarnIcon({ className }: { className: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden>
      <path d="M12 3.5 2.5 20h19L12 3.5z" strokeLinejoin="round" />
      <path d="M12 10v4.5M12 17.2v.01" strokeLinecap="round" />
    </svg>
  );
}

/** A field's error, said in words next to it (with an icon, never color alone). */
export function FieldError({ id, text }: { id: string; text?: string }) {
  if (!text) return null;
  return (
    <p id={id} className="mt-1.5 flex items-start gap-1.5 text-base text-ink">
      <WarnIcon className="mt-1 h-4 w-4 shrink-0" />
      <span>{text}</span>
    </p>
  );
}

/** Label, input (passed as a render function so it gets the ids) and hint or error. */
export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string;
  error?: string;
  children: (ids: { id: string; describedBy: string | undefined; invalid: boolean }) => React.ReactNode;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errId = `${id}-err`;
  const describedBy = [hint ? hintId : "", error ? errId : ""].filter(Boolean).join(" ") || undefined;
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-base font-medium text-ink">
        {label}
      </label>
      {children({ id, describedBy, invalid: !!error })}
      {hint && !error && (
        <p id={hintId} className="mt-1.5 text-base text-muted">
          {hint}
        </p>
      )}
      <FieldError id={errId} text={error} />
    </div>
  );
}

/** A number picked with − and + (48 px each). The number is announced as it changes. */
export function Stepper({
  label,
  hint,
  value,
  min,
  max,
  onChange,
  error,
}: {
  label: string;
  hint?: string;
  value: number;
  min: number;
  max: number;
  onChange: (v: number) => void;
  error?: string;
}) {
  const id = useId();
  const btn =
    "grid h-12 w-12 shrink-0 place-items-center rounded-full border border-muted bg-panel text-xl text-ink transition-colors hover:bg-panel-2 disabled:opacity-40";
  return (
    <div role="group" aria-labelledby={`${id}-l`}>
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <p id={`${id}-l`} className="text-base font-medium text-ink">
            {label}
          </p>
          {hint && (
            <p id={`${id}-h`} className="text-base text-muted">
              {hint}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            className={btn}
            aria-label={`Fewer: ${label}`}
            disabled={value <= min}
            onClick={() => onChange(value - 1)}
          >
            −
          </button>
          {/* The number is a spinbutton: arrow keys change it, and it carries the error (marked invalid,
              described by it), so useFocusFirstError lands here. */}
          <div
            role="spinbutton"
            tabIndex={0}
            aria-labelledby={`${id}-l`}
            aria-describedby={[hint ? `${id}-h` : "", error ? `${id}-e` : ""].filter(Boolean).join(" ") || undefined}
            aria-invalid={error ? true : undefined}
            aria-valuenow={value}
            aria-valuemin={min}
            aria-valuemax={max}
            onKeyDown={(e) => {
              if (e.key === "ArrowUp" && value < max) onChange(value + 1);
              else if (e.key === "ArrowDown" && value > min) onChange(value - 1);
              else return;
              e.preventDefault();
            }}
            className="grid h-12 w-12 place-items-center rounded-xl text-xl font-semibold tabular-nums text-ink"
          >
            {value}
          </div>
          <button
            type="button"
            className={btn}
            aria-label={`More: ${label}`}
            disabled={value >= max}
            onClick={() => onChange(value + 1)}
          >
            +
          </button>
        </div>
      </div>
      <FieldError id={`${id}-e`} text={error} />
    </div>
  );
}

/** A checkbox with a whole-row 48 px target. */
export function CheckRow({
  checked,
  onChange,
  children,
  describedBy,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  children: React.ReactNode;
  describedBy?: string;
}) {
  return (
    <label className="flex min-h-12 cursor-pointer items-start gap-3 rounded-2xl border border-muted bg-panel px-4 py-3 has-[:checked]:border-accent has-[:focus-visible]:ring-4 has-[:focus-visible]:ring-accent/25">
      <input
        type="checkbox"
        className="mt-0.5 h-6 w-6 shrink-0 accent-[var(--color-accent)]"
        checked={checked}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="text-base text-ink">{children}</span>
    </label>
  );
}

/** After a failed submit, move focus to the first field marked invalid (so its error is read out). */
export function useFocusFirstError(form: React.RefObject<HTMLFormElement | null>, errors: Record<string, string>) {
  useEffect(() => {
    if (!Object.keys(errors).length) return;
    const el = form.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    // Centred, so the sticky header never covers the field that has focus.
    el?.focus({ preventScroll: true });
    el?.scrollIntoView({ block: "center" });
  }, [form, errors]);
}

/** "(480) 555-0100", "480.555.0100", "+1 480 555 0100" → "+14805550100". Anything else is sent as typed. */
export function usPhone(typed: string): string {
  const digits = typed.replace(/\D/g, "");
  if (digits.length === 10) return `+1${digits}`;
  if (digits.length === 11 && digits.startsWith("1")) return `+${digits}`;
  return typed.trim();
}

const FIELD_TEXT: Record<string, string> = {
  phone: "Enter a US phone number with area code, like (480) 555-0100.",
  address: "Pick your address from the list.",
  lon: "Pick your address from the list.",
  lat: "Pick your address from the list.",
  email: "Enter an email address, like name@example.com.",
  name: "Enter your name.",
};

/** 422 field errors in words a person can act on (keyed by the API's field name). */
export function fieldText(e: unknown): Record<string, string> {
  if (!(e instanceof ApiError) || e.status !== 422) return {};
  return Object.fromEntries(Object.entries(e.fields).map(([k, v]) => [k, FIELD_TEXT[k] ?? v]));
}

/** One sentence for an API error that isn't about a single field. */
/**
 * One sentence for an API error. `shown`: the field names this form marks next to its fields; a 422 about any
 * other field (or none) shows the API's own message, so nothing points at a field that isn't marked.
 */
export function errorText(e: unknown, what: string, shown: readonly string[] = []): string {
  if (e instanceof ApiError) {
    if (e.status === 429) {
      const min = e.retryAfter ? Math.max(1, Math.ceil(e.retryAfter / 60)) : null;
      return min
        ? `Too many tries. Wait ${min} minute${min === 1 ? "" : "s"} and try again.`
        : "Too many tries. Wait a few minutes and try again.";
    }
    if (e.status === 422 && Object.keys(e.fields).some((k) => shown.includes(k)))
      return "Check the fields marked below.";
    if (e.status === 401) return "Your session ended. Reload the page to sign in again.";
    if (e.status === 403) return "Your account can't do this. Ask a Way Out admin.";
    if (e.status >= 500) return `Couldn't ${what}. Way Out's server had a problem. Try again in a minute.`;
    return `Couldn't ${what}: ${e.message}.`;
  }
  return `Couldn't ${what}. Check your connection and try again.`;
}

/** A message box for the whole form: what happened, with an icon and words (never color alone). */
export function Notice({ tone, children }: { tone: "error" | "done" | "info"; children: React.ReactNode }) {
  if (tone === "error")
    return (
      <div role="alert" className="flex items-start gap-3 rounded-2xl border-2 border-ink/70 bg-panel px-4 py-3">
        <WarnIcon className="mt-0.5 h-5 w-5 shrink-0 text-ink" />
        <div className="min-w-0 text-base text-ink">{children}</div>
      </div>
    );
  const icon =
    tone === "done" ? (
      <path d="M5 12.5l4.5 4.5L19 7.5" strokeLinecap="round" strokeLinejoin="round" />
    ) : (
      <path d="M12 11v5.5M12 7.5v.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z" strokeLinecap="round" />
    );
  const ring = tone === "done" ? "border-out/60" : "border-line-strong";
  const ink = tone === "done" ? "text-out" : "text-accent";
  return (
    <div role="status" className={`flex items-start gap-3 rounded-2xl border ${ring} bg-panel px-4 py-3`}>
      <svg
        viewBox="0 0 24 24"
        className={`mt-0.5 h-5 w-5 shrink-0 ${ink}`}
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        aria-hidden
      >
        {icon}
      </svg>
      <div className="min-w-0 text-base text-ink">{children}</div>
    </div>
  );
}
