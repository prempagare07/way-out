"""Driver applications, for ops: list them, approve (WorkOS role `driver` + their own real vehicle), reject."""

import logging
from datetime import timedelta
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from api import audit
from api.core.access import principal
from api.core.audit import audit_view
from api.core.db import get_db
from api.core.util import new_id, utcnow
from api.core.workos import WorkOS, WorkOSError, get_workos, role_of
from api.routes._util import out

log = logging.getLogger(__name__)
router = APIRouter(prefix="/drivers", tags=["drivers"])

KEEP_ROLE = ("driver", "operator", "admin")  # approving never demotes ops
OPS_ROLES = ("operator", "admin")  # can't also drive: approving their application is a 409
LIST_CAP = 500
LEASE = timedelta(minutes=2)  # an approval that holds its lease longer than this died part-way
BUSY = "Someone else is approving this application"


@router.get("/applications")
async def list_applications(
    request: Request, status: str = Query(default="pending", pattern="^(pending|approved|rejected|all)$")
) -> dict:
    """→ {applications, truncated}. Pending (the default), approved or rejected: oldest first (the queue).
    `all`: newest first (history). At most 500; `truncated: true` when there were more. Shows applicants'
    addresses: audited."""
    db = get_db()
    q = {} if status == "all" else {"status": status}
    order = -1 if status == "all" else 1
    rows = await db.driverApplications.find(q).sort([("createdAt", order), ("_id", order)]).to_list(LIST_CAP + 1)
    truncated = len(rows) > LIST_CAP
    rows = rows[:LIST_CAP]
    await audit_view(db, principal(request), "driverApplications", [a["_id"] for a in rows])
    return {"applications": [out(a) for a in rows], "truncated": truncated}


@router.get("/applications/count")
async def count_applications() -> dict:
    """→ {pending: n}. A number only (no names or addresses), so it isn't audited; the console's link uses it."""
    return {"pending": await get_db().driverApplications.count_documents({"status": "pending"})}


async def _decide(db, app_id: str, to: str, by: str, extra: dict | None = None) -> dict:
    """pending → `to`, atomically (plus `extra` fields in the same write). 404 unknown, 409 already decided."""
    unset = {"openFor": ""} if to == "rejected" else {}
    app = await db.driverApplications.find_one_and_update(
        {"_id": app_id, "status": "pending"},
        {
            "$set": {"status": to, "decidedBy": by, "decidedAt": utcnow(), **(extra or {})},
            **({"$unset": unset} if unset else {}),
        },
        return_document=ReturnDocument.AFTER,
    )
    if app is None:
        if await db.driverApplications.count_documents({"_id": app_id}, limit=1):
            raise HTTPException(409, "this application was already decided")
        raise HTTPException(404, "application not found")
    return app


async def _claim_for_approval(db, app_id: str, by: str, lease: str) -> tuple[dict, bool]:
    """→ (application, resumed), holding the approval lease (`approving`). pending → approved atomically; or an
    application already approved whose car was never made (a failure after the flip) is resumed, but only
    when no one holds a lease on it, or theirs is older than LEASE (they died part-way). Fully approved (has
    a car) → 409; another approval at work → 409 BUSY."""
    now = utcnow()
    hold = {"approving": lease, "approvingAt": now}
    try:
        return await _decide(db, app_id, "approved", by, hold), False
    except HTTPException as e:
        if e.status_code != 409:
            raise
        app = await db.driverApplications.find_one_and_update(
            {
                "_id": app_id,
                "status": "approved",
                "vehicleId": {"$exists": False},
                "$or": [{"approving": {"$exists": False}}, {"approvingAt": {"$lt": now - LEASE}}],
            },
            {"$set": hold},
            return_document=ReturnDocument.AFTER,
        )
        if app is not None:
            return app, True
        if await db.driverApplications.count_documents(
            {"_id": app_id, "status": "approved", "vehicleId": {"$exists": False}}, limit=1
        ):
            raise HTTPException(409, BUSY) from None
        raise


async def _ensure_driver_role(wos: WorkOS, uid: str) -> None:
    m = await wos.find_membership(uid)
    if m is None:
        await wos.create_membership(uid, "driver")
    elif role_of(m) not in KEEP_ROLE:
        await wos.set_role(m["id"], "driver")


@router.post("/applications/{app_id}/approve")
async def approve(request: Request, app_id: str, wos: WorkOS = Depends(get_workos)) -> dict:
    """Approve: the WorkOS role becomes `driver` and they get their own real vehicle (`ownerUserId`).
    The role shows in their token on their next session refresh. → {application, vehicleId}

    Every step is idempotent, so approving again after a failure part-way finishes the job (409 only once
    the application has its car). One approval at a time: the claim takes a lease (`approving`, cleared when
    done); a second approve meanwhile is 409 BUSY, and only the lease holder sends it back to pending on a
    WorkOS failure. A lease older than 2 minutes died part-way and is taken over."""
    db = get_db()
    p = principal(request)
    pending = await db.driverApplications.find_one({"_id": app_id}, {"userId": 1})
    if pending is not None and role_of(await wos.find_membership(pending["userId"]) or {}) in OPS_ROLES:
        # the application stays pending; reject it to clear the queue
        raise HTTPException(409, "Operators and admins can't be drivers")
    lease = uuid4().hex
    app, resumed = await _claim_for_approval(db, app_id, p.user_id, lease)
    uid = app["userId"]
    try:
        await _ensure_driver_role(wos, uid)
    except WorkOSError:
        # back to pending so it shows in the queue again; no vehicle was made. Only the lease holder reverts.
        await db.driverApplications.update_one(
            {"_id": app_id, "status": "approved", "vehicleId": {"$exists": False}, "approving": lease},
            {
                "$set": {"status": "pending"},
                "$unset": {"decidedBy": "", "decidedAt": "", "approving": "", "approvingAt": ""},
            },
        )
        raise
    try:
        try:
            vehicle = await _own_car(db, app, uid)
        except DuplicateKeyError:  # a stale lease's holder came back and made it first: one car per driver
            vehicle = await db.vehicles.find_one({"ownerUserId": uid, "simulated": False})
    except Exception:
        # failed here (not crashed): give the lease back so approving again resumes at once
        await db.driverApplications.update_one(
            {"_id": app_id, "approving": lease}, {"$unset": {"approving": "", "approvingAt": ""}}
        )
        raise
    await db.driverApplications.update_one(
        {"_id": app_id}, {"$set": {"vehicleId": vehicle["_id"]}, "$unset": {"approving": "", "approvingAt": ""}}
    )
    await audit.log(
        db,
        "driver_approved",
        "a driver application was approved" + (" (resumed)" if resumed else ""),
        applicationId=app_id,
        vehicleId=vehicle["_id"],
        by=p.user_id,
    )
    done = {k: v for k, v in app.items() if k not in ("approving", "approvingAt")}
    return {"application": out({**done, "vehicleId": vehicle["_id"]}), "vehicleId": vehicle["_id"]}


async def _own_car(db, app: dict, uid: str) -> dict:
    """The driver's one real car (unique on ownerUserId among real cars): made on first approval, found after."""
    return await db.vehicles.find_one_and_update(
        # one car per driver: a resumed approval finds the car an earlier attempt made and leaves it as it is
        {"ownerUserId": uid, "simulated": False},
        {
            # the car carries the consent the driver gave (PUT /me/driver-application/consent keeps it current)
            "$set": {"consent": app.get("consent", {})},
            "$setOnInsert": {
                "_id": new_id("vh"),
                "kind": "neighbor",
                "driverName": app["name"][:30],
                "phone": app["phone"],
                "capacity": {"seats": app["seats"], "wheelchair": 1 if app["wheelchair"] else 0, "stretcher": 0},
                "crew": 1,
                "lift": False,
                "location": app["location"],
                "homeAddress": app["address"],
                "heading": 0,
                "speedMps": 0,
                "status": "idle",
                "safety": {"state": "ok"},
                "simulated": False,
                "ownerUserId": uid,
                "lastSeenAt": utcnow(),
            },
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )


@router.post("/applications/{app_id}/reject")
async def reject(request: Request, app_id: str) -> dict:
    """Reject: the role stays as it is. They may apply again. → the application"""
    db = get_db()
    p = principal(request)
    app = await _decide(db, app_id, "rejected", p.user_id)
    await audit.log(db, "driver_rejected", "a driver application was rejected", applicationId=app_id, by=p.user_id)
    return out(app)
