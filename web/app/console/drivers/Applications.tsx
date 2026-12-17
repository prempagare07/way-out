"use client";

/**
 * /console/drivers: applications to drive, oldest first. Approve makes the person a driver with their own car
 * (POST /drivers/applications/{id}/approve); Reject asks once more, and they may apply again.
 */
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { errorText, Notice } from "@/components/form";
import { AppHeader } from "@/components/ui";
import { api, ApiError, type DriverApplication } from "@/lib/api";

function since(iso: string): string {
  const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60_000));
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const h = Math.round(min / 60);
  if (h < 48) return `${h} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

// "taken": another operator decided it first (409); the list is reloaded.
type Outcome = { kind: "approved" | "rejected" | "taken" } | { kind: "error"; text: string };

function Row({
  app,
  outcome,
  setOutcome,
  onConflict,
}: {
  app: DriverApplication;
  outcome: Outcome | undefined;
  setOutcome: (o: Outcome | undefined) => void;
  onConflict: () => void;
}) {
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [confirming, setConfirming] = useState(false);

  async function decide(kind: "approve" | "reject") {
    setBusy(kind);
    setOutcome(undefined);
    try {
      if (kind === "approve") await api.approveApplication(app.id);
      else await api.rejectApplication(app.id);
      setOutcome({ kind: kind === "approve" ? "approved" : "rejected" });
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setOutcome({ kind: "taken" });
        onConflict();
        return;
      }
      setOutcome({
        kind: "error",
        text: errorText(err, kind === "approve" ? "approve this application" : "reject this application"),
      });
    } finally {
      setBusy(null);
      setConfirming(false);
    }
  }

  const decided = outcome && outcome.kind !== "error";
  const btn = "btn min-h-12 px-5 text-base";
  return (
    <li className="card p-5">
      <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
        <div className="min-w-0 space-y-1">
          <h2 className="text-lg font-semibold tracking-[-0.01em] text-ink">{app.name}</h2>
          <p className="break-words text-base text-ink">{app.address}</p>
          <p className="text-base text-muted">
            {app.seats} {app.seats === 1 ? "seat" : "seats"} for riders
            {app.wheelchair ? ", room for a wheelchair" : ""}. Calls {app.consent?.calls ? "on" : "off"}, texts{" "}
            {app.consent?.texts ? "on" : "off"}. Applied {since(app.createdAt)}.
          </p>
        </div>
        {!decided && (
          <div className="flex shrink-0 flex-wrap gap-2">
            {confirming ? (
              <div role="group" aria-labelledby={`${app.id}-confirm`} className="flex flex-wrap items-center gap-2">
                <p id={`${app.id}-confirm`} className="w-full text-base text-ink md:text-right">
                  Reject this application? {app.name} can apply again.
                </p>
                <button type="button" className={btn} disabled={!!busy} onClick={() => void decide("reject")} autoFocus>
                  {busy === "reject" ? "Rejecting…" : "Reject application"}
                </button>
                <button type="button" className={btn} disabled={!!busy} onClick={() => setConfirming(false)}>
                  Keep it
                </button>
              </div>
            ) : (
              <>
                <button
                  type="button"
                  className={`${btn} border-accent/60 font-semibold text-accent hover:border-accent`}
                  disabled={!!busy}
                  onClick={() => void decide("approve")}
                >
                  {busy === "approve" ? "Approving…" : "Approve"}
                </button>
                <button type="button" className={btn} disabled={!!busy} onClick={() => setConfirming(true)}>
                  Reject
                </button>
              </>
            )}
          </div>
        )}
      </div>
      <div aria-live="polite">
        {outcome && (
          <div className="mt-4">
            {outcome.kind === "approved" ? (
              <Notice tone="done">
                Approved. {app.name} becomes a driver the next time they open Way Out, and their car is on the map.
              </Notice>
            ) : outcome.kind === "rejected" ? (
              <Notice tone="info">Rejected. {app.name} can apply again.</Notice>
            ) : outcome.kind === "taken" ? (
              <Notice tone="info">Another operator already decided this application. The list is up to date.</Notice>
            ) : (
              <Notice tone="error">{outcome.kind === "error" ? outcome.text : null}</Notice>
            )}
          </div>
        )}
      </div>
    </li>
  );
}

export function Applications() {
  const [apps, setApps] = useState<DriverApplication[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [truncated, setTruncated] = useState(false); // more than the API's 500 waiting
  // What happened to each application on this screen; decided ones stay listed with their outcome.
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({});
  const outcomesRef = useRef(outcomes); // read by load() without making it change on every decision

  const load = useCallback(async () => {
    setProblem(null);
    try {
      const { applications: pending, truncated: cut } = await api.driverApplications("pending");
      setTruncated(cut);
      // Keep rows decided here (they've left the pending list) so their outcome stays on screen.
      setApps((prev) => {
        const ids = new Set(pending.map((a) => a.id));
        const kept = (prev ?? []).filter((a) => !ids.has(a.id) && outcomesRef.current[a.id]);
        return [...pending, ...kept].sort((a, b) => a.createdAt.localeCompare(b.createdAt));
      });
    } catch (err) {
      setProblem(errorText(err, "load the applications"));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const decided = (id: string) => {
    const o = outcomes[id];
    return !!o && o.kind !== "error";
  };
  const waiting = apps ? apps.filter((a) => !decided(a.id)).length : 0;

  return (
    <>
      <AppHeader />
      <main className="min-h-dvh">
        <div className="mx-auto max-w-4xl px-4 pt-8 pb-16 sm:px-6 sm:pt-12">
          <Link
            href="/console"
            className="inline-flex min-h-12 items-center text-base font-medium text-accent underline underline-offset-4"
          >
            Back to the console
          </Link>
          <h1 className="display mt-2 text-[2rem] text-ink sm:text-[2.5rem]">Driver applications</h1>
          <p className="mt-2 text-base text-muted" aria-live="polite">
            {apps === null
              ? "Loading…"
              : waiting === 0
                ? "Nothing waiting for review."
                : `${waiting} waiting for review, oldest first. Approving gives the person the driver role and adds their car to the map.`}
          </p>
          {truncated && (
            <p className="mt-1 text-sm text-muted">
              Showing the oldest 500 waiting.
            </p>
          )}
          <div className="mt-6">
            {problem ? (
              <Notice tone="error">
                {problem}{" "}
                <button type="button" className="font-medium underline underline-offset-4" onClick={() => void load()}>
                  Try again
                </button>
              </Notice>
            ) : apps === null ? (
              <div
                role="status"
                aria-label="Loading applications"
                className="h-40 animate-pulse rounded-[1.25rem] bg-panel-2"
              />
            ) : apps.length === 0 ? (
              <p className="card p-6 text-base text-muted">
                When someone applies to drive from their account, their application shows up here.
              </p>
            ) : (
              <ul className="space-y-3">
                {apps.map((a) => (
                  <Row
                    key={a.id}
                    app={a}
                    outcome={outcomes[a.id]}
                    setOutcome={(o) =>
                      setOutcomes((all) => {
                        const next = { ...all };
                        if (o) next[a.id] = o;
                        else delete next[a.id];
                        outcomesRef.current = next;
                        return next;
                      })
                    }
                    onConflict={() => void load()}
                  />
                ))}
              </ul>
            )}
          </div>
        </div>
      </main>
    </>
  );
}
