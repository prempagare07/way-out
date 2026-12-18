import { expect, test } from "@playwright/test";

/**
 * lib/live.ts against a fake WebSocket and a fake API (no browser, no server). One socket at a time; the steps
 * share the module's state, so they run in order.
 */
type Sent = { type: string; token?: string };

class FakeSocket {
  static OPEN = 1;
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: Sent[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.all.push(this);
  }
  send(d: string) {
    this.sent.push(JSON.parse(d) as Sent);
  }
  close(code = 1000) {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.({ code });
  }
  // the server's side
  accept() {
    this.readyState = 1;
    this.onopen?.();
  }
  push(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
}

const jwt = (expInSec: number) =>
  `x.${Buffer.from(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + expInSec })).toString("base64url")}.y`;

const OPS_PATHS = ["/households", "/requests/open", "/vehicles", "/plans/latest"];
const fetched: string[] = [];
const assigned: string[] = [];

test.describe.configure({ mode: "serial" });

test.beforeAll(() => {
  const g = globalThis as Record<string, unknown>;
  g.window = { location: { assign: (u: string) => assigned.push(u) } };
  g.WebSocket = FakeSocket;
  g.fetch = async (url: string) => {
    const path = new URL(url).pathname;
    fetched.push(path);
    const body =
      path === "/hazards" ? { hazards: [], closures: [] } : path === "/plans/latest" ? { plan: null, assignments: [] } : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  };
});

const latest = () => FakeSocket.all[FakeSocket.all.length - 1];
const settle = (ms = 300) => new Promise((r) => setTimeout(r, ms));

let live: typeof import("../lib/live");
let api: typeof import("../lib/api");
let disconnect: () => void;

test("signs in with the first frame; the first ready reloads state, a renewal ready doesn't", async () => {
  api = await import("../lib/api");
  live = await import("../lib/live");
  api.setTokenSource(async () => jwt(3600), async () => jwt(3600));

  disconnect = live.useLive.getState().connect();
  const ws = latest();
  ws.accept();
  await expect.poll(() => ws.sent[0]?.type).toBe("auth");
  expect(fetched).toEqual([]); // nothing before ready

  ws.push({ type: "ready", role: "operator" });
  await expect.poll(() => OPS_PATHS.every((p) => fetched.includes(p)) && fetched.includes("/hazards")).toBe(true);
  expect(live.useLive.getState()).toMatchObject({ connected: true, ready: 1 });

  // The server answers every renewal auth frame with ready: same socket, same role → no reload.
  fetched.length = 0;
  ws.push({ type: "ready", role: "operator" });
  await settle();
  expect(fetched).toEqual([]);
  expect(live.useLive.getState().ready).toBe(1);
  disconnect();
});

test("drivers and residents never ask for ops-only data", async () => {
  fetched.length = 0;
  disconnect = live.useLive.getState().connect();
  const ws = latest();
  ws.accept();
  await expect.poll(() => ws.sent.length).toBe(1);
  ws.push({ type: "ready", role: "driver" });
  await expect.poll(() => fetched.includes("/hazards")).toBe(true);
  await settle();
  expect(fetched.filter((p) => OPS_PATHS.includes(p))).toEqual([]);
  disconnect();
});

test("4403 (no role): stops reconnecting and says so", async () => {
  disconnect = live.useLive.getState().connect();
  const ws = latest();
  ws.accept();
  await expect.poll(() => ws.sent.length).toBe(1);
  const count = FakeSocket.all.length;
  ws.close(4403);
  expect(live.useLive.getState()).toMatchObject({ connected: false, denied: true });
  await settle(1_500);
  expect(FakeSocket.all.length).toBe(count);
  disconnect();
});

test("4401 and the session can't be refreshed: goes to /login instead of cycling", async () => {
  api.setTokenSource(async () => jwt(3600), async () => undefined);
  disconnect = live.useLive.getState().connect();
  const ws = latest();
  ws.accept();
  await expect.poll(() => ws.sent.length).toBe(1);
  ws.push({ type: "ready", role: "operator" });
  expect(live.useLive.getState().denied).toBe(false);
  ws.close(4401);
  await expect.poll(() => FakeSocket.all.length, { timeout: 3_000 }).toBeGreaterThan(FakeSocket.all.indexOf(ws) + 1);
  const again = latest();
  again.accept();
  await expect.poll(() => assigned).toEqual(["/login"]);
  expect(again.sent).toEqual([]);
  disconnect();
});
