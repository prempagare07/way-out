"use client";

/** A resident's own household: address, who lives there, who needs help moving, phone, and call/text consent. */
import { useId, useRef, useState } from "react";
import { AddressSearch } from "@/components/AddressSearch";
import { ConsentFields } from "@/components/ConsentFields";
import {
  errorText,
  Field,
  FieldError,
  fieldText,
  INPUT,
  Notice,
  Stepper,
  usPhone,
  useFocusFirstError,
} from "@/components/form";
import { api, type Consent, type Mobility, type MyHousehold } from "@/lib/api";

type Need = Exclude<Mobility, "walks">;
const NEEDS: { key: Need; label: string }[] = [
  { key: "walker", label: "Uses a walker or cane" },
  { key: "manual_wheelchair", label: "Uses a manual wheelchair" },
  { key: "power_wheelchair", label: "Uses a power wheelchair" },
  { key: "bedbound", label: "Can't get out of bed without help" },
];

// The fields this form marks with their own error (the rest of a 422 is said in the summary).
const SHOWN = ["address", "lon", "lat", "people", "mobility", "phone"] as const;

function countNeeds(m: Mobility[] = []): Record<Need, number> {
  const c = { walker: 0, manual_wheelchair: 0, power_wheelchair: 0, bedbound: 0 };
  for (const x of m) if (x !== "walks") c[x] += 1;
  return c;
}

export function HouseholdForm({
  initial,
  onSaved,
  onCancel,
}: {
  initial: MyHousehold | null;
  onSaved: (h: MyHousehold) => void;
  onCancel?: () => void;
}) {
  const coords = initial?.location?.coordinates;
  const [place, setPlace] = useState<{ address: string; lon: number; lat: number } | null>(
    initial && coords ? { address: initial.address, lon: coords[0], lat: coords[1] } : null,
  );
  const [people, setPeople] = useState(initial?.people ?? 1);
  const [needs, setNeeds] = useState(() => countNeeds(initial?.mobility));
  const [phone, setPhone] = useState("");
  const [consent, setConsent] = useState<Consent>({
    calls: initial?.consent?.calls ?? false,
    texts: initial?.consent?.texts ?? false,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const formRef = useRef<HTMLFormElement>(null);
  useFocusFirstError(formRef, errors);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const mobilityErrId = useId();
  const needTotal = Object.values(needs).reduce((a, b) => a + b, 0);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const local: Record<string, string> = {};
    if (!place) local.address = "Pick your address from the list.";
    // After the first save the phone may stay blank: the API keeps the number it has.
    if (!initial && !phone.trim()) local.phone = "Enter the phone number Way Out should call.";
    if (needTotal > people)
      local.mobility = `That's ${needTotal} people needing help, but ${people} in the household. Fix one of the numbers.`;
    setErrors(local);
    setProblem(null);
    if (Object.keys(local).length || !place) return;
    setSaving(true);
    try {
      const mobility = NEEDS.flatMap((n) => Array<Mobility>(needs[n.key]).fill(n.key));
      const saved = await api.saveHousehold({
        ...place,
        people,
        mobility,
        ...(phone.trim() ? { phone: usPhone(phone) } : {}),
        consent,
      });
      setPhone("");
      onSaved(saved);
    } catch (err) {
      setErrors(fieldText(err));
      setProblem(errorText(err, "save your household", SHOWN));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form ref={formRef} onSubmit={save} noValidate className="space-y-7">
      <AddressSearch
        initial={place?.address}
        error={errors.address ?? errors.lon ?? errors.lat}
        onPick={(address, lon, lat) => setPlace({ address, lon, lat })}
        onClear={() => setPlace(null)}
      />

      <Stepper
        label="People who live here"
        value={people}
        min={1}
        max={30}
        onChange={setPeople}
        error={errors.people}
      />

      <fieldset
        className="space-y-4"
        aria-describedby={errors.mobility ? mobilityErrId : undefined}
        aria-invalid={errors.mobility ? true : undefined}
        tabIndex={errors.mobility ? -1 : undefined}
      >
        <legend className="mb-1 text-base font-medium text-ink">Does anyone need help moving?</legend>
        <p className="text-base text-muted">
          So Way Out sends a car that fits. Leave these at 0 if everyone can walk to a car.
        </p>
        {NEEDS.map((n) => (
          <Stepper
            key={n.key}
            label={n.label}
            value={needs[n.key]}
            min={0}
            max={people}
            onChange={(v) => setNeeds((c) => ({ ...c, [n.key]: v }))}
          />
        ))}
        <FieldError id={mobilityErrId} text={errors.mobility} />
      </fieldset>

      <Field
        label="Phone number"
        hint={
          initial
            ? "Leave blank to keep the number you gave us. To keep it private, Way Out never shows it back."
            : "A US number. This is the number Way Out calls about evacuations."
        }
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
            aria-required={!initial}
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            className={INPUT}
          />
        )}
      </Field>

      <ConsentFields value={consent} onChange={setConsent} />

      {problem && <Notice tone="error">{problem}</Notice>}

      <div className="flex flex-col gap-3 sm:flex-row-reverse sm:justify-start">
        <button type="submit" disabled={saving} className="btn btn-primary btn-lg w-full sm:w-auto">
          {saving ? "Saving…" : initial ? "Save changes" : "Save my household"}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className="btn btn-lg w-full sm:w-auto">
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
