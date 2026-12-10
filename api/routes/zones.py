"""Zones.
GET  /zones                     zones with their status
POST /zones/{id}/status         set a zone's status (Bearer INTERNAL_TOKEN): the hook for a county alert feed.
                                set/go starts the dialer.
"""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api.core.auth import require_internal_token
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


@router.post("/{zone_id}/status", dependencies=[Depends(require_internal_token)])
async def zone_status(zone_id: str, body: ZoneStatusBody) -> dict:
    zone = await set_zone_status(get_db(), zone_id, body.status, source="webhook", source_url=body.sourceUrl)
    return out(zone)
