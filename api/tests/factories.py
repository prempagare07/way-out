"""Test data factories."""

import time
from datetime import timedelta

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from api.core.util import new_id, utcnow

AUTH = {"Authorization": "Bearer test-token"}

# ── WorkOS test tokens ────────────────────────────────────────────────────────
_TEST_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
TEST_PUBLIC_KEY = _TEST_KEY.public_key()
_TEST_PRIVATE_PEM = _TEST_KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
)


def token_for(role: str | None, user_id: str = "user_test", *, algorithm: str = "RS256", **claims) -> str:
    """A WorkOS-shaped access token signed with the test RSA key. A claim set to None is removed."""
    now = int(time.time())
    body = {
        "iss": "https://api.workos.com/user_management/client_test",
        "client_id": "client_test",
        "org_id": "org_test",
        "sub": user_id,
        "sid": "session_test",
        "iat": now,
        "exp": now + 300,
    }
    if role is not None:
        body["role"] = role
    body.update(claims)
    body = {k: v for k, v in body.items() if v is not None}
    return jwt.encode(body, _TEST_PRIVATE_PEM, algorithm=algorithm)


# ── factories ─────────────────────────────────────────────────────────────────
async def make_household(db, **kw) -> dict:
    doc = {
        "_id": new_id("hh"),
        "address": "1225 N SR 89A, Sedona, AZ",
        "location": {"type": "Point", "coordinates": [-111.73, 34.93]},
        "zoneId": "zone_oak_creek_14",
        "phone": "+15550000000",
        "language": "en",
        "simulated": True,
        "record": {},
        "corrections": [],
        "reach": "not_called",
        "role": "unknown",
        **kw,
    }
    await db.households.insert_one(doc)
    return doc


async def make_request(db, status="received", **kw) -> dict:
    hh = await make_household(db)
    doc = {
        "_id": new_id("rq"),
        "householdId": hh["_id"],
        "status": status,
        "need": {"seats": 2, "wheelchair": 1, "stretcher": 0, "crew": 2, "lift": True},
        "deadlineAt": utcnow() + timedelta(minutes=30),
        "priority": 1.0,
        "escalation": None,
        "dupOf": None,
        "version": 1,
        "createdAt": utcnow(),
        "updatedAt": utcnow(),
        **kw,
    }
    await db.requests.insert_one(doc)
    return doc


async def make_vehicle(db, **kw) -> dict:
    doc = {
        "_id": new_id("vh"),
        "kind": "paratransit",
        "driverName": "Luis",
        "phone": "+15550000001",
        "capacity": {"seats": 4, "wheelchair": 1, "stretcher": 0},
        "crew": 2,
        "lift": True,
        "location": {"type": "Point", "coordinates": [-111.76, 34.87]},
        "status": "idle",
        "safety": {"state": "ok"},
        "simulated": True,
        **kw,
    }
    await db.vehicles.insert_one(doc)
    return doc


async def make_assignment(db, request_id, vehicle_id, status="proposed", **kw) -> dict:
    doc = {
        "_id": new_id("as"),
        "requestId": request_id,
        "vehicleId": vehicle_id,
        "planVersion": 1,
        "stopOrder": 0,
        "etaMinutes": 7.0,
        "status": status,
        **kw,
    }
    await db.assignments.insert_one(doc)
    return doc
