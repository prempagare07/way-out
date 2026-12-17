"""POST /agent/start, POST /agent/turn. Bearer INTERNAL_TOKEN."""

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.agent import session
from api.core.auth import require_internal_token
from api.core.config import get_settings
from api.core.db import get_db
from api.core.util import new_id

log = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["agent"], dependencies=[Depends(require_internal_token)])


class StartBody(BaseModel):
    householdId: str | None = None
    callType: Literal["outbound", "callback", "inbound"] = "inbound"
    callId: str | None = None
    # Cartesia doesn't hand our dynamic variables to SDK agents, so the voice agent also sends what
    # it does know: Cartesia's own call id (the dialer stored it) and the phone numbers.
    cartesiaCallId: str | None = None
    callerPhone: str | None = None  # inbound: who is calling us


class TurnBody(BaseModel):
    callId: str
    householdId: str
    text: str = Field(max_length=2000)
    language: Literal["en", "es"] = "en"


@router.post("/start")
async def agent_start(body: StartBody) -> dict:
    """→ {say: [str], stage, callId, householdId, callType}

    Which call is this? In order: the call we dialed (matched by Cartesia's call id), then the household
    with the caller's number (inbound; only when exactly one real household holds it). The ids in the body
    count only in dev and test (S10): anywhere else the token must not be a way to act as any household.
    """
    db = get_db()
    # Body ids are the dev/test fallback only; otherwise start from nothing and resolve on the server.
    trust_body = get_settings().env in ("dev", "test")
    call_id, household_id = (body.callId, body.householdId) if trust_body else (None, None)
    call_type = body.callType
    if body.cartesiaCallId:
        ours = await db.calls.find_one({"cartesiaCallId": body.cartesiaCallId})
        if ours:
            call_id, household_id, call_type = ours["_id"], ours["householdId"], ours.get("direction", "outbound")
    if (not household_id or not call_id) and body.callerPhone:
        hh = await household_by_phone(db, body.callerPhone)
        if hh:
            household_id, call_type = hh["_id"], "inbound"
            call_id = call_id or f"call_in_{body.cartesiaCallId or new_id('c')}"
    if not household_id or not call_id:
        raise HTTPException(404, "can't tell which household this call is for")
    out = await session.start(db, household_id, call_type, call_id)
    return {**out, "callId": call_id, "householdId": household_id, "callType": call_type}


async def household_by_phone(db, phone: str) -> dict | None:
    """The one real household with this number, or None. Numbers aren't verified yet (AUDIT S13): when two
    real households hold the same number, the caller could be either, so they're an unknown caller."""
    homes = await db.households.find({"phone": phone, "simulated": {"$ne": True}}).to_list(2)
    if len(homes) > 1:
        n = await db.households.count_documents({"phone": phone, "simulated": {"$ne": True}})
        log.warning("inbound call: %d real households share the caller's number; treated as unknown", n)
        return None
    return homes[0] if homes else None


@router.post("/turn")
async def agent_turn(body: TurnBody) -> dict:
    """→ {say: [str], stage, done, record, requestStatus}

    interpreter (api/agent/interpreter.py) → state machine (flow.py) → templates.py → honesty.py
    """
    db = get_db()
    # Only a call that /agent/start recorded for this very household may take turns.
    if not await db.calls.find_one({"_id": body.callId, "householdId": body.householdId}, {"_id": 1}):
        raise HTTPException(409, "no started call matches this callId and householdId")
    return await session.turn(db, body.callId, body.householdId, body.text, body.language)
