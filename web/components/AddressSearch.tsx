"use client";

/**
 * Type an address, pick it from the suggestions (OpenStreetMap data via Photon, searched from the browser;
 * US addresses only). Picking one calls `onPick(address, lon, lat)`; typing again after a pick calls `onClear`.
 * A combobox: arrow keys move through the list, Enter picks, Escape closes.
 */
import { useEffect, useId, useRef, useState } from "react";
import { FieldError, INPUT } from "@/components/form";

type Hit = { key: string; address: string; lon: number; lat: number };
const PHOTON = process.env.NEXT_PUBLIC_GEOCODER || "https://photon.komoot.io/api/";

function label(p: Record<string, string | undefined>): string {
  const street = [p.housenumber, p.street ?? p.name].filter(Boolean).join(" ");
  return [street || p.name, p.city ?? p.town ?? p.district, p.state, p.postcode].filter(Boolean).join(", ");
}

export function AddressSearch({
  onPick,
  onClear,
  initial = "",
  label: fieldLabel = "Home address",
  error,
  disabled,
}: {
  onPick: (address: string, lon: number, lat: number) => void;
  onClear?: () => void;
  initial?: string;
  label?: string;
  error?: string;
  disabled?: boolean;
}) {
  const [q, setQ] = useState(initial);
  const [picked, setPicked] = useState(initial);
  const [hits, setHits] = useState<Hit[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [state, setState] = useState<"idle" | "loading" | "none" | "offline">("idle");
  const id = useId();
  const listId = `${id}-list`;
  const seq = useRef(0);

  useEffect(() => {
    const text = q.trim();
    // Every change bumps the sequence, so an answer for older text (or from before a pick) is never shown.
    const n = ++seq.current;
    if (text === picked || text.length < 4) {
      setHits([]);
      setOpen(false);
      setState("idle");
      return;
    }
    const abort = new AbortController();
    const t = setTimeout(async () => {
      setState("loading");
      try {
        const r = await fetch(`${PHOTON}?q=${encodeURIComponent(text)}&limit=8&lang=en`, { signal: abort.signal });
        if (!r.ok) throw new Error(`geocoder ${r.status}`);
        const j = (await r.json()) as {
          features: { geometry: { coordinates: [number, number] }; properties: Record<string, string> }[];
        };
        if (n !== seq.current) return;
        const found = j.features
          .filter((f) => (f.properties.countrycode ?? "").toUpperCase() === "US")
          .slice(0, 6)
          .map((f, i) => ({
            key: `${i}-${f.geometry.coordinates.join(",")}`,
            address: label(f.properties),
            lon: f.geometry.coordinates[0],
            lat: f.geometry.coordinates[1],
          }));
        setHits(found);
        setActive(0);
        setOpen(true);
        setState(found.length ? "idle" : "none");
      } catch {
        if (!abort.signal.aborted && n === seq.current) setState("offline");
      }
    }, 350);
    return () => {
      clearTimeout(t);
      abort.abort(); // typing on (or picking) cancels the lookup still in flight
    };
  }, [q, picked]);

  function pick(h: Hit) {
    setQ(h.address);
    setPicked(h.address);
    setOpen(false);
    onPick(h.address, h.lon, h.lat);
  }

  const expanded = open && hits.length > 0;
  const status =
    state === "loading"
      ? "Looking up addresses…"
      : state === "none"
        ? "No US address matches that. Add the street number and town."
        : state === "offline"
          ? "Address lookup isn't working right now. Try again in a minute."
          : expanded
            ? `${hits.length} addresses found. Use the arrow keys to choose, Enter to pick.`
            : picked && q.trim() === picked
              ? ""
              : q.trim()
                ? "Pick your address from the list."
                : "Start typing, then pick your address from the list.";

  return (
    <div className="relative">
      <label htmlFor={id} className="mb-1.5 block text-base font-medium text-ink">
        {fieldLabel}
      </label>
      <input
        id={id}
        role="combobox"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={expanded && hits[active] ? `${listId}-${active}` : undefined}
        aria-describedby={`${id}-status${error ? ` ${id}-err` : ""}`}
        aria-invalid={!!error}
        aria-required
        autoComplete="street-address"
        disabled={disabled}
        placeholder="Street number, street, town"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          if (picked) {
            setPicked("");
            onClear?.();
          }
        }}
        onFocus={() => hits.length && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onKeyDown={(e) => {
          if (e.key === "Escape") return setOpen(false);
          if (!hits.length) return;
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setOpen(true);
            setActive((a) => (open ? (a + 1) % hits.length : a));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => (a - 1 + hits.length) % hits.length);
          } else if (e.key === "Enter" && expanded) {
            e.preventDefault();
            pick(hits[active]);
          }
        }}
        className={INPUT}
      />
      {expanded && (
        <ul
          id={listId}
          role="listbox"
          aria-label="Matching addresses"
          className="card absolute inset-x-0 z-20 mt-1 overflow-hidden rounded-2xl! py-1 shadow-[var(--shadow-float)]"
        >
          {hits.map((h, i) => (
            <li
              key={h.key}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault();
                pick(h);
              }}
              onMouseEnter={() => setActive(i)}
              className={`flex min-h-12 cursor-pointer items-center px-4 py-2 text-base text-ink ${i === active ? "bg-accent/12" : ""}`}
            >
              {h.address}
            </li>
          ))}
        </ul>
      )}
      <p id={`${id}-status`} className="mt-1.5 text-base text-muted" aria-live="polite">
        {error ? "" : status}
      </p>
      <FieldError id={`${id}-err`} text={error} />
    </div>
  );
}
