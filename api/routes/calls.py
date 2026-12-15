"""Calls: the call floor reads and POST /calls/dial."""

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel
from pymongo import DESCENDING

from api import requests as rq
from api.agent import dialer
from api.core.access import principal
from api.core.audit import audit_view
from api.core.db import get_db
from api.routes._util import out

router = APIRouter(prefix="/calls", tags=["calls"])

UNANSWERED = ("no_answer", "voicemail", "failed")
HOUSEHOLD_FIELDS = ("address", "simulated", "reach", "role", "record", "corrections", "language", "zoneId")


def _summary(call: dict[str, Any], hh: dict[str, Any] | None) -> dict[str, Any]:
    turns = call.get("turns") or []
    agent = call.get("agent") or {}
    last = turns[-1] if turns else {}
    return {
        "id": call["_id"],
        "householdId": call.get("householdId"),
        "direction": call.get("direction"),
        "language": call.get("language"),
        "startedAt": call.get("startedAt"),
        "endedAt": call.get("endedAt"),
        "updatedAt": call.get("updatedAt") or call.get("startedAt"),
        "outcome": call.get("outcome"),
        "stage": agent.get("stage"),
        "done": bool(agent.get("done") or call.get("endedAt") or call.get("outcome") in UNANSWERED),
        "escalations": agent.get("escalations") or [],
        "turnCount": len(turns),
        "lastText": last.get("text"),
        "lastSpeaker": last.get("speaker"),
        "household": {"id": hh["_id"], **{k: hh.get(k) for k in HOUSEHOLD_FIELDS}} if hh else None,
    }


@router.get("")
async def list_calls(request: Request, limit: int = Query(default=100, ge=1, le=500)) -> list[dict]:
    """Most recently active calls first, with a household summary. For the /calls list."""
    db = get_db()
    calls = [c async for c in db.calls.find({}).sort("updatedAt", DESCENDING).limit(limit)]
    ids = list({c.get("householdId") for c in calls})
    hhs = {h["_id"]: h async for h in db.households.find({"_id": {"$in": ids}})}
    await audit_view(db, principal(request), "calls", list(hhs))
    return [_summary(c, hhs.get(c.get("householdId"))) for c in calls]


@router.get("/{call_id}")
async def get_call(request: Request, call_id: str) -> dict:
    """One call: summary + every turn + the household's open request."""
    db = get_db()
    call = await db.calls.find_one({"_id": call_id})
    if call is None:
        raise HTTPException(404, "call not found")
    hh = await db.households.find_one({"_id": call.get("householdId")})
    await audit_view(db, principal(request), "call", [hh["_id"]] if hh else [])
    req = await db.requests.find_one(
        {"householdId": call.get("householdId"), "status": {"$in": list(rq.OPEN_STATUSES)}}
    )
    return {**_summary(call, hh), "turns": call.get("turns") or [], "request": out(req)}


class DialBody(BaseModel):
    householdId: str


@router.post("/dial")
async def dial(body: DialBody) -> dict:
    """→ {callId}. Real call via Cartesia for real phones, stand-in for simulated homes.
    404 unknown household · 409 already ringing / in a call, or a real household without consent to automated
    calls · 503 Cartesia not configured · 502 Cartesia refused."""
    db = get_db()
    hh = await db.households.find_one({"_id": body.householdId}, {"simulated": 1, "consent": 1})
    if hh is not None and hh.get("simulated") is not True and (hh.get("consent") or {}).get("calls") is not True:
        raise HTTPException(409, "no consent to automated calls")
    try:
        call_id = await dialer.dial(db, body.householdId)
    except dialer.DialError as e:
        raise HTTPException(e.status, str(e)) from e
    return {"callId": call_id}
