"""Zones.
GET  /zones                     zones with their status
POST /zones/{id}/status         set a zone's status (Bearer INTERNAL_TOKEN, or an operator): the hook for a
                                county alert feed. set/go starts the dialer.
"""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from api.core.db import get_db
from api.hazard.zones import set_zone_status
from api.routes._util import out

router = APIRouter(prefix="/zones", tags=["zones"])

Status = Literal["ready", "set", "go", "clear"]


class ZoneStatusBody(BaseModel):
    status: Status
    sourceUrl: str | None = None


@router.get("")
async def list_zones() -> list[dict]:
    return [out(z) async for z in get_db().zones.find({}, {"polygon": 0})]


@router.post("/{zone_id}/status")  # access: internal_or_ops (api/core/access.py)
async def zone_status(request: Request, zone_id: str, body: ZoneStatusBody) -> dict:
    """The internal token is the county webhook (`source: webhook`); a signed-in operator is recorded as
    `source: operator` with their user id (`updatedBy`)."""
    p = getattr(request.state, "principal", None)
    source, by = ("operator", p.user_id) if p is not None else ("webhook", None)
    zone = await set_zone_status(get_db(), zone_id, body.status, source=source, source_url=body.sourceUrl, by=by)
    return out(zone)
