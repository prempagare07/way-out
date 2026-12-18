"use client";

/**
 * /me/drive: apply to drive neighbors out ("Apply to drive"), then see where the application stands. An operator
 * approves it on /console/drivers; approval makes the account a driver with its own car on the map.
 */
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { AddressSearch } from "@/components/AddressSearch";
import { ConsentFields } from "@/components/ConsentFields";
import {
  CheckRow,
  errorText,
  Field,
  fieldText,
  INPUT,
  Notice,
  Stepper,
  usPhone,
  useFocusFirstError,
} from "@/components/form";
import { AppHeader } from "@/components/ui";
import { api, ApiError, type Consent, type DriverApplication, type Me } from "@/lib/api";

// The fields this form marks with their own error (the rest of a 422 is said in the summary).
const SHOWN = ["name", "phone", "seats", "address", "lon", "lat"] as const;

function ApplyForm({ onSent }: { onSent: (a: DriverApplication) => void }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [seats, setSeats] = useState(3);
  const [wheelchair, setWheelchair] = useState(false);
  const [place, setPlace] = useState<{ address: string; lon: number; lat: number } | null>(null);
  const [consent, setConsent] = useState<Consent>({ calls: false, texts: false });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const formRef = useRef<HTMLFormElement>(null);
  useFocusFirstError(formRef, errors);
  const [problem, setProblem] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const local: Record<string, string> = {};
    if (!name.trim()) local.name = "Enter your name.";
    if (!phone.trim()) local.phone = "Enter the phone number Way Out should call with ride offers.";
    if (!place) local.address = "Pick your address from the list.";
    setErrors(local);
    setProblem(null);
    if (Object.keys(local).length || !place) return;
    setSending(true);
    try {
      onSent(
        await api.applyToDrive({ name: name.trim(), phone: usPhone(phone), seats, wheelchair, ...place, consent }),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // Already applied (another tab, or a double tap): show that application.
        const latest = await api.myDriverApplication().catch(() => null);
        if (latest) return onSent(latest);
      }
      setErrors(fieldText(err));
      setProblem(errorText(err, "send your application", SHOWN));
    } finally {
      setSending(false);
    }
  }

  return (
    <form ref={formRef} onSubmit={send} noValidate className="space-y-7">
      <Field label="Your name" hint="Operators see this name next to your car on their map." error={errors.name}>
        {({ id, describedBy, invalid }) => (
          <input
            id={id}
            autoComplete="name"
            aria-describedby={describedBy}
            aria-invalid={invalid}
            aria-required
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={INPUT}
          />
        )}
      </Field>
      <Field
        label="Phone number"
        hint="A US number. We use it to reach you about your application."
        error={errors.phone}
      >
        {({ id, describedBy, invalid }) => (
          <input
            id={id}
            type="tel"
            inputMode="tel"
            autoComplete="tel-national"
            placeholder="(480) 555-0100"
            aria-describedby={describedBy}
            aria-invalid={invalid}
            aria-required
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            className={INPUT}
          />
        )}
      </Field>
      <Stepper
        label="Seats for riders"
        hint="Not counting the driver's seat."
        value={seats}
        min={1}
        max={8}
        onChange={setSeats}
        error={errors.seats}
      />
      <CheckRow checked={wheelchair} onChange={setWheelchair}>
        My car has room for a wheelchair
      </CheckRow>
      <AddressSearch
        label="Where you'll drive from"
        error={errors.address ?? errors.lon ?? errors.lat}
        onPick={(address, lon, lat) => setPlace({ address, lon, lat })}
        onClear={() => setPlace(null)}
      />
      <ConsentFields value={consent} onChange={setConsent} />
      {problem && <Notice tone="error">{problem}</Notice>}
      <button type="submit" disabled={sending} className="btn btn-primary btn-lg w-full text-base sm:w-auto">
        {sending ? "Sending…" : "Apply to drive"}
      </button>
    </form>
  );
}

/** Calls and texts on a sent application: each switch saves at once (no extra button), and goes back if it fails. */
function DriverConsent({ app, onChanged }: { app: DriverApplication; onChanged: (a: DriverApplication) => void }) {
  const [value, setValue] = useState<Consent>({ calls: !!app.consent?.calls, texts: !!app.consent?.texts });
  const [state, setState] = useState<{ kind: "saving" | "saved" } | { kind: "error"; text: string } | null>(null);
  async function change(next: Consent) {
    const before = value;
    setValue(next);
    setState({ kind: "saving" });
    try {
      onChanged(await api.changeDriverConsent(next));
      setState({ kind: "saved" });
    } catch (err) {
      setValue(before);
      setState({ kind: "error", text: errorText(err, "change how Way Out can reach you") });
    }
  }
  return (
    <div className="space-y-3 border-t border-line pt-5">
      <ConsentFields value={value} onChange={(c) => void change(c)} />
      <div aria-live="polite">
        {state?.kind === "saving" && <p className="text-base text-muted">Saving…</p>}
        {state?.kind === "saved" && <Notice tone="done">Saved.</Notice>}
        {state?.kind === "error" && <Notice tone="error">{state.text}</Notice>}
      </div>
    </div>
  );
}

function Sent({
  app,
  me,
  onChanged,
}: {
  app: DriverApplication;
  me: Me | null;
  onChanged: (a: DriverApplication) => void;
}) {
  const approved = app.status === "approved";
  const href = me?.role === "driver" ? "/driver" : "/welcome?next=/driver";
  return (
    <section className="card space-y-5 p-5 sm:p-7">
      <div role="status" className="flex items-start gap-4">
        <span
          className={`grid h-12 w-12 shrink-0 place-items-center rounded-full border border-current/30 bg-current/10 ${approved ? "text-out" : "text-accent"}`}
        >
          <svg viewBox="0 0 24 24" className="h-6 w-6" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            {approved ? (
              <path d="M5 12.5l4.5 4.5L19 7.5" strokeLinecap="round" strokeLinejoin="round" />
            ) : (
              <path d="M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z" strokeLinecap="round" strokeLinejoin="round" />
            )}
          </svg>
        </span>
        <div className="min-w-0">
          <h2 className="display text-2xl text-ink">{approved ? "You're approved to drive" : "Application sent"}</h2>
          <p className="mt-1.5 text-base text-muted">
            {approved
              ? "Open the driver page to go on duty and get ride offers."
              : "An operator will review it. Check back here for the answer."}
          </p>
        </div>
      </div>
      <dl className="divide-y divide-line border-t border-line">
        {(
          [
            ["Name", app.name],
            ["Seats", `${app.seats} for riders${app.wheelchair ? ", plus room for a wheelchair" : ""}`],
            ["Drives from", app.address],
          ] as const
        ).map(([k, v]) => (
          <div key={k} className="grid grid-cols-[7.5rem_1fr] gap-3 py-3 text-base">
            <dt className="text-muted">{k}</dt>
            <dd className="min-w-0 break-words text-ink">{v}</dd>
          </div>
        ))}
      </dl>
      <DriverConsent app={app} onChanged={onChanged} />
      {approved ? (
        <a href={href} className="btn btn-primary btn-lg min-h-12 w-full text-base sm:w-auto">
          Open the driver page
        </a>
      ) : (
        <Link
          href="/me"
          className="inline-flex min-h-12 items-center text-base font-medium text-accent underline underline-offset-4"
        >
          Back to your household
        </Link>
      )}
    </section>
  );
}

export function DriveApplication() {
  const [app, setApp] = useState<DriverApplication | null | undefined>(undefined);
  const [me, setMe] = useState<Me | null>(null);
  const [loadError, setLoadError] = useState(false);

  const load = useCallback(async () => {
    try {
      const [a, m] = await Promise.all([api.myDriverApplication(), api.me()]);
      setApp(a);
      setMe(m);
      setLoadError(false);
    } catch {
      setLoadError(true);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const showForm = app === null || app?.status === "rejected";

  return (
    <>
      <AppHeader nav={false} large />
      <main className="min-h-dvh">
        <div className="mx-auto max-w-2xl space-y-6 px-4 pt-8 pb-16 sm:px-6 sm:pt-12">
          <header className="space-y-2">
            <h1 className="display text-[2rem] text-ink sm:text-[2.5rem]">Drive for Way Out</h1>
            {showForm && (
              <p className="text-base text-muted sm:text-lg">
                During a wildfire evacuation, Way Out offers you rides for neighbors who can&rsquo;t drive themselves
                out. You choose which rides to accept.
              </p>
            )}
          </header>
          {loadError && app === undefined ? (
            <Notice tone="error">
              Couldn&rsquo;t load your application. Check your connection, then{" "}
              <button type="button" className="font-medium underline underline-offset-4" onClick={() => void load()}>
                try again
              </button>
              .
            </Notice>
          ) : app === undefined ? (
            <div
              role="status"
              aria-label="Loading your application"
              className="h-64 animate-pulse rounded-[1.25rem] bg-panel-2"
            />
          ) : showForm ? (
            <>
              {app?.status === "rejected" && (
                <Notice tone="info">Your last application wasn&rsquo;t approved. You can apply again.</Notice>
              )}
              <div className="card p-5 sm:p-7">
                <ApplyForm onSent={setApp} />
              </div>
            </>
          ) : (
            <Sent app={app!} me={me} onChanged={setApp} />
          )}
        </div>
      </main>
    </>
  );
}
