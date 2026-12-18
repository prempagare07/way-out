/**
 * One WebSocket to /live (CONTRACT §3) → Zustand store keyed by collection.
 * Components render from the store, so map, lists and counters move together.
 *
 * Sign-in: the first frame is {"type":"auth","token"}; the server answers {"type":"ready","role"} and only then
 * sends events. After the first `ready` on each socket we re-fetch current state over REST (`ready` in the
 * store ticks, so pages reload theirs too), so nothing is missed. About a minute before the token expires we
 * send a fresh auth frame on the same socket; its `ready` only confirms (no reload, unless the role changed).
 * Close 4401 (bad or expired token): reconnect after 1 s with a refreshed token, or go to /login when the
 * session can't be refreshed. Close 4403 (no role): stop and show "No access".
 */
import { create } from "zustand";
import { API_URL, api, getToken, refreshToken } from "./api";

type Doc = { id: string } & Record<string, unknown>;
type ById = Record<string, Doc>;

type LiveEvent = { type: string; data: Doc & Record<string, unknown>; at: string };

type LiveState = {
  connected: boolean;
  /** Counts sign-ins on /live (first `ready` per socket). Pages reload their own REST state when it changes. */
  ready: number;
  /** The role /live signed in with (null until then). resync() fetches only what this role may read. */
  role: string | null;
  /** The server closed 4403: signed in, but no role that may use /live. We stop reconnecting. */
  denied: boolean;
  households: ById;
  requests: ById;
  assignments: ById;
  vehicles: ById;
  hazards: ById;
  zones: ById;
  plan: Doc | null;
  turns: LiveEvent[]; // call.turn, most recent last (capped)
  safety: LiveEvent[]; // vehicle.safety alerts
  connect: () => () => void;
  apply: (e: LiveEvent) => void;
  applyMany: (events: LiveEvent[]) => void;
  resync: () => Promise<void>;
};

type Coll = "households" | "requests" | "assignments" | "vehicles" | "hazards" | "zones";
const byId = (rows: Doc[]): ById => Object.fromEntries(rows.map((r) => [r.id, r]));

let socket: WebSocket | null = null;
let refs = 0;
let retry = 0;
let timer: ReturnType<typeof setTimeout> | null = null;
let renewTimer: ReturnType<typeof setTimeout> | null = null;
let freshToken = false; // the last close was 4401: refresh the token before signing in again
const UNAUTHORIZED = 4401;
const FORBIDDEN = 4403;
const OPS = new Set(["operator", "admin"]);
const RENEW_BEFORE_MS = 60_000;
// Events wait here for up to FLUSH_MS, then land in the store together (one render, not one per event).
const FLUSH_MS = 120;
let queue: LiveEvent[] = [];
let flushTimer: ReturnType<typeof setTimeout> | null = null;
function flush() {
  flushTimer = null;
  const batch = queue;
  queue = [];
  if (batch.length) useLive.getState().applyMany(batch);
}

export const useLive = create<LiveState>((set, get) => ({
  connected: false,
  ready: 0,
  role: null,
  denied: false,
  households: {},
  requests: {},
  assignments: {},
  vehicles: {},
  hazards: {},
  zones: {},
  plan: null,
  turns: [],
  safety: [],

  apply: (e) => get().applyMany([e]),

  // Many events, one store update: copy each touched collection once, then write every event into the
  // copy. At city scale (6,000 homes answering in waves) one copy per event froze the console.
  applyMany: (events) =>
    set((s) => {
      const out: Partial<LiveState> = {};
      const coll = (k: Coll): ById => (out[k] ??= { ...s[k] }) as ById;
      const put = (k: Coll, d: Doc) => {
        const m = coll(k);
        m[d.id] = { ...m[d.id], ...d };
      };
      for (const e of events) {
        switch (e.type) {
          case "household.updated":
            put("households", e.data);
            break;
          case "request.updated":
            put("requests", e.data);
            break;
          case "assignment.updated":
            put("assignments", e.data);
            break;
          case "vehicle.updated":
            put("vehicles", e.data);
            break;
          case "vehicle.moved": {
            const { id, lon, lat, heading } = e.data as { id: string; lon: number; lat: number; heading?: number };
            put("vehicles", { id, heading, location: { type: "Point", coordinates: [lon, lat] } });
            break;
          }
          case "vehicle.safety": {
            // Also mark the vehicle itself, so the fleet list and map turn red without a reload.
            const { id, state } = e.data as { id: string; state: string };
            const prev = (coll("vehicles")[id]?.safety as Record<string, unknown> | undefined) ?? {};
            out.safety = [...(out.safety ?? s.safety), e].slice(-50);
            put("vehicles", { id, safety: { ...prev, state, at: e.at } });
            break;
          }
          case "call.turn":
            out.turns = [...(out.turns ?? s.turns), e].slice(-500);
            break;
          case "hazard.updated":
            put("hazards", e.data);
            break;
          case "zone.updated":
            put("zones", e.data);
            break;
          case "plan.updated":
            out.plan = e.data;
            break;
        }
      }
      return out;
    }),

  resync: async () => {
    // Drivers and residents may read hazards only; the rest is ops data (CONTRACT §Access).
    const ops = OPS.has(get().role ?? "");
    const skip = Promise.reject<never>(new Error("not for this role"));
    skip.catch(() => {});
    const results = await Promise.allSettled([
      ops ? api.households() : skip,
      ops ? api.openRequests() : skip,
      ops ? api.vehicles() : skip,
      api.hazards(),
      ops ? api.latestPlan() : skip,
    ]);
    const [hh, rq, vh, hz, pl] = results;
    set({
      ...(hh.status === "fulfilled" && { households: byId(hh.value) }),
      ...(rq.status === "fulfilled" && { requests: byId(rq.value) }),
      ...(vh.status === "fulfilled" && { vehicles: byId(vh.value) }),
      ...(hz.status === "fulfilled" && { hazards: byId(hz.value.hazards) }),
      ...(pl.status === "fulfilled" && {
        plan: pl.value.plan,
        // Replace, don't merge: offers from a reseeded-away world must disappear. Keep accepted runs
        // (the API only lists proposed/offered) while their request is still open.
        assignments: {
          ...Object.fromEntries(
            Object.entries(get().assignments).filter(
              ([, a]) =>
                a.status === "accepted" &&
                (rq.status !== "fulfilled" || rq.value.some((r) => r.id === a.requestId)),
            ),
          ),
          ...byId(pl.value.assignments),
        },
      }),
    });
  },

  connect: () => {
    refs += 1;
    if (!socket && typeof window !== "undefined") open();
    return () => {
      refs -= 1;
      if (refs <= 0) close();
    };
  },
}));

/** Seconds-since-epoch `exp` of a JWT, or null. Only to schedule the renewal; the server checks the token. */
function expiresAt(token: string): number | null {
  try {
    const part = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const exp = (JSON.parse(atob(part)) as { exp?: number }).exp;
    return typeof exp === "number" ? exp * 1000 : null;
  } catch {
    return null;
  }
}

function sendAuth(ws: WebSocket, token: string) {
  if (ws.readyState !== WebSocket.OPEN) return;
  ws.send(JSON.stringify({ type: "auth", token }));
  // Renew on this socket a minute before expiry (the server closes 4401 at expiry otherwise).
  if (renewTimer) clearTimeout(renewTimer);
  const exp = expiresAt(token);
  if (exp === null) return;
  renewTimer = setTimeout(
    () => {
      renewTimer = null;
      void refreshToken().then((t) => t && socket === ws && sendAuth(ws, t));
    },
    Math.max(5_000, exp - Date.now() - RENEW_BEFORE_MS),
  );
}

function open() {
  const url = API_URL.replace(/^http/, "ws") + "/live";
  const ws = new WebSocket(url);
  socket = ws;
  let signedInAs: string | null | undefined; // this socket's role; undefined until its first ready
  ws.onopen = async () => {
    const forced = freshToken;
    const token = await (forced ? refreshToken() : getToken()).catch(() => undefined);
    freshToken = false;
    if (socket !== ws) return;
    if (!token) {
      // After a 4401 the session couldn't be refreshed: it has ended. Sign in again rather than cycle.
      if (forced) {
        stop(ws);
        window.location.assign("/login");
        return;
      }
      return ws.close(); // not signed in yet: back off and try again
    }
    sendAuth(ws, token);
  };
  ws.onmessage = (m) => {
    let e: LiveEvent;
    try {
      e = JSON.parse(m.data) as LiveEvent;
    } catch {
      return; /* ignore malformed */
    }
    if (e.type === "ready") {
      const role = (e as unknown as { role?: string | null }).role ?? null;
      retry = 0;
      if (signedInAs !== undefined && signedInAs === role) return; // a renewal: still signed in, nothing missed
      signedInAs = role;
      useLive.setState((s) => ({ connected: true, denied: false, role, ready: s.ready + 1 }));
      void useLive.getState().resync();
      return;
    }
    queue.push(e);
    if (!flushTimer) flushTimer = setTimeout(flush, FLUSH_MS);
  };
  ws.onclose = (ev) => {
    if (socket !== ws) return;
    useLive.setState({ connected: false });
    socket = null;
    if (renewTimer) clearTimeout(renewTimer);
    renewTimer = null;
    if (ev.code === FORBIDDEN) {
      useLive.setState({ denied: true }); // no role for /live: retrying won't change that
      return;
    }
    if (refs > 0) {
      // 4401: sign in again with a refreshed token after 1 s (longer if it keeps failing).
      if (ev.code === UNAUTHORIZED) freshToken = true;
      const backoff = Math.min(30_000, 500 * 2 ** retry++);
      timer = setTimeout(open, ev.code === UNAUTHORIZED ? Math.max(1_000, backoff) : backoff);
    }
  };
  ws.onerror = () => ws.close();
}

/** Close this socket for good (no reconnect). */
function stop(ws: WebSocket) {
  if (socket === ws) socket = null;
  ws.close();
  useLive.setState({ connected: false });
}

function close() {
  if (timer) clearTimeout(timer);
  timer = null;
  if (renewTimer) clearTimeout(renewTimer);
  renewTimer = null;
  const ws = socket;
  socket = null;
  ws?.close();
  useLive.setState({ connected: false });
}
