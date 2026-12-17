"""Who looked at what: one `audit` doc per ops view of residents' data, and one per denied action.

Separate from api/audit.py (`auditLog`, the dispatch story). Never stores the data itself, only IDs.
"""

from motor.motor_asyncio import AsyncIOMotorDatabase

from api.core.identity import Principal
from api.core.util import new_id, utcnow

MAX_IDS = 100  # a 6,000-home list would otherwise write ~100 KB per view


async def audit_view(db: AsyncIOMotorDatabase, p: Principal, kind: str, ids: list[str]) -> None:
    """One doc per view that showed someone's data. A view of nobody (an empty run, an empty list) writes
    nothing: the Fleet screen polls runs every few seconds. Docs expire after 90 days (api/core/db.py)."""
    ids = list(ids)
    if not ids:
        return
    doc = {
        "_id": new_id("av"),
        "userId": p.user_id,
        "role": p.role,
        "kind": kind,
        "count": len(ids),
        "ids": ids[:MAX_IDS],
        "at": utcnow(),
    }
    if len(ids) > MAX_IDS:
        doc["truncated"] = True
    await db.audit.insert_one(doc)
