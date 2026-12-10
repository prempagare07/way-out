from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

# Never sent by `out` (every route's serializer) or /live; only token-gated views like /persona show them.
# phoneKey is a short hash of the number, cheap to reverse. Add any new private field here.
PRIVATE_FIELDS = frozenset({"phone", "standInPhone", "phoneKey"})


def out(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """A Mongo document as sent on the wire: `_id` → `id`, private fields dropped."""
    if doc is None:
        return None
    wire = {k: v for k, v in doc.items() if k not in PRIVATE_FIELDS and k != "_id"}
    return {"id": doc["_id"], **wire} if "_id" in doc else wire


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """IDs look like `rq_3f9a1c0b2d4e` (CONTRACT §1)."""
    return f"{prefix}_{uuid4().hex[:12]}"


def aware(dt: datetime | None) -> datetime | None:
    """Mongo drivers may hand back naive UTC datetimes; make them comparable."""
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=UTC)
