"""Offer endpoints. Logic (atomic accept, expiry, revoke) lives in api/assignments.py."""

from collections.abc import Awaitable
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api import assignments as asg
from api import requests as rq
from api.core.access import OPS, owns_assignment, principal
from api.core.db import get_db
from api.routes._util import out

router = APIRouter(prefix="/assignments", tags=["assignments"])


async def _run(coro: Awaitable[dict]) -> dict:
    try:
        return out(await coro)
    except asg.AssignmentError as e:
        raise HTTPException(e.status_code, str(e)) from e
    except rq.RequestError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/{assignment_id}/approve")
async def approve(assignment_id: str) -> dict:
    """Dispatcher approves. The resident hears nothing (approval is not a promise)."""
    return await _run(asg.approve(get_db(), assignment_id))


@router.post("/{assignment_id}/accept")
async def accept(request: Request, assignment_id: str) -> dict:
    """→ {result: accepted | changed}. Exactly one concurrent accept wins."""
    await owns_assignment(get_db(), principal(request), assignment_id)
    res = await asg.accept(get_db(), assignment_id)
    return {"result": res["result"], "assignment": out(res.get("assignment"))}


@router.post("/{assignment_id}/decline")
async def decline(request: Request, assignment_id: str) -> dict:
    await owns_assignment(get_db(), principal(request), assignment_id)
    return await _run(asg.decline(get_db(), assignment_id))


@router.post("/{assignment_id}/cancel")
async def cancel(request: Request, assignment_id: str) -> dict:
    """Driver can't make it (or ops withdraw it) → revoke this one pickup → request reassigning → resident is told.
    The audit says which: "driver cancelled", or "withdrawn by an operator" with the operator's user id."""
    p = principal(request)
    await owns_assignment(get_db(), p, assignment_id)
    if p.role in OPS:
        return await _run(asg.revoke(get_db(), assignment_id, reason="withdrawn by an operator", by=p.user_id))
    return await _run(asg.revoke(get_db(), assignment_id, reason="driver cancelled"))


class ProgressBody(BaseModel):
    status: Literal["en_route", "arrived", "completed"]
    etaMinutes: float | None = Field(default=None, ge=0)


@router.post("/{assignment_id}/progress")
async def progress(request: Request, assignment_id: str, body: ProgressBody) -> dict:
    """Driver app / stand-in drivers: en_route (+ETA, repeat to update), arrived ("Picked up"), completed."""
    await owns_assignment(get_db(), principal(request), assignment_id)
    return await _run(asg.progress(get_db(), assignment_id, body.status, eta_minutes=body.etaMinutes))
