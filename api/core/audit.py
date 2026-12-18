"""Who looked at what: one `audit` doc per ops view of residents' data, and one per denied action.

Separate from api/audit.py (`auditLog`, the dispatch story). Never stores the data itself, only IDs.
"""

from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import ReturnDocument

from api.core.identity import Principal
from api.core.util import new_id, utcnow

MAX_IDS = 100  # a 6,000-home list would otherwise write ~100 KB per view
COALESCE_S = 600  # a polled view (a run) writes at most one doc per person, thing and 10-minute window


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


async def audit_polled_view(db: AsyncIOMotorDatabase, p: Principal, kind: str, subject: str, ids: list[str]) -> None:
    """Like audit_view, for a screen that re-reads the same thing every few seconds (Fleet polls runs).
    One doc per (person, kind, subject) per fixed 10-minute window, keyed by its _id and upserted, so the
    database itself coalesces: no in-process state, right across restarts and instances. The doc keeps every
    household shown in that window (`ids`, a set) and `at` = the window's first view, `lastAt` = its last."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return
    now = utcnow()
    window = int(now.timestamp()) // COALESCE_S
    doc = await db.audit.find_one_and_update(
        {"_id": f"av_{kind}_{p.user_id}_{subject}_{window}"},
        {
            "$setOnInsert": {"userId": p.user_id, "role": p.role, "kind": kind, "vehicleId": subject, "at": now},
            "$addToSet": {"ids": {"$each": ids[:MAX_IDS]}},
            "$max": {"lastAt": now},
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    count = len(doc.get("ids") or [])  # how many households this window showed
    if doc.get("count") != count:
        await db.audit.update_one({"_id": doc["_id"]}, {"$set": {"count": count}})
