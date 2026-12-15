"""Admins: invite operators and admins by email, and list the organization's members."""

from fastapi import APIRouter, Depends, Request

from api import audit
from api.core.access import principal
from api.core.db import get_db
from api.core.workos import WorkOS, get_workos
from api.models.account import InviteIn

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/invites")
async def invite(request: Request, body: InviteIn, wos: WorkOS = Depends(get_workos)) -> dict:
    """WorkOS emails an invitation; accepting it joins the organization with this role.
    → {id, email, role, state, expiresAt}"""
    inv = await wos.invite(body.email, body.role)
    await audit.log(
        get_db(),
        "member_invited",
        f"an admin invited an {body.role}",
        invitationId=inv.get("id"),
        by=principal(request).user_id,
    )
    return {
        "id": inv.get("id"),
        "email": inv.get("email", body.email),
        "role": body.role,
        "state": inv.get("state"),
        "expiresAt": inv.get("expires_at"),
    }


@router.get("/members")
async def members(wos: WorkOS = Depends(get_workos)) -> list[dict]:
    """→ [{userId, email, firstName, lastName, role, status}]"""
    return await wos.list_members()
