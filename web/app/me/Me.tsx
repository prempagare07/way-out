"use client";

/**
 * /me: a resident's (or driver's) own household. Before it's saved, the one job is "Save my household". After,
 * the screen leads with where things stand, live from /live (`household.updated`, `request.updated`), in words
 * and an icon, never color alone. The status never promises a ride before a driver has accepted one.
 */
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { HouseholdForm } from "./HouseholdForm";
import { Notice } from "@/components/form";
import { AppHeader } from "@/components/ui";
import { api, type Me as MeInfo, type Mobility, type MyHousehold } from "@/lib/api";
import { useLive } from "@/lib/live";

type Tone = "safe" | "help" | "info";
type Status = { tone: Tone; icon: "check" | "car" | "phone" | "home" | "pause"; title: string; detail: string };

const WAITING = new Set(["received", "approved", "reassigning"]);

/** Where this household stands, from the latest request and the household's own fields. */
export function statusFor(h: MyHousehold, request: Record<string, unknown> | undefined): Status {
  if (h.safeAt)
    return {
      tone: "safe",
      icon: "check",
      title: "You're at a shelter",
      detail: "A Way Out driver dropped you off. You're marked safe.",
    };
  const rs = request ? String(request.status) : null;
  if (rs === "arrived")
    return {
      tone: "safe",
      icon: "car",
      title: "You've been picked up",
      detail: "Your driver is taking you to a shelter.",
    };
  if (rs === "en_route")
    return {
      tone: "info",
      icon: "car",
      title: "Your driver is on the way",
      detail: "Be ready at the door with what you need to take.",
    };
  if (rs === "driver_accepted")
    return {
      tone: "info",
      icon: "car",
      title: "A driver accepted your ride",
      detail: "Way Out will call you when they're on the way.",
    };
  if (rs && WAITING.has(rs))
    return {
      tone: "help",
      icon: "car",
      title: "You asked for a ride",
      detail: "Way Out is looking for a driver and will call you when one accepts. Keep your phone with you.",
    };
  if (h.role === "left")
    return {
      tone: "safe",
      icon: "check",
      title: "You told us you've left",
      detail: "Way Out won't send a car to this address.",
    };
  if (h.role === "stay")
    return {
      tone: "info",
      icon: "home",
      title: "You told us you're staying",
      detail: "If that changes, call 911 or ask Way Out for a ride when it calls.",
    };
  if (h.reach === "ringing" || h.reach === "in_call")
    return {
      tone: "info",
      icon: "phone",
      title: "Way Out is calling you now",
      detail: "Answer the call to ask for a ride or say you're leaving.",
    };
  if (h.reach === "texted")
    return {
      tone: "info",
      icon: "phone",
      title: "Way Out texted you",
      detail: "Reply to the text, or answer when Way Out calls.",
    };
  if (h.reach === "unreachable" || h.reach === "door_check" || h.reach?.startsWith("retry"))
    return {
      tone: "info",
      icon: "phone",
      title: "Way Out couldn't reach you",
      detail: "Answer calls from Way Out. If your number has changed, edit your household.",
    };
  if (h.consent && !h.consent.calls)
    return {
      tone: "info",
      icon: "pause",
      title: "Calls are off",
      detail: "Way Out won't call you about evacuations. Edit your household to turn calls on.",
    };
  return {
    tone: "info",
    icon: "home",
    title: "You're signed up",
    detail: "When an evacuation warning covers your address, Way Out calls you to ask if you need a ride.",
  };
}

const ICONS: Record<Status["icon"], React.ReactNode> = {
  check: <path d="M5 12.5l4.5 4.5L19 7.5" strokeLinecap="round" strokeLinejoin="round" />,
  car: (
    <>
      <path d="M3.5 16.5v-4l2.2-5h12.6l2.2 5v4z" strokeLinejoin="round" />
      <circle cx="7.5" cy="16.5" r="1.8" />
      <circle cx="16.5" cy="16.5" r="1.8" />
    </>
  ),
  phone: (
    <path
      d="M6.5 3.5h3l1.5 4.5-2 1.5a11 11 0 0 0 5.5 5.5l1.5-2 4.5 1.5v3a2 2 0 0 1-2 2A16.5 16.5 0 0 1 4.5 5.5a2 2 0 0 1 2-2z"
      strokeLinejoin="round"
    />
  ),
  home: <path d="M4 11.5 12 4.5l8 7M6.5 10v9.5h11V10" strokeLinecap="round" strokeLinejoin="round" />,
  pause: <path d="M9 6v12M15 6v12" strokeLinecap="round" />,
};
const TONE: Record<Tone, string> = { safe: "text-out", help: "text-fire", info: "text-accent" };

function StatusPanel({ s }: { s: Status }) {
  return (
    <section aria-labelledby="status-title" className="card p-5 sm:p-6">
      <div role="status" aria-live="polite" className="flex items-start gap-4">
        <span
          className={`grid h-12 w-12 shrink-0 place-items-center rounded-full border border-current/30 bg-current/10 ${TONE[s.tone]}`}
        >
          <svg viewBox="0 0 24 24" className="h-6 w-6" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            {ICONS[s.icon]}
          </svg>
        </span>
        <div className="min-w-0">
          <h2 id="status-title" className="display text-2xl text-ink sm:text-[1.75rem]">
            {s.title}
          </h2>
          <p className="mt-1.5 text-base text-muted">{s.detail}</p>
        </div>
      </div>
    </section>
  );
}

const NEED_TEXT: Record<Exclude<Mobility, "walks">, string> = {
  walker: "walker or cane",
  manual_wheelchair: "manual wheelchair",
  power_wheelchair: "power wheelchair",
  bedbound: "can't get out of bed",
};

function Summary({ h, onEdit }: { h: MyHousehold; onEdit: () => void }) {
  const needs = (h.mobility ?? []).filter((m): m is Exclude<Mobility, "walks"> => m !== "walks");
  const counted = Object.entries(
    needs.reduce<Record<string, number>>((acc, m) => ({ ...acc, [NEED_TEXT[m]]: (acc[NEED_TEXT[m]] ?? 0) + 1 }), {}),
  ).map(([t, n]) => `${n} ${t}`);
  const rows: [string, string][] = [
    ["Address", h.address],
    ["People", String(h.people ?? 1)],
    ["Help moving", counted.length ? counted.join(", ") : "Everyone can walk to a car"],
    ["Calls", h.consent?.calls ? "On" : "Off"],
    ["Texts", h.consent?.texts ? "On" : "Off"],
  ];
  return (
    <section aria-labelledby="hh-title" className="card p-5 sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <h2 id="hh-title" className="text-lg font-semibold tracking-[-0.01em] text-ink">
          Details
        </h2>
        <button type="button" onClick={onEdit} className="btn min-h-12 px-5 text-base">
          Edit
        </button>
      </div>
      <dl className="mt-3 divide-y divide-line">
        {rows.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[7.5rem_1fr] gap-3 py-3 text-base">
            <dt className="text-muted">{k}</dt>
            <dd className="min-w-0 break-words text-ink">{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function DriverNote({ me, primary }: { me: MeInfo; primary: boolean }) {
  const app = me.driverApplication;
  if (app === "approved") {
    // A new driver's session still says "resident" until it refreshes; /welcome refreshes it, then opens /driver.
    const href = me.role === "driver" ? "/driver" : "/welcome?next=/driver";
    return (
      <section
        aria-label="Driving"
        className="card flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6"
      >
        <p className="text-base text-ink">You&rsquo;re approved to drive.</p>
        <a href={href} className={`btn btn-lg min-h-12 text-base ${primary ? "btn-primary" : ""}`}>
          Open the driver page
        </a>
      </section>
    );
  }
  const text =
    app === "pending"
      ? "Your application to drive is waiting for an operator to review it."
      : app === "rejected"
        ? "Your application to drive wasn't approved."
        : "Have a car with a spare seat? Neighbors drive neighbors out.";
  return (
    <section aria-label="Driving" className="flex flex-col gap-2 px-1 sm:flex-row sm:items-center sm:justify-between">
      <p className="text-base text-muted">{text}</p>
      {app !== "pending" && (
        <Link
          href="/me/drive"
          className="inline-flex min-h-12 items-center text-base font-medium text-accent underline underline-offset-4"
        >
          {app === "rejected" ? "Apply again" : "Apply to drive"}
        </Link>
      )}
      {app === "pending" && (
        <Link
          href="/me/drive"
          className="inline-flex min-h-12 items-center text-base font-medium text-accent underline underline-offset-4"
        >
          See your application
        </Link>
      )}
    </section>
  );
}

export function Me() {
  const connect = useLive((s) => s.connect);
  const ready = useLive((s) => s.ready);
  const liveHouseholds = useLive((s) => s.households);
  const liveRequests = useLive((s) => s.requests);
  const [me, setMe] = useState<MeInfo | null>(null);
  const [saved, setSaved] = useState<MyHousehold | null | undefined>(undefined); // undefined = loading
  const [loadError, setLoadError] = useState(false);
  const [editing, setEditing] = useState(false);
  const [justSaved, setJustSaved] = useState(false);

  useEffect(() => connect(), [connect]);

  const load = useCallback(async () => {
    try {
      const [m, h] = await Promise.all([api.me(), api.myHousehold()]);
      setMe(m);
      setSaved(h);
      setLoadError(false);
    } catch {
      setLoadError(true);
    }
  }, []);
  // On open, and again on each /live sign-in (`ready`), so nothing changed while away is missed.
  useEffect(() => {
    void load();
  }, [load, ready]);

  // The saved household with whatever /live has sent since.
  const household = useMemo(() => {
    if (!saved) return saved;
    const live = liveHouseholds[saved.id] as Partial<MyHousehold> | undefined;
    return live ? { ...saved, ...live } : saved;
  }, [saved, liveHouseholds]);
  // The open request GET /me/household gave (so a reload still shows the ride), then whatever /live has sent
  // since: a live copy of the same request replaces it, and the newest wins.
  const request = useMemo(() => {
    if (!household) return undefined;
    const seeded = saved?.request;
    const live = Object.values(liveRequests).filter((r) => r.householdId === household.id && !r.dupOf);
    const all: Record<string, unknown>[] =
      seeded && !liveRequests[seeded.id] ? [{ ...seeded, householdId: household.id }, ...live] : live;
    return all.sort((a, b) => String(b.updatedAt ?? "").localeCompare(String(a.updatedAt ?? "")))[0];
  }, [household, saved, liveRequests]);

  return (
    <>
      <AppHeader nav={false} large />
      <main className="min-h-dvh">
        <div className="mx-auto max-w-2xl space-y-6 px-4 pt-8 pb-16 sm:px-6 sm:pt-12">
          {loadError && saved === undefined ? (
            <Notice tone="error">
              Couldn&rsquo;t load your household. Check your connection, then{" "}
              <button type="button" className="font-medium underline underline-offset-4" onClick={() => void load()}>
                try again
              </button>
              .
            </Notice>
          ) : saved === undefined ? (
            <div role="status" aria-label="Loading your household" className="space-y-4">
              <div className="h-10 w-2/3 animate-pulse rounded-2xl bg-panel-2" />
              <div className="h-40 animate-pulse rounded-[1.25rem] bg-panel-2" />
            </div>
          ) : !household || editing ? (
            <>
              <header className="space-y-2">
                <h1 className="display text-[2rem] text-ink sm:text-[2.5rem]">
                  {household ? "Edit your household" : "Your household"}
                </h1>
                {!household && (
                  <p className="text-base text-muted sm:text-lg">
                    Tell Way Out where you live and who&rsquo;s there. During a wildfire evacuation, Way Out calls to
                    ask if you need a ride out, and finds a driver if you do.
                  </p>
                )}
              </header>
              <div className="card p-5 sm:p-7">
                <HouseholdForm
                  initial={household ?? null}
                  onCancel={household ? () => setEditing(false) : undefined}
                  onSaved={(h) => {
                    setSaved(h);
                    setEditing(false);
                    setJustSaved(true);
                    void api.me().then(setMe, () => undefined);
                  }}
                />
              </div>
            </>
          ) : (
            <>
              <h1 className="display text-[2rem] text-ink sm:text-[2.5rem]">Your household</h1>
              {justSaved && <Notice tone="done">Household saved.</Notice>}
              <StatusPanel s={statusFor(household, request)} />
              {me && <DriverNote me={me} primary />}
              <Summary
                h={household}
                onEdit={() => {
                  setJustSaved(false);
                  setEditing(true);
                }}
              />
            </>
          )}
          {me && !household && saved !== undefined && !editing && me.driverApplication === "approved" && (
            <DriverNote me={me} primary={false} />
          )}
        </div>
      </main>
    </>
  );
}
