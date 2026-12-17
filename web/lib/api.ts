/** Thin REST client for the Way Out API (CONTRACT §2). */

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export type Scenario = "pocket-fire" | "scottsdale-fire";
export const SCENARIOS: { id: Scenario; label: string }[] = [
  { id: "pocket-fire", label: "Oak Creek Canyon" },
  { id: "scottsdale-fire", label: "North Scottsdale" },
];
export const DEFAULT_SCENARIO = (process.env.NEXT_PUBLIC_SCENARIO ?? "pocket-fire") as Scenario;

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** 422: what's wrong with each body field, keyed by field name (`phone`, `consent.calls`). */
    public fields: Record<string, string> = {},
    /** 429: seconds to wait (the Retry-After header), when the API sent one. */
    public retryAfter?: number,
  ) {
    super(message);
  }
}

/** FastAPI's 422 `detail`: [{loc: ["body", "phone"], msg: "Value error, phone must be …"}]. */
function fieldErrors(detail: unknown): Record<string, string> {
  if (!Array.isArray(detail)) return {};
  const fields: Record<string, string> = {};
  for (const d of detail as { loc?: unknown[]; msg?: string }[]) {
    const key = (d.loc ?? []).filter((p) => p !== "body").join(".");
    if (key && !fields[key]) fields[key] = String(d.msg ?? "").replace(/^Value error, /, "");
  }
  return fields;
}

type TokenFn = () => Promise<string | undefined>;
let getTokenFn: TokenFn | null = null;
let refreshTokenFn: TokenFn | null = null;
let tokenReady: () => void = () => {};
// Resolves when ApiAuth has set the source, or after 10 s (send without a token; the API answers 401).
const tokenSourceSet = new Promise<void>((resolve) => {
  tokenReady = resolve;
  if (typeof window !== "undefined") setTimeout(resolve, 10_000);
});

/**
 * Where API calls get the WorkOS access token (components/ApiAuth.tsx sets it once the session is known).
 * `refresh` forces a new token; it's used once after a 401. Calls made before this wait for it.
 */
export function setTokenSource(get: TokenFn, refresh?: TokenFn) {
  getTokenFn = get;
  refreshTokenFn = refresh ?? get;
  tokenReady();
}

/** The current access token (undefined when signed out). */
export async function getToken(): Promise<string | undefined> {
  await tokenSourceSet;
  return getTokenFn?.();
}

/** A freshly refreshed access token (undefined when signed out or the refresh failed). */
export async function refreshToken(): Promise<string | undefined> {
  await tokenSourceSet;
  return refreshTokenFn?.().catch(() => undefined);
}

const PUBLIC_PATHS = new Set(["/health"]);

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const send = (token: string | undefined) =>
    fetch(`${API_URL}${path}`, {
      method,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  const isPublic = PUBLIC_PATHS.has(path);
  const token = isPublic ? undefined : await getToken().catch(() => undefined);
  let res = await send(token);
  // An expired or revoked token: refresh once and try once more.
  if (res.status === 401 && !isPublic) {
    const fresh = await refreshToken();
    if (fresh) res = await send(fresh);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail: unknown = body?.detail;
    const fields = fieldErrors(detail);
    const message = typeof detail === "string" ? detail : (Object.values(fields)[0] ?? res.statusText);
    const retry = Number(res.headers.get("Retry-After"));
    throw new ApiError(res.status, message, fields, Number.isFinite(retry) && retry > 0 ? retry : undefined);
  }
  return res.json() as Promise<T>;
}

type Doc = { id: string } & Record<string, unknown>;

/** GET /sim/evacuation. Minutes count from the warning (when the world was seeded). */
export type Evacuation = {
  t0: string;
  callMin: number;
  endMin: number;
  fire: { t: number; ring: [number, number][] }[];
  // The fire front at any minute: elliptical spread from the ignition (same model as each home's arrival)
  fireModel?: { ignition: [number, number]; downwindDeg: number; headMPerMin: number; eccentricity: number; ignitionMin: number };
  vehicles: { id: string; name: string; kind: string; seats: number; path: [number, number, number][]; loads: [number, number][]; riders: number }[];
  riders: [number, number, number | null, number | null, number, number | null][]; // lon, lat, pickup, drop, vehicle, fire
  selfEvac: [number, number, number, number[], number | null][]; // lon, lat, leave, [lon, lat, min, …], fire
  stayed: [number, number, number | null][];
  unreached: [number, number, number | null][];
  summary: Record<string, number | null>;
  error?: string;
};

/** GET /hazards/fire. Scenario input, not a forecast. */
export type FireView = {
  runId: string;
  label: string;
  simulated: true;
  source: "model";
  ignition: [number, number];
  ignitedAt: string;
  endsAt: string;
  at: string;
  elapsedMin: number;
  windFromDeg: number;
  burned: [number, number][];
  acres: number;
  active: { lon: number; lat: number; frp: number; ageMin: number }[];
  hotspots: number;
  activity: { at: string; hotspots: number; frp: number }[];
  homesReached: number;
  homesTotal: number;
  /** What the fire alone says each zone should be at `at`: SET when the fire touches the zone, GO when it reaches its first home. */
  zones?: {
    zoneId: string;
    level: "ready" | "set" | "go";
    touchAt: string;
    goAt: string | null;
    setInMin: number; // minutes until the fire touches the zone (negative = already has)
    goInMin: number | null; // minutes until it reaches the zone's first home
  }[];
};

/** GET /me: the signed-in person. `vehicleIds`: a driver's own real vehicles ([] for other roles). */
export type Me = {
  userId: string;
  email: string | null;
  role: string | null;
  household: boolean;
  driverApplication: "pending" | "approved" | "rejected" | null;
  vehicleIds: string[];
};

/** What a person may be contacted by. The server stamps when, the wording version and the source. */
export type Consent = { calls: boolean; texts: boolean };
export type Mobility = "walks" | "walker" | "manual_wheelchair" | "power_wheelchair" | "bedbound";

/**
 * PUT /me/household. `phone`: +1 and 10 digits; leave it out after the first save to keep the stored number.
 * `mobility`: one entry per person who needs it.
 */
export type HouseholdIn = {
  address: string;
  lon: number;
  lat: number;
  people: number;
  mobility: Mobility[];
  phone?: string;
  consent: Consent;
  language?: "en" | "es";
};
/** GET /me/household (the phone is private: never sent back). Live fields arrive on /live `household.updated`. */
export type MyHousehold = {
  id: string;
  address: string;
  location?: { coordinates: [number, number] };
  people?: number;
  mobility?: Mobility[];
  language?: "en" | "es";
  zoneId?: string | null;
  consent?: Consent & { at?: string; textVersion?: string; source?: string };
  reach?: string;
  role?: string;
  safeAt?: string;
  /** The household's latest open ride request (null when none): /me's status after a reload. */
  request?: { id: string; status: string; updatedAt?: string | null } | null;
};

export type DriverApplicationIn = {
  name: string;
  phone: string;
  seats: number;
  wheelchair: boolean;
  address: string;
  lon: number;
  lat: number;
  consent: Consent;
};
export type DriverApplication = {
  id: string;
  userId: string;
  name: string;
  seats: number;
  wheelchair: boolean;
  address: string;
  location?: { coordinates: [number, number] };
  consent?: Consent & { at?: string; textVersion?: string };
  status: "pending" | "approved" | "rejected";
  decidedAt?: string;
  vehicleId?: string;
  createdAt: string;
};

export type Invite = { id: string; email: string; role: "operator" | "admin"; state: string | null; expiresAt: string | null };
export type Member = {
  userId: string;
  email: string | null;
  firstName: string | null;
  lastName: string | null;
  role: string | null;
  status: string | null;
};
/** The operators' off switch (served in prod): may the dialer ring real phones; may the simulated fire move zones. */
export type OpsControl = { realCalls: boolean; fireZones: boolean };

export const api = {
  me: () => call<Me>("GET", "/me"),
  myHousehold: () => call<MyHousehold | null>("GET", "/me/household"),
  saveHousehold: (h: HouseholdIn) => call<MyHousehold>("PUT", "/me/household", h),
  myDriverApplication: () => call<DriverApplication | null>("GET", "/me/driver-application"),
  applyToDrive: (a: DriverApplicationIn) => call<DriverApplication>("POST", "/me/driver-application", a),
  /** Change calls/texts consent on your open application (and the car an approval gave you). */
  changeDriverConsent: (c: Consent) => call<DriverApplication>("PUT", "/me/driver-application/consent", c),
  /** How many applications wait for review (a count only; not audited). */
  pendingApplicationCount: () => call<{ pending: number }>("GET", "/drivers/applications/count"),
  driverApplications: (status: "pending" | "approved" | "rejected" | "all" = "pending") =>
    call<{ applications: DriverApplication[]; truncated: boolean }>("GET", `/drivers/applications?status=${status}`),
  approveApplication: (id: string) =>
    call<{ application: DriverApplication; vehicleId: string }>(
      "POST",
      `/drivers/applications/${encodeURIComponent(id)}/approve`,
    ),
  rejectApplication: (id: string) =>
    call<DriverApplication>("POST", `/drivers/applications/${encodeURIComponent(id)}/reject`),
  invite: (email: string, role: "operator" | "admin") => call<Invite>("POST", "/admin/invites", { email, role }),
  members: () => call<Member[]>("GET", "/admin/members"),
  opsControl: (set?: Partial<OpsControl>) =>
    set ? call<OpsControl>("POST", "/ops/control", set) : call<OpsControl>("GET", "/ops/control"),
  health: () => call<{ ok: boolean; env: string; version: string; gitSha: string }>("GET", "/health"),
  households: (zoneId?: string) =>
    call<Doc[]>("GET", `/households${zoneId ? `?zoneId=${encodeURIComponent(zoneId)}` : ""}`),
  openRequests: () => call<Doc[]>("GET", "/requests/open"),
  vehicles: () => call<Doc[]>("GET", "/vehicles"),
  hazards: () => call<{ hazards: Doc[]; closures: Doc[]; shelters?: Doc[]; zones?: Doc[] }>("GET", "/hazards"),
  /** The simulated fire as of `at` (ISO; default now), computed from the scenario's spread model. */
  fire: (at?: string) =>
    call<{ fire: FireView | null; reason?: string }>("GET", `/hazards/fire${at ? `?at=${encodeURIComponent(at)}` : ""}`),
  latestPlan: () => call<{ plan: Doc | null; assignments: Doc[] }>("GET", "/plans/latest"),

  approve: (id: string) => call<Doc>("POST", `/assignments/${id}/approve`),
  accept: (id: string) => call<{ result: "accepted" | "changed"; assignment: Doc | null }>(
    "POST",
    `/assignments/${id}/accept`,
  ),
  decline: (id: string) => call<Doc>("POST", `/assignments/${id}/decline`),
  cancel: (id: string) => call<Doc>("POST", `/assignments/${id}/cancel`),
  /** en_route (+etaMinutes, repeat to update) → arrived ("Picked up") → completed (at shelter). */
  progress: (id: string, status: "en_route" | "arrived" | "completed", etaMinutes?: number) =>
    call<Doc>("POST", `/assignments/${id}/progress`, { status, etaMinutes }),
  /** No ride needed any more (resident left, duplicate). Withdraws offers; no resident callback. */
  closeRequest: (id: string, reason: "resident_left" | "duplicate" | "dispatcher") =>
    call<Doc>("POST", `/requests/${id}/close`, { reason }),

  run: (id: string) => call<DriverRun>("GET", `/vehicles/${id}/run`),
  presence: (id: string) => call<{ ok: true }>("POST", `/vehicles/${id}/presence`),
  position: (id: string, p: { lon: number; lat: number; heading?: number; speedMps?: number }) =>
    call<{ ok: true; applied?: boolean; reason?: string }>("POST", `/vehicles/${id}/position`, p),
  safety: (id: string, s: { state: "ok" | "check" | "man_down" | "sos"; lon?: number; lat?: number }) =>
    call<{ ok: true }>("POST", `/vehicles/${id}/safety`, s),
  closeRoad: (coordinates: [number, number][], source: "manual" | "hazard" | "sim" = "manual") =>
    call<Doc>("POST", "/roads/closures", { geometry: { type: "LineString", coordinates }, source }),
  // simulation + dispatch. Everything from /sim is simulated.
  // "pocket-fire" = Oak Creek Canyon (~200 homes); "scottsdale-fire" = North Scottsdale (~6,000 homes).
  seed: (
    opts: { scenario?: Scenario; homes?: number; census?: "none" | "instant"; seed?: number } = {},
  ) =>
    call<Record<string, unknown>>(
      "POST",
      `/sim/seed?${new URLSearchParams(
        Object.entries({ scenario: DEFAULT_SCENARIO, ...opts }).map(([k, v]) => [k, String(v)]),
      ).toString()}`,
    ),
  // perSecond > 0: homes are answered in waves, fire-first, so the map lights up like a real call-out.
  census: (perSecond = 0) =>
    call<{ requests?: number; started?: boolean }>("POST", `/sim/census${perSecond ? `?perSecond=${perSecond}` : ""}`),
  // The whole night as timelines (simulated, planned with the live planner; writes nothing)
  evacuation: () => call<Evacuation>("GET", "/sim/evacuation"),
  scenario: () =>
    call<{ name: string; title: string; bounds: [[number, number], [number, number]] }>("GET", "/sim/scenario"),
  driveTestStop: () =>
    call<{ standIns: StandIns; speedup: number; callbacksDropped: number; stopped: boolean }>("POST", "/sim/drive-test/stop"),
  // fresh world + auto-approve + stand-in drivers: watch the fleet drive (speedup × real time)
  driveTest: (speedup = 10) =>
    call<{ plan: { proposals: number; autoApproved: number }; kmhOnScreen: number; metersPerSecond: number }>(
      "POST",
      `/sim/drive-test?speedup=${speedup}`,
    ),
  simControl: (standIns?: Partial<StandIns>) =>
    standIns
      ? call<{ standIns: StandIns }>("POST", "/sim/control", { standIns })
      : call<{ standIns: StandIns }>("GET", "/sim/control"),
  solve: (solver: "batched" | "greedy" | "ortools" = "batched") =>
    call<{ version: number | null; proposals: number; unservable: number; solveMs: number }>(
      "POST",
      "/plans/solve",
      { solver },
    ),
  // call floor
  calls: (limit = 100) => call<CallSummary[]>("GET", `/calls?limit=${limit}`),
  call: (id: string) => call<CallDetail>("GET", `/calls/${encodeURIComponent(id)}`),
};

export type RunStop = Doc & {
  status: string;
  expiresAt?: string;
  etaMinutes?: number;
  stopOrder?: number;
  request: { id: string; status: string; need?: Record<string, unknown>; deadlineAt?: string; escalation?: string };
  household: { id: string; address?: string; location?: { coordinates: [number, number] }; language?: string };
};
export type Seats = {
  capacity: number;
  wheelchair: number;
  used: number;
  usedWheelchair: number;
  offered: number;
  offeredWheelchair: number;
  left: number;
  leftWheelchair: number;
  leftIfAllAccepted: number;
  onBoard?: number; // seats on board right now
  laterTrips?: number; // accepted riders after the next shelter drop-off
};
export type DriverRun = { vehicle: Doc; offers: RunStop[]; run: RunStop[]; shelters: Doc[]; seats?: Seats; now: string };

export type StandIns = { voice: boolean; drivers: boolean; approval: boolean; fireZones: boolean; realCalls: boolean };

export type HouseholdRecord = {
  canLeave?: "yes" | "no" | "unsure";
  peopleCount?: number;
  mobility?: "walks" | "walker" | "manual_wheelchair" | "power_wheelchair" | "bedbound";
  assistance?: "none" | "one_person" | "two_person_lift";
  medical?: ("oxygen" | "dialysis" | "other")[];
  pets?: boolean;
  hasCar?: boolean;
  confidence?: Record<string, number>;
};

export type CallTurn = {
  speaker: "agent" | "resident";
  text: string;
  at: string;
  latencyMs?: number | null;
  interpreterMs?: number | null;
  interpreter?: string;
  fallback?: boolean;
  requestStatus?: string | null;
  guardBlocked?: boolean;
  stage?: string;
};

export type CallSummary = {
  id: string;
  householdId: string;
  direction: "outbound" | "inbound" | "callback";
  language: "en" | "es";
  startedAt: string;
  endedAt?: string | null;
  updatedAt?: string | null;
  outcome?: string | null;
  stage?: string | null;
  done: boolean;
  escalations: string[];
  turnCount: number;
  lastText?: string | null;
  lastSpeaker?: string | null;
  household: {
    id: string;
    address: string;
    simulated: boolean;
    reach?: string;
    role?: string;
    record?: HouseholdRecord;
    corrections?: { field: string; from: unknown; to: unknown; at: string }[];
    language?: string;
    zoneId?: string;
  } | null;
};

export type CallDetail = CallSummary & {
  turns: CallTurn[];
  request: (Doc & { status: string; escalation?: string | null; need?: Record<string, unknown> }) | null;
};
