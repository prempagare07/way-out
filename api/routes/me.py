"""The signed-in person's own account: who they are, joining the organization, their household, and their
application to drive. Every query here is scoped to the caller's user ID, so nobody reads someone else's."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from api.core import ratelimit
from api.core.access import principal
from api.core.config import get_settings
from api.core.db import get_db
from api.core.util import new_id, utcnow
from api.core.workos import WorkOS, WorkOSError, get_workos, role_of
from api.models.account import CONSENT_TEXT_VERSION, Consent, DriverApplicationIn, MyHouseholdIn
from api.requests import OPEN_STATUSES
from api.routes._util import out
from api.routes.households import household_fields, new_household

log = logging.getLogger(__name__)
router = APIRouter(prefix="/me", tags=["me"])

OPEN_APPLICATION = ("pending", "approved")


async def _latest_application(db, user_id: str) -> dict | None:
    rows = await db.driverApplications.find({"userId": user_id}).sort("createdAt", -1).limit(1).to_list(1)
    return rows[0] if rows else None


@router.get("")
async def me(request: Request) -> dict:
    """→ {userId, email, role, household, driverApplication, vehicleIds}. `role` is the token's (null before
    joining or until the session refreshes after a change). `email` is null when WorkOS can't be reached.
    `vehicleIds`: a driver's own real vehicles (sorted); [] for every other role."""
    p = principal(request)
    db = get_db()
    email = None
    try:
        email = (await get_workos().get_user(p.user_id)).get("email")
    except HTTPException as e:  # not configured, or WorkOS down: the page still loads
        log.warning("GET /me without email (%s)", e.status_code)
    app = await _latest_application(db, p.user_id)
    return {
        "userId": p.user_id,
        "email": email,
        "role": p.role,
        "household": await db.households.count_documents({"ownerUserId": p.user_id}, limit=1) > 0,
        "driverApplication": app["status"] if app else None,
        "vehicleIds": await _own_vehicle_ids(db, p.user_id) if p.role == "driver" else [],
    }


async def _own_vehicle_ids(db, user_id: str) -> list[str]:
    rows = await db.vehicles.find({"ownerUserId": user_id, "simulated": {"$ne": True}}, {"_id": 1}).to_list(50)
    return sorted(r["_id"] for r in rows)


@router.post("/join")
async def join(request: Request, wos: WorkOS = Depends(get_workos)) -> dict:
    """Make sure the caller is a member of the Way Out organization. Idempotent.

    New members get `resident`. A verified email listed in ADMIN_EMAILS is promoted to `admin`. Never
    demotes. The new role shows in the token after the session refreshes."""
    p = principal(request)
    ratelimit.check(f"join:{p.user_id}", 10, 60)
    user = await wos.get_user(p.user_id)
    m = await wos.find_membership(p.user_id)
    if m is None:
        try:
            m = await wos.create_membership(p.user_id, "resident")
        except WorkOSError as e:  # a concurrent join created it first
            m = await wos.find_membership(p.user_id) if 400 <= e.upstream < 500 else None
            if m is None:
                raise
    if m.get("status") == "inactive":  # deactivated by an admin: joining again doesn't undo that
        raise HTTPException(403, "your membership is not active; ask an admin")
    role = role_of(m)
    email = (user.get("email") or "").strip().lower()
    if role != "admin" and user.get("email_verified") is True and email in get_settings().admin_email_set:
        m = await wos.set_role(m["id"], "admin")
        role = role_of(m) or "admin"
        log.info("promoted %s to admin (ADMIN_EMAILS)", p.user_id)
    return {"role": role, "organizationId": wos.organization_id}


async def _with_request(db, hh: dict | None) -> dict | None:
    """The household as the resident sees it, with `request`: its latest open ride request (not closed, not a
    duplicate) as {id, status, updatedAt}, or null. /me shows where the ride stands from it after a reload."""
    if hh is None:
        return None
    rows = (
        await db.requests.find(
            {"householdId": hh["_id"], "status": {"$in": sorted(OPEN_STATUSES)}, "dupOf": None},
            {"status": 1, "updatedAt": 1},
        )
        .sort("updatedAt", -1)
        .limit(1)
        .to_list(1)
    )
    req = {"id": rows[0]["_id"], "status": rows[0]["status"], "updatedAt": rows[0].get("updatedAt")} if rows else None
    return {**out(hh), "request": req}


@router.get("/household")
async def get_household(request: Request) -> dict | None:
    """→ the caller's household with its open `request` (see _with_request), or null before they've saved one."""
    db = get_db()
    return await _with_request(db, await db.households.find_one({"ownerUserId": principal(request).user_id}))


@router.put("/household")
async def put_household(request: Request, body: MyHouseholdIn) -> dict:
    """Create or update the caller's one household. Consent is stamped (time, wording version, `self`).
    `phone` may be left out once the household exists (the stored number is kept); the first save needs it."""
    p = principal(request)
    ratelimit.check(f"household:{p.user_id}", 20, 3600)
    db = get_db()
    fields = await household_fields(db, body, "self", p.user_id)
    # Without a phone, only an existing household is updated (never upserted), so none is made without one.
    doc = await db.households.find_one_and_update(
        {"ownerUserId": p.user_id},
        {"$set": fields, "$setOnInsert": {"_id": new_id("hh"), **new_household(fields), "createdAt": utcnow()}},
        upsert=body.phone is not None,
        return_document=ReturnDocument.AFTER,
    )
    if doc is None:
        raise HTTPException(
            422, [{"type": "missing", "loc": ["body", "phone"], "msg": "a phone number is needed the first time"}]
        )
    return await _with_request(db, doc)


@router.post("/driver-application")
async def apply_to_drive(request: Request, body: DriverApplicationIn) -> dict:
    """Apply to drive. One open application (pending or approved) at a time; after a rejection, apply again.
    An operator approves it (POST /drivers/applications/{id}/approve)."""
    p = principal(request)
    ratelimit.check(f"apply:{p.user_id}", 5, 3600)
    db = get_db()
    if await db.driverApplications.count_documents({"userId": p.user_id, "status": {"$in": OPEN_APPLICATION}}):
        raise HTTPException(409, "you already have a driver application")
    now = utcnow()
    doc = {
        "_id": new_id("da"),
        "userId": p.user_id,
        "name": body.name.strip(),
        "phone": body.phone,
        "seats": body.seats,
        "wheelchair": body.wheelchair,
        "address": " ".join(body.address.split()),
        "location": {"type": "Point", "coordinates": [round(body.lon, 6), round(body.lat, 6)]},
        "consent": {**body.consent.model_dump(), "at": now, "textVersion": CONSENT_TEXT_VERSION, "source": "self"},
        "status": "pending",
        "openFor": p.user_id,  # unique while pending or approved, so two quick submits can't both land
        "createdAt": now,
    }
    try:
        await db.driverApplications.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, "you already have a driver application") from None
    return out(doc)


@router.put("/driver-application/consent")
async def change_driver_consent(request: Request, body: Consent) -> dict:
    """`{calls, texts}`: change the consent on the caller's open (pending or approved) application, and on the car
    an approval gave them. Stamped like a household's. 404 without an open application. → the application"""
    p = principal(request)
    db = get_db()
    consent = {**body.model_dump(), "at": utcnow(), "textVersion": CONSENT_TEXT_VERSION, "source": "self"}
    app = await db.driverApplications.find_one_and_update(
        {"userId": p.user_id, "status": {"$in": OPEN_APPLICATION}},
        {"$set": {"consent": consent}},
        return_document=ReturnDocument.AFTER,
    )
    if app is None:
        raise HTTPException(404, "no open driver application")
    if app.get("vehicleId"):
        own_car = {"_id": app["vehicleId"], "ownerUserId": p.user_id}
        await db.vehicles.update_one(own_car, {"$set": {"consent": consent}})
    return out(app)


@router.get("/driver-application")
async def my_application(request: Request) -> dict | None:
    """→ the caller's latest driver application, or null."""
    return out(await _latest_application(get_db(), principal(request).user_id))
