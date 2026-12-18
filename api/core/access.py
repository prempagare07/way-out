"""Who may call what: one table, keyed by (method, route path template), enforced on every route.

`enforce_access` is an app-level dependency (api/main.py), so a route missing from ACCESS fails closed, and
tests/test_access.py fails when a route is added without a row. docs/CONTRACT.md "Access" mirrors this table.

Rules:
  public           anyone, no header needed
  internal         `Authorization: Bearer $INTERNAL_TOKEN` (the phone agent, webhooks); never a user token
  internal_or_ops  the internal token, or an operator/admin user token
  signed_in        any valid user token, even one without a role yet (a new sign-up)
  frozenset(roles) a valid user token whose role is in the set

Owner checks (a driver only touches their own vehicle) live in the handlers, through `owns_vehicle`.
"""

import logging
from collections.abc import Iterator
from typing import Literal

from fastapi import HTTPException, status
from fastapi.routing import APIRoute, APIWebSocketRoute
from motor.motor_asyncio import AsyncIOMotorDatabase
from starlette.requests import HTTPConnection

from api.core.audit import audit_view
from api.core.auth import is_internal
from api.core.config import get_settings
from api.core.identity import ROLES, Principal, Role, Unauthenticated, current_principal

log = logging.getLogger(__name__)

Rule = Literal["public", "internal", "internal_or_ops", "signed_in"] | frozenset[Role]

OPS: frozenset[Role] = frozenset({"operator", "admin"})
ANY: frozenset[Role] = frozenset(ROLES)  # type: ignore[arg-type]
ADMIN: frozenset[Role] = frozenset({"admin"})
DRIVER: frozenset[Role] = frozenset({"driver"})
DRIVER_OR_OPS: frozenset[Role] = DRIVER | OPS
RESIDENT_OR_DRIVER: frozenset[Role] = frozenset({"resident", "driver"})

# The simulator is served only outside prod (api/main.py DEV_ROUTERS).
SIM_KEYS: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/sim/seed"),
        ("POST", "/sim/census"),
        ("GET", "/sim/evacuation"),
        ("GET", "/sim/scenario"),
        ("GET", "/sim/control"),
        ("POST", "/sim/control"),
        ("POST", "/sim/drive-test"),
        ("POST", "/sim/drive-test/stop"),
    }
)

ACCESS: dict[tuple[str, str], Rule] = {
    ("GET", "/health"): "public",
    # everyone signed in with a role
    ("GET", "/hazards"): ANY,
    ("GET", "/hazards/fire"): ANY,
    ("GET", "/zones"): ANY,
    ("WS", "/live"): ANY,  # header auth can't work for a browser WebSocket: the handler authenticates
    # any signed-in user, even before they have a role (joining the organization)
    ("GET", "/me"): "signed_in",
    ("POST", "/me/join"): "signed_in",
    # residents and drivers: their own household and driver application
    ("GET", "/me/household"): RESIDENT_OR_DRIVER,
    ("PUT", "/me/household"): RESIDENT_OR_DRIVER,
    ("POST", "/me/driver-application"): RESIDENT_OR_DRIVER,
    ("GET", "/me/driver-application"): RESIDENT_OR_DRIVER,
    ("PUT", "/me/driver-application/consent"): RESIDENT_OR_DRIVER,
    # admins
    ("POST", "/admin/invites"): ADMIN,
    ("GET", "/admin/members"): ADMIN,
    # operators and admins
    ("GET", "/households"): OPS,
    ("POST", "/households"): OPS,
    ("GET", "/drivers/applications"): OPS,
    ("GET", "/drivers/applications/count"): OPS,
    ("POST", "/drivers/applications/{app_id}/approve"): OPS,
    ("POST", "/drivers/applications/{app_id}/reject"): OPS,
    ("GET", "/ops/control"): OPS,
    ("POST", "/ops/control"): OPS,
    ("GET", "/calls"): OPS,
    ("GET", "/calls/{call_id}"): OPS,
    ("POST", "/calls/dial"): OPS,
    ("POST", "/plans/solve"): OPS,
    ("GET", "/plans/latest"): OPS,
    ("GET", "/requests/open"): OPS,
    ("POST", "/requests/{request_id}/escalate"): OPS,
    ("POST", "/requests/{request_id}/close"): OPS,
    ("POST", "/roads/closures"): OPS,
    ("GET", "/vehicles"): OPS,
    ("POST", "/assignments/{assignment_id}/approve"): OPS,
    **dict.fromkeys(SIM_KEYS, OPS),
    # drivers (their own vehicle) and ops (any vehicle)
    ("GET", "/vehicles/{vehicle_id}/run"): DRIVER_OR_OPS,
    ("POST", "/assignments/{assignment_id}/accept"): DRIVER_OR_OPS,
    ("POST", "/assignments/{assignment_id}/decline"): DRIVER_OR_OPS,
    ("POST", "/assignments/{assignment_id}/progress"): DRIVER_OR_OPS,
    ("POST", "/assignments/{assignment_id}/cancel"): DRIVER_OR_OPS,
    # drivers (their own vehicle); ops only on simulated vehicles outside prod (owns_vehicle(drive=True))
    ("POST", "/vehicles/{vehicle_id}/presence"): DRIVER_OR_OPS,
    ("POST", "/vehicles/{vehicle_id}/position"): DRIVER_OR_OPS,
    ("POST", "/vehicles/{vehicle_id}/safety"): DRIVER_OR_OPS,
    ("POST", "/hazards/photo"): DRIVER_OR_OPS,
    # the phone agent and webhooks
    ("POST", "/agent/start"): "internal",
    ("POST", "/agent/turn"): "internal",
    ("GET", "/persona"): "internal",
    ("GET", "/persona/{household_id}"): "internal",
    ("PATCH", "/persona/{household_id}"): "internal",
    ("DELETE", "/persona/{household_id}"): "internal",
    ("DELETE", "/persona/volunteers/{vehicle_id}"): "internal",
    ("PATCH", "/households/{household_id}/record"): "internal",
    ("POST", "/zones/{zone_id}/status"): "internal_or_ops",
}


def iter_routes(app) -> Iterator[APIRoute | APIWebSocketRoute]:
    """Every API route of `app` (HTTP and WebSocket), through included routers. Docs pages and mounts
    (the /voice sub-app) are not API routes and are skipped."""

    def walk(routes, prefix: str) -> Iterator[APIRoute | APIWebSocketRoute]:
        for r in routes:
            if isinstance(r, APIRoute | APIWebSocketRoute):
                yield r
            elif hasattr(r, "original_router"):  # FastAPI ≥0.163 keeps included routers as branches
                ctx_prefix = getattr(getattr(r, "include_context", None), "prefix", "") or ""
                if ctx_prefix or prefix:
                    # scope["route"].path would then lack the include prefix and ACCESS lookups would miss.
                    raise RuntimeError("include_router(prefix=...) is not supported; put the prefix on the router")
                yield from walk(r.original_router.routes, prefix + ctx_prefix)

    yield from walk(app.routes, "")


def _forbidden() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, "not allowed for your role")


async def enforce_access(conn: HTTPConnection) -> Principal | None:
    """App dependency: look the route up in ACCESS and check the caller. Sets `request.state.principal`."""
    if conn.scope["type"] != "http":
        return None  # WebSocket: /live authenticates with its first message (no headers in browsers)
    route = conn.scope.get("route")
    method = conn.scope["method"]
    key = ("GET" if method == "HEAD" else method, getattr(route, "path", ""))  # HEAD reads what GET reads
    rule = ACCESS.get(key)
    if rule is None:
        log.error("route %s %s has no access rule; refusing", *key)
        raise _forbidden()
    conn.state.principal = None
    if rule == "public":
        return None
    authorization = conn.headers.get("authorization", "")
    if rule == "internal":
        if not is_internal(authorization):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad or missing internal token")
        return None
    if rule == "internal_or_ops" and is_internal(authorization):
        return None
    p = await current_principal(authorization)  # 401 on a missing, malformed or invalid token
    conn.state.principal = p
    if rule == "signed_in":
        return p
    allowed = OPS if rule == "internal_or_ops" else rule
    if p.role not in allowed:
        raise _forbidden()
    return p


def principal(request: HTTPConnection) -> Principal:
    """The signed-in caller, in a handler on a role route."""
    p = getattr(request.state, "principal", None)
    if p is None:
        raise Unauthenticated()
    return p


async def owns_vehicle(db: AsyncIOMotorDatabase, p: Principal, vehicle_id: str, *, drive: bool = False) -> dict:
    """→ the vehicle, or 403 (audited as `denied`). A driver passes only for their own vehicle
    (`ownerUserId`). Ops pass for any vehicle; with `drive=True` (moving it as its driver: presence,
    position, safety) ops pass only for simulated vehicles, and never in prod. 404 only for ops."""
    v = await db.vehicles.find_one({"_id": vehicle_id})
    if p.role in OPS:
        if v is None:
            raise HTTPException(404, "vehicle not found")
        if not drive or (v.get("simulated") is True and get_settings().env != "prod"):
            return v
    elif p.role == "driver" and v is not None and v.get("ownerUserId") == p.user_id:
        return v
    await audit_view(db, p, "denied", [vehicle_id])
    raise _forbidden()


async def owns_assignment(db: AsyncIOMotorDatabase, p: Principal, assignment_id: str) -> None:
    """403 unless the caller may act on this offer's vehicle (see owns_vehicle). An unknown offer is left to
    the handler for ops (its usual 404/changed) and is a 403 for drivers."""
    a = await db.assignments.find_one({"_id": assignment_id}, {"vehicleId": 1})
    if a is None:
        if p.role in OPS:
            return
        await audit_view(db, p, "denied", [assignment_id])
        raise _forbidden()
    await owns_vehicle(db, p, a["vehicleId"])
