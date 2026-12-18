"""The operators' off switch, served in prod too: `realCalls` (may the dialer and callbacks ring real phones)
and `fireZones` (may the simulated fire move zones). Same `simControl` doc and keys as /sim/control, which
prod doesn't serve."""

from fastapi import APIRouter, Request

from api import audit
from api.core.access import principal
from api.core.db import get_db
from api.core.util import utcnow
from api.dispatch.loop import request_replan, sim_control
from api.models.account import OpsControlIn

router = APIRouter(prefix="/ops", tags=["ops"])


async def _view(db) -> dict:
    flags = await sim_control(db)  # both default to on
    return {"realCalls": bool(flags["realCalls"]), "fireZones": bool(flags["fireZones"])}


@router.get("/control")
async def get_control() -> dict:
    """→ {realCalls, fireZones}"""
    return await _view(get_db())


@router.post("/control")
async def set_control(request: Request, body: OpsControlIn) -> dict:
    """`{realCalls?, fireZones?}` (partial) → {realCalls, fireZones}"""
    db = get_db()
    changes = {f"standIns.{k}": v for k, v in body.model_dump(exclude_none=True).items()}
    if changes:
        await db.simControl.update_one({"_id": "sim"}, {"$set": {**changes, "updatedAt": utcnow()}}, upsert=True)
        request_replan()  # as /sim/control does
        said = ", ".join(f"{k.split('.')[1]}={'on' if v else 'off'}" for k, v in changes.items())
        await audit.log(db, "ops_control", said, by=principal(request).user_id)
    return await _view(db)
