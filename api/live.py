"""`/live` WebSocket: MongoDB change streams → `{type, data, at}` events (CONTRACT §3).

The client signs in with its first frame, `{"type":"auth","token":...}`, and each socket gets only the events its
role may see (`visible`). Change streams need a replica set. Atlas always is one; locally use
`infra/docker-compose.local.yml`.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, WebSocket
from fastapi.encoders import jsonable_encoder
from motor.motor_asyncio import AsyncIOMotorDatabase
from starlette.concurrency import run_in_threadpool

from api.core import db as dbmod
from api.core.access import OPS
from api.core.identity import Principal, Unauthenticated, verify_token
from api.core.util import out as to_wire
from api.core.util import utcnow

log = logging.getLogger(__name__)
router = APIRouter()

SIMPLE_EVENTS = {
    "households": "household.updated",
    "requests": "request.updated",
    "assignments": "assignment.updated",
    "hazards": "hazard.updated",
    "plans": "plan.updated",
    "zones": "zone.updated",
}
WATCHED = [*SIMPLE_EVENTS, "vehicles", "calls"]
MOVED_MIN_INTERVAL_S = 0.5  # vehicle.moved ≤ 2/s per vehicle

AUTH_TIMEOUT_S = 5.0  # the first frame must be the auth frame, within this long
CLOSE_UNAUTHENTICATED = 4401  # missing, invalid or expired token (also on expiry mid-stream)
CLOSE_NO_ROLE = 4403  # a valid token without a role
MAX_AUTH_FRAME = 16_384  # bigger frames are never parsed (an access token is ~1-2 KB)

EVERYONE_EVENTS = frozenset({"zone.updated", "hazard.updated"})
DRIVER_VEHICLE_EVENTS = frozenset({"vehicle.moved", "vehicle.updated", "vehicle.safety"})
# A driver sees a request while an offer for it on their car is live or done; these statuses drop it again.
DRIVER_RIDE_STATUSES = frozenset({"offered", "accepted", "completed"})
DRIVER_DROPPED_STATUSES = frozenset({"declined", "expired", "replaced", "revoked"})


def visible(p: Principal, owned: set[str], type_: str, data: dict) -> bool:
    """May this user see this event? Ops see everything; anything not allowed below is denied."""
    if p.role in OPS:
        return True
    if p.role is None:
        return False
    if type_ in EVERYONE_EVENTS:
        return True
    if p.role == "driver":
        if type_ in DRIVER_VEHICLE_EVENTS:
            return data.get("id") in owned
        if type_ == "assignment.updated":
            return data.get("vehicleId") in owned
        # a ride on their car, or a request from their own household (drivers live somewhere too: /me)
        if type_ == "request.updated":
            return data.get("id") in owned or data.get("householdId") in owned
        if type_ == "household.updated":
            return data.get("id") in owned
    if p.role == "resident":
        if type_ == "household.updated":
            return data.get("id") in owned
        if type_ == "request.updated":
            return data.get("householdId") in owned
    return False


async def _load(db: AsyncIOMotorDatabase, p: Principal) -> tuple[set[str], dict[str, str]]:
    """The owned set, and for drivers which vehicle each owned request rides on. Residents and drivers both own
    their household; drivers also own their cars and the requests riding on them."""
    if p.role not in ("driver", "resident"):
        return set(), {}
    homes = {h["_id"] async for h in db.households.find({"ownerUserId": p.user_id}, {"_id": 1})}
    if p.role == "resident":
        return homes, {}
    vehicles = [v["_id"] async for v in db.vehicles.find({"ownerUserId": p.user_id}, {"_id": 1})]
    if not vehicles:
        return homes, {}
    q = {"vehicleId": {"$in": vehicles}, "status": {"$in": sorted(DRIVER_RIDE_STATUSES)}}
    rides = {a["requestId"]: a["vehicleId"] async for a in db.assignments.find(q, {"requestId": 1, "vehicleId": 1})}
    return {*homes, *vehicles, *rides}, rides


async def load_owned(db: AsyncIOMotorDatabase, p: Principal) -> set[str]:
    """A driver's vehicle IDs, the requests on their live or done offers and their household; a resident's household."""
    return (await _load(db, p))[0]


@dataclass
class LiveClient:
    principal: Principal
    owned: set[str] = field(default_factory=set)
    rides: dict[str, str] = field(default_factory=dict)  # driver: request ID → the owned vehicle it rides on
    ready: bool = True  # False until the `ready` frame is sent: events are followed, never sent
    _since_load: list[tuple[str, dict]] | None = None  # events that arrived while `reload` was reading the DB

    def follow(self, type_: str, data: dict) -> None:
        """Keep `owned` current as the user's cars, offers and household change."""
        if self._since_load is not None:
            self._since_load.append((type_, data))
        self._apply(type_, data)

    def _apply(self, type_: str, data: dict) -> None:
        role, uid, doc_id = self.principal.role, self.principal.user_id, data.get("id")
        mine = (role == "driver" and type_ == "vehicle.updated") or (
            role in ("resident", "driver") and type_ == "household.updated"
        )
        if mine and doc_id:
            if data.get("ownerUserId") == uid:
                self.owned.add(doc_id)
            elif doc_id in self.owned:  # handed to someone else: its rides go with it
                self.owned.discard(doc_id)
                for request_id in [r for r, v in self.rides.items() if v == doc_id]:
                    self.owned.discard(request_id)
                    del self.rides[request_id]
        vehicle_id = data.get("vehicleId")
        if role == "driver" and type_ == "assignment.updated" and vehicle_id in self.owned:
            request_id, status = data.get("requestId"), data.get("status")
            if request_id and status in DRIVER_RIDE_STATUSES:
                self.owned.add(request_id)
                self.rides[request_id] = vehicle_id
            elif request_id and status in DRIVER_DROPPED_STATUSES and self.rides.get(request_id) == vehicle_id:
                self.owned.discard(request_id)
                del self.rides[request_id]

    async def reload(self, db: AsyncIOMotorDatabase, p: Principal) -> None:
        """Load `p`'s owned set while events keep flowing, then replay the ones that arrived meanwhile on top.

        Without the replay, an offer arriving during the DB read would be lost (the snapshot predates it).
        """
        self._since_load = []
        try:
            owned, rides = await _load(db, p)
        except BaseException:
            self._since_load = None
            raise
        arrived, self._since_load = self._since_load, None
        self.principal, self.owned, self.rides = p, owned, rides
        for type_, data in arrived:
            self._apply(type_, data)


class LiveHub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, LiveClient] = {}
        self._last_moved: dict[str, float] = {}

    def add(
        self, ws: WebSocket, p: Principal, owned: set[str], rides: dict[str, str] | None = None, ready: bool = True
    ) -> LiveClient:
        self.clients[ws] = client = LiveClient(p, set(owned), dict(rides or {}), ready)
        return client

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.pop(ws, None)

    def allow_moved(self, vehicle_id: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        last = self._last_moved.get(vehicle_id, -1e9)
        if now - last < MOVED_MIN_INTERVAL_S:
            return False
        self._last_moved[vehicle_id] = now
        return True

    async def broadcast(self, type_: str, data: Any) -> None:
        msg = jsonable_encoder({"type": type_, "data": data, "at": utcnow()})
        payload = data if isinstance(data, dict) else {}
        dead: list[WebSocket] = []

        async def send(ws: WebSocket) -> None:
            try:
                await asyncio.wait_for(ws.send_json(msg), timeout=2)
            except Exception:
                dead.append(ws)

        targets = []
        for ws, client in list(self.clients.items()):
            try:  # one client's filter failing never stops delivery to the others; it is denied
                client.follow(type_, payload)
                if client.ready and visible(client.principal, client.owned, type_, payload):
                    targets.append(ws)
            except Exception as e:
                log.warning("live filter failed for one client (%s); event withheld", type(e).__name__)
        await asyncio.gather(*(send(ws) for ws in targets))
        for ws in dead:
            self.disconnect(ws)


hub = LiveHub()


def events_for_change(coll: str, change: dict[str, Any], hub_: LiveHub = hub) -> list[tuple[str, Any]]:
    """Turn one change-stream document into zero or more live events."""
    doc = change.get("fullDocument")
    if doc is None or change.get("operationType") not in ("insert", "update", "replace"):
        return []
    doc = to_wire(doc)  # `_id` → `id`; never broadcast phone numbers, whoever is signed in

    if coll in SIMPLE_EVENTS:
        return [(SIMPLE_EVENTS[coll], doc)]

    updated = set((change.get("updateDescription") or {}).get("updatedFields", {}))
    is_insert = change.get("operationType") != "update"

    if coll == "vehicles":
        out: list[tuple[str, Any]] = []
        touched = {k.split(".")[0] for k in updated}
        coords = (doc.get("location") or {}).get("coordinates") or [None, None]
        if is_insert or "safety" in touched:
            safety = doc.get("safety") or {}
            loc = (safety.get("location") or {}).get("coordinates") or coords
            if not is_insert or safety.get("state", "ok") != "ok":
                out.append(
                    (
                        "vehicle.safety",
                        {"id": doc["id"], "state": safety.get("state", "ok"), "lon": loc[0], "lat": loc[1]},
                    )
                )
        if (is_insert or "location" in touched) and hub_.allow_moved(doc["id"]):
            out.append(
                ("vehicle.moved", {"id": doc["id"], "lon": coords[0], "lat": coords[1], "heading": doc.get("heading")})
            )
        if is_insert or touched - {"location", "heading", "speedMps", "lastSeenAt", "safety", "phoneSeenAt"}:
            out.append(("vehicle.updated", doc))
        return out

    if coll == "calls":
        turns = doc.get("turns") or []
        if turns and (is_insert or any(k.startswith("turns") for k in updated)):
            t = turns[-1]
            return [
                (
                    "call.turn",
                    {
                        "callId": doc["id"],
                        "householdId": doc.get("householdId"),
                        "speaker": t.get("speaker"),
                        "text": t.get("text"),
                        "latencyMs": t.get("latencyMs"),
                        # for the call floor (additive)
                        "requestStatus": t.get("requestStatus"),
                        "guardBlocked": t.get("guardBlocked", False),
                        "stage": t.get("stage"),
                        "at": t.get("at"),
                    },
                )
            ]
        return []

    return []


async def watch_collection(db: AsyncIOMotorDatabase, coll: str, hub_: LiveHub = hub) -> None:
    backoff = 1.0
    while True:
        try:
            async with db[coll].watch(full_document="updateLookup") as stream:
                backoff = 1.0
                async for change in stream:
                    for type_, data in events_for_change(coll, change, hub_):
                        await hub_.broadcast(type_, data)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("change stream on %s failed (%s); retrying in %.0fs", coll, e, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)


class _Refused(Exception):
    def __init__(self, code: int) -> None:
        self.code = code


def _auth_token(message: dict[str, Any]) -> str | None:
    """The token of an auth frame, or None if this frame isn't one."""
    text = message.get("text") or ""
    if len(text) > MAX_AUTH_FRAME:
        return None
    try:
        frame = json.loads(text)
    except ValueError:
        return None
    if isinstance(frame, dict) and frame.get("type") == "auth":
        token = frame.get("token")
        return token if isinstance(token, str) else ""
    return None


async def _verify(token: str | None) -> Principal:
    if not token:
        raise _Refused(CLOSE_UNAUTHENTICATED)
    try:
        p = await run_in_threadpool(verify_token, token)
    except Unauthenticated:
        raise _Refused(CLOSE_UNAUTHENTICATED) from None
    if p.role is None:
        raise _Refused(CLOSE_NO_ROLE)
    return p


async def _close(ws: WebSocket, code: int) -> None:
    hub.disconnect(ws)
    try:
        await ws.close(code)
    except Exception:  # already gone
        pass


@router.websocket("/live")
async def live(ws: WebSocket) -> None:
    """Auth frame first (5 s), `ready`, then events until the token expires. A new auth frame extends it."""
    await ws.accept()
    try:
        try:
            first = await asyncio.wait_for(ws.receive(), AUTH_TIMEOUT_S)
        except TimeoutError:
            raise _Refused(CLOSE_UNAUTHENTICATED) from None
        if first["type"] == "websocket.disconnect":
            return
        p = await _verify(_auth_token(first))
        client = hub.add(ws, p, set(), ready=False)  # in the hub before the DB read, so no offer is missed
        await client.reload(dbmod.get_db(), p)
        await ws.send_json({"type": "ready", "role": p.role})
        client.ready = True

        while True:
            remaining = (client.principal.expires_at - utcnow()).total_seconds()
            if remaining <= 0:
                raise _Refused(CLOSE_UNAUTHENTICATED)
            try:
                message = await asyncio.wait_for(ws.receive(), remaining)
            except TimeoutError:
                raise _Refused(CLOSE_UNAUTHENTICATED) from None
            if message["type"] == "websocket.disconnect":
                return
            token = _auth_token(message)
            if token is None:
                continue  # pings and anything else: ignored
            fresh = await _verify(token)
            if fresh.user_id != client.principal.user_id:
                raise _Refused(CLOSE_UNAUTHENTICATED)
            await client.reload(dbmod.get_db(), fresh)  # the role may have changed
            await ws.send_json({"type": "ready", "role": fresh.role})
    except _Refused as r:
        await _close(ws, r.code)
    except Exception as e:  # the socket died mid-send, or a bug: never leave it in the hub
        log.info("live socket ended (%s)", type(e).__name__)
        await _close(ws, 1011)
    finally:
        hub.disconnect(ws)
