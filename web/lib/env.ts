"use client";

import { useEffect, useState } from "react";
import { api } from "./api";

let simAllowed: Promise<boolean> | null = null;

/** The simulator is dev-only: the API doesn't serve /sim in prod. Asks /health once per page load. */
function checkSim(): Promise<boolean> {
  simAllowed ??= api.health().then(
    (h) => h.env !== "prod",
    () => {
      simAllowed = null; // API not up yet: ask again next time
      return false;
    },
  );
  return simAllowed;
}

/** false until /health answers, then whether this API serves the simulator. */
export function useSimAllowed(): boolean {
  const [allowed, setAllowed] = useState(false);
  useEffect(() => {
    let off = false;
    void checkSim().then((v) => !off && setAllowed(v));
    return () => {
      off = true;
    };
  }, []);
  return allowed;
}
