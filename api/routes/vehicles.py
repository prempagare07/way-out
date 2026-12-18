"""Vehicles: list, a driver's run, phone presence, position, safety.

A phone that has the driver app open (presence or position in the last PHONE_FRESH_S) owns its vehicle:
stand-in drivers (api/sim/drivers.py) leave it alone.
"""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from api import audit
from api.core.access import OPS, owns_vehicle, principal
from api.core.audit import audit_polled_view
from api.core.db import get_db
from api.core.util import utcnow
from api.routes._util import out
from api.sim import world

router = APIRouter(prefix="/vehicles", tags=["vehicles"])

PHONE_FRESH_S = 120
MAX_GPS_OFF_ROAD_M = 25_000  # farther than this from the scenario's roads = not in it (demo phone elsewhere)


@router.get("")
async def list_vehicles(request: Request) -> list[dict]:
    db = get_db()
    vehicles = [v async for v in db.vehicles.find({})]
    # Not audited: cars and drivers' positions, no resident data, and Fleet polls it (code review ruling).
    return [out(v) for v in vehicles]


async def _with_home(db, a: dict[str, Any]) -> dict[str, Any]:
    req = await db.requests.find_one({"_id": a["requestId"]}) or {}
    hh = await db.households.find_one({"_id": req.get("householdId")}) or {}
    return {
        **out(a),
        "request": {
            "id": req.get("_id"),
            "status": req.get("status"),
            "need": req.get("need"),
            "deadlineAt": req.get("deadlineAt"),
            "escalation": req.get("escalation"),
        },
        "household": {
            "id": hh.get("_id"),
            "address": hh.get("address"),
            "location": hh.get("location"),
            "language": hh.get("language"),
            "simulated": hh.get("simulated"),
        },
    }


@router.get("/{vehicle_id}/run")
async def run(request: Request, vehicle_id: str) -> dict:
    """What the driver app shows: live offers (with countdown) and the accepted run, in stop order."""
    db = get_db()
    p = principal(request)
    v = await owns_vehicle(db, p, vehicle_id)
    offers = [
        await _with_home(db, a)
        async for a in db.assignments.find({"vehicleId": vehicle_id, "status": "offered"}).sort("expiresAt", 1)
    ]
    stops = [
        await _with_home(db, a)
        async for a in db.assignments.find({"vehicleId": vehicle_id, "status": "accepted"}).sort("stopOrder", 1)
    ]
    if p.role in OPS:  # residents' addresses and locations; a driver seeing their own pickups is not audited
        homes = list(dict.fromkeys(h for x in offers + stops if (h := x["household"]["id"])))
        await audit_polled_view(db, p, "run", vehicle_id, homes)  # Fleet polls: one doc per car per 10 min
    shelters = [out(s) async for s in db.shelters.find({})]
    return {
        "vehicle": out(v),
        "offers": offers,
        "run": stops,
        "shelters": shelters,
        "seats": seats_summary(v, stops, offers),
        "now": utcnow(),
    }


def seats_summary(v: dict, run: list[dict], offers: list[dict]) -> dict:
    """Seats and wheelchair spaces on this trip: taken (on board or still to pick up before the next shelter
    drop-off), held by live offers, and left. `laterTrips` = accepted riders after that drop-off.
    The planner fills a vehicle up to this before giving riders to the next one."""
    cap = v.get("capacity") or {}

    def total(rows: list[dict], key: str, default: int) -> int:
        return sum(int(((r.get("request") or {}).get("need") or {}).get(key) or default) for r in rows)

    seats, wc, st = int(cap.get("seats", 4)), int(cap.get("wheelchair", 0)), int(cap.get("stretcher", 0))

    def need(r: dict, key: str, default: int) -> int:
        return int(((r.get("request") or {}).get("need") or {}).get(key) or default)

    # This trip only: riders on board, then the next pickups in stop order until one no longer fits (the
    # planner sends the vehicle to a shelter there and the rest ride on a later trip).
    onboard = [r for r in run if (r.get("request") or {}).get("status") == "arrived"]
    trip = list(onboard)
    for r in run:
        if r in onboard:
            continue
        rows = [*trip, r]
        if (
            sum(need(x, "seats", 1) for x in rows) > seats
            or sum(need(x, "wheelchair", 0) for x in rows) > wc
            or sum(need(x, "stretcher", 0) for x in rows) > st
        ):
            break
        trip.append(r)
    used, used_wc = total(trip, "seats", 1), total(trip, "wheelchair", 0)
    held, held_wc = total(offers, "seats", 1), total(offers, "wheelchair", 0)
    return {
        "capacity": seats,
        "wheelchair": wc,
        "used": used,
        "usedWheelchair": used_wc,
        "offered": held,
        "offeredWheelchair": held_wc,
        "left": max(0, seats - used),
        "leftWheelchair": max(0, wc - used_wc),
        "leftIfAllAccepted": max(0, seats - used - held),
        "onBoard": total(onboard, "seats", 1),
        "laterTrips": len(run) - len(trip),
    }


@router.post("/{vehicle_id}/presence")
async def presence(request: Request, vehicle_id: str) -> dict:
    """The driver app is open on a phone (sent every ~20 s). Stand-in drivers skip this vehicle."""
    await owns_vehicle(get_db(), principal(request), vehicle_id, drive=True)
    res = await get_db().vehicles.update_one({"_id": vehicle_id}, {"$set": {"phoneSeenAt": utcnow()}})
    if not res.matched_count:
        raise HTTPException(404, "vehicle not found")
    return {"ok": True}


class PositionBody(BaseModel):
    lon: float
    lat: float
    heading: float = 0
    speedMps: float = 0


@router.post("/{vehicle_id}/position")
async def position(request: Request, vehicle_id: str, body: PositionBody) -> dict:
    """A phone's GPS fix. Fixes far from the scenario's road (a demo phone in Tempe driving "Luis" in Oak
    Creek Canyon) are not applied: they would drag the van 150 km away and the planner would give its
    pickups to someone else. The phone still owns the vehicle (phoneSeenAt)."""
    await owns_vehicle(get_db(), principal(request), vehicle_id, drive=True)
    if world.network().off_area_m((body.lon, body.lat)) > MAX_GPS_OFF_ROAD_M:
        res = await get_db().vehicles.update_one({"_id": vehicle_id}, {"$set": {"phoneSeenAt": utcnow()}})
        if not res.matched_count:
            raise HTTPException(404, "vehicle not found")
        return {"ok": True, "applied": False, "reason": "outside the scenario area"}
    res = await get_db().vehicles.update_one(
        {"_id": vehicle_id},
        {
            "$set": {
                "location": {"type": "Point", "coordinates": [body.lon, body.lat]},
                "heading": body.heading,
                "speedMps": body.speedMps,
                "lastSeenAt": utcnow(),
                "phoneSeenAt": utcnow(),  # only phones post positions over HTTP
            }
        },
    )
    if not res.matched_count:
        raise HTTPException(404, "vehicle not found")
    return {"ok": True, "applied": True}


class SafetyBody(BaseModel):
    state: Literal["ok", "check", "man_down", "sos"]
    lon: float | None = None
    lat: float | None = None


@router.post("/{vehicle_id}/safety")
async def safety(request: Request, vehicle_id: str, body: SafetyBody) -> dict:
    db = get_db()
    await owns_vehicle(db, principal(request), vehicle_id, drive=True)
    doc: dict[str, Any] = {"state": body.state, "at": utcnow()}
    if body.lon is not None and body.lat is not None:
        doc["location"] = {"type": "Point", "coordinates": [body.lon, body.lat]}
    res = await db.vehicles.update_one({"_id": vehicle_id}, {"$set": {"safety": doc}})
    if not res.matched_count:
        raise HTTPException(404, "vehicle not found")
    if body.state in ("man_down", "sos"):
        await audit.log(db, "driver_safety", body.state, vehicleId=vehicle_id)
    return {"ok": True}
