"""GET /households (core), POST /households (an operator registers a household by phone) and
PATCH /households/{id}/record (agent only). Residents' own households: api/routes/me.py."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from api import audit
from api.core.access import principal
from api.core.audit import audit_view
from api.core.auth import require_internal_token
from api.core.db import get_db
from api.core.util import new_id, utcnow
from api.hazard.spread import inside
from api.models import Record
from api.models.account import CONSENT_TEXT_VERSION, HouseholdIn, OperatorHouseholdIn
from api.routes._util import out

router = APIRouter(tags=["households"])


@router.get("/households")
async def list_households(request: Request, zoneId: str | None = Query(default=None)) -> list[dict]:
    db = get_db()
    q = {"zoneId": zoneId} if zoneId else {}
    homes = [d async for d in db.households.find(q)]
    await audit_view(db, principal(request), "households", [h["_id"] for h in homes])
    return [out(d) for d in homes]


async def zone_for(db, lon: float, lat: float) -> str | None:
    """The real evacuation zone whose outline holds this point, or None (not dialed by zone).

    Simulated zones are skipped: the simulated fire moves them to SET/GO, and that must never ring a real phone."""
    async for z in db.zones.find({"simulated": {"$ne": True}}, {"polygon": 1}):
        rings = ((z.get("polygon") or {}).get("coordinates")) or []
        if rings and inside((lon, lat), [tuple(p) for p in rings[0]]):
            return z["_id"]
    return None


async def household_fields(db, body: HouseholdIn, source: str, user_id: str) -> dict[str, Any]:
    """The fields a person (or an operator for them) sets on a real household. Consent is stamped here:
    when, which wording, and who recorded it."""
    now = utcnow()
    consent: dict[str, Any] = {
        **body.consent.model_dump(),
        "at": now,
        "textVersion": CONSENT_TEXT_VERSION,
        "source": source,
    }
    if source == "operator":
        consent["recordedBy"] = user_id
    return {
        "address": " ".join(body.address.split()),
        "location": {"type": "Point", "coordinates": [round(body.lon, 6), round(body.lat, 6)]},
        "zoneId": await zone_for(db, body.lon, body.lat),
        **({"phone": body.phone} if body.phone is not None else {}),  # left out: keep the stored number
        **({"language": body.language} if body.language is not None else {}),  # left out: keep the stored one
        "people": body.people,
        "mobility": body.mobility,
        "consent": consent,
        "simulated": False,
        "updatedAt": now,
    }


def new_household(fields: dict[str, Any] | None = None) -> dict[str, Any]:
    """What a new real household starts with (the agent and the dialer fill the rest in), minus anything
    `fields` (the household_fields being saved) already sets, so the two can go in one upsert."""
    base = {"record": {}, "corrections": [], "reach": "not_called", "role": "unknown", "language": "en"}
    return {k: v for k, v in base.items() if k not in (fields or {})}


@router.post("/households")
async def register_household(request: Request, body: OperatorHouseholdIn) -> dict:
    """An operator registers a household over the phone. They must have asked for, and been given,
    consent to automated calls (`consent.calls: true`)."""
    if not body.consent.calls:
        raise HTTPException(422, "record the person's verbal consent to calls (consent.calls: true)")
    db = get_db()
    p = principal(request)
    doc = {
        "_id": new_id("hh"),
        **new_household(),
        **await household_fields(db, body, "operator", p.user_id),
        "name": body.name.strip(),
        "createdAt": utcnow(),
    }
    await db.households.insert_one(doc)
    await audit.log(
        db, "household_registered", "an operator registered a household by phone", householdId=doc["_id"], by=p.user_id
    )
    return out(doc)


@router.patch("/households/{household_id}/record", dependencies=[Depends(require_internal_token)])
async def patch_record(household_id: str, patch: Record) -> dict:
    """Merge a partial record. A changed (non-empty) value is logged as a correction."""
    db = get_db()
    hh = await db.households.find_one({"_id": household_id})
    if hh is None:
        raise HTTPException(404, "household not found")

    now = utcnow()
    current = hh.get("record") or {}
    changes = patch.model_dump(exclude_none=True)
    update: dict[str, Any] = {"$set": {**{f"record.{k}": v for k, v in changes.items()}, "updatedAt": now}}
    corrections = [
        {"field": k, "from": current[k], "to": v, "at": now}
        for k, v in changes.items()
        if k != "confidence" and current.get(k) is not None and current[k] != v
    ]
    if corrections:
        update["$push"] = {"corrections": {"$each": corrections}}
    await db.households.update_one({"_id": household_id}, update)
    return out(await db.households.find_one({"_id": household_id}))
