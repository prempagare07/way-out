"use client";

/**
 * Permission for automated calls and texts. The wording is fixed: the API stores which version a person agreed
 * to (`consent.textVersion`, api/models/account.py CONSENT_TEXT_VERSION). Change a word here → bump both.
 */
import { useId } from "react";
import { CheckRow } from "@/components/form";
import type { Consent } from "@/lib/api";

export const CONSENT_TEXT_VERSION = "2026-12-v1";

export const CONSENT_TEXT = {
  calls: "Call me about evacuations",
  texts: "Text me about evacuations",
  terms:
    "These are automated calls and texts from Way Out about evacuations near this address. Way Out is not an official emergency service: always follow orders from fire and police, and call 911 in an emergency. You can turn calls and texts off here at any time.",
} as const;

export function ConsentFields({ value, onChange }: { value: Consent; onChange: (c: Consent) => void }) {
  const id = useId();
  return (
    <fieldset className="space-y-3">
      <legend className="mb-1.5 text-base font-medium text-ink">How Way Out can reach you</legend>
      <p id={`${id}-terms`} className="text-base text-muted">
        {CONSENT_TEXT.terms}
      </p>
      <CheckRow checked={value.calls} onChange={(calls) => onChange({ ...value, calls })} describedBy={`${id}-terms`}>
        {CONSENT_TEXT.calls}
      </CheckRow>
      <CheckRow checked={value.texts} onChange={(texts) => onChange({ ...value, texts })} describedBy={`${id}-terms`}>
        {CONSENT_TEXT.texts}
      </CheckRow>
      {!value.calls && (
        <p className="text-base text-muted">
          With calls off, Way Out won&rsquo;t call this number, even during an evacuation.
        </p>
      )}
    </fieldset>
  );
}
