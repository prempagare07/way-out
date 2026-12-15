"""Who looked at what: one `audit` doc per ops view of residents' data, and one per denied action.

Separate from api/audit.py (`auditLog`, the dispatch story). Never stores the data itself, only IDs.
"""

from motor.motor_asyncio import AsyncIOMotorDatabase

from api.core.identity import Principal
from api.core.util import new_id, utcnow


async def audit_view(db: AsyncIOMotorDatabase, p: Principal, kind: str, ids: list[str]) -> None:
    await db.audit.insert_one(
        {"_id": new_id("av"), "userId": p.user_id, "role": p.role, "kind": kind, "ids": list(ids), "at": utcnow()}
    )
