"""The route-by-role access table (api/core/access.py), enforced on every route."""

import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.routing import APIWebSocketRoute
from httpx import ASGITransport, AsyncClient

from api.core import access
from api.core.access import ACCESS, OPS, iter_routes
from api.tests.factories import AUTH, make_assignment, make_household, make_request, make_vehicle, token_for

CONTRACT = Path(__file__).resolve().parents[2] / "docs" / "CONTRACT.md"
ROLES = ("admin", "operator", "driver", "resident")
CALLERS = ("anonymous", *ROLES, "no_role", "internal")

# Allowed calls must not change much: a bad query makes the handler 422 after access has passed.
SAFE_QUERY = {
    ("POST", "/sim/seed"): {"homes": 0},
    ("POST", "/sim/drive-test"): {"homes": 1},
    ("POST", "/sim/census"): {"perSecond": -1},
}


def _headers(caller: str) -> dict[str, str]:
    if caller == "anonymous":
        return {}
    if caller == "internal":
        return dict(AUTH)
    role = None if caller == "no_role" else caller
    return {"Authorization": f"Bearer {token_for(role, user_id='user_driver' if caller == 'driver' else 'user_x')}"}


def _expected(rule, caller: str) -> str:
    """→ "allowed" | "401" | "403"."""
    if rule == "public":
        return "allowed"
    if rule == "internal":
        return "allowed" if caller == "internal" else "401"
    if caller == "anonymous":
        return "401"
    if rule == "internal_or_ops":
        return "allowed" if caller in ("internal", *OPS) else "403"
    if caller == "internal":  # the internal token is not a user token
        return "401"
    if rule == "signed_in":
        return "allowed"
    return "allowed" if caller in rule else "403"


def _http_routes():
    from api.main import create_app

    return sorted(
        (m, r.path) for r in iter_routes(create_app()) if not isinstance(r, APIWebSocketRoute) for m in r.methods
    )


async def _seed(db) -> dict[str, str]:
    v = await make_vehicle(db, ownerUserId="user_driver")
    req = await make_request(db, status="offered")
    a = await make_assignment(db, req["_id"], v["_id"], status="offered")
    return {
        "vehicle_id": v["_id"],
        "assignment_id": a["_id"],
        "request_id": req["_id"],
        "household_id": req["householdId"],
        "call_id": "call_missing",
        "zone_id": "zone_missing",
        "app_id": "app_missing",
    }


def test_every_route_is_in_the_table():
    from api.main import create_app

    keys = set()
    for r in iter_routes(create_app()):
        if isinstance(r, APIWebSocketRoute):
            keys.add(("WS", r.path))
        else:
            keys.update((m, r.path) for m in r.methods)
    assert keys - ACCESS.keys() == set(), "routes missing from the access table"
    # sim rows exist only outside prod; everything else in the table must be a real route now
    assert ACCESS.keys() - keys == set(), "stale access-table rows"


def test_sim_rows_are_the_only_ones_prod_may_lack(monkeypatch):
    from api.core.config import get_settings
    from api.main import create_app

    monkeypatch.setattr(get_settings(), "env", "prod")
    keys = {(m, r.path) for r in iter_routes(create_app()) for m in (getattr(r, "methods", None) or {"WS"})}
    missing = ACCESS.keys() - keys
    assert missing and all(p.startswith("/sim/") for _, p in missing)
    assert missing == access.SIM_KEYS


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize("route", _http_routes(), ids=lambda r: f"{r[0]} {r[1]}" if isinstance(r, tuple) else r)
async def test_access_matrix(db, route, caller):
    from api.main import create_app

    method, template = route
    ids = await _seed(db)
    path = re.sub(r"\{(\w+)\}", lambda m: ids[m.group(1)], template)
    want = _expected(ACCESS[route], caller)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        res = await c.request(method, path, headers=_headers(caller), params=SAFE_QUERY.get(route))
    got = str(res.status_code) if res.status_code in (401, 403) else "allowed"
    assert got == want, f"{method} {template} as {caller}: {res.status_code} {res.text[:200]}"


@pytest.mark.parametrize("header", ["Basic dXNlcjpwYXNz", "Bearer", "Bearer not-a-jwt", "garbage"])
async def test_malformed_auth_header_is_401_on_a_protected_route(anon_client, header):
    res = await anon_client.get("/vehicles", headers={"Authorization": header})
    assert res.status_code == 401 and res.headers.get("www-authenticate") == "Bearer"


async def test_health_is_public_even_with_a_bad_header(anon_client):
    assert (await anon_client.get("/health", headers={"Authorization": "Basic x"})).status_code == 200


def test_contract_lists_every_rule():
    text = CONTRACT.read_text()
    start = text.index("### Access")
    end = text.index("\n#", start + 1)
    section = text[start:end]
    wildcards = re.findall(r"`(?:[A-Z]+ )?(/[\w-]+)/\*`", section)
    for method, path in ACCESS:
        covered = f"`{method} {path}`" in section or any(path == w or path.startswith(w + "/") for w in wildcards)
        assert covered, f"{method} {path} is not in CONTRACT.md's Access section"


async def test_driver_cannot_touch_another_vehicle(db, anon_client):
    mine = await make_vehicle(db, ownerUserId="user_driver")
    other = await make_vehicle(db, ownerUserId="user_someone_else")
    req = await make_request(db, status="offered")
    theirs = await make_assignment(db, req["_id"], other["_id"], status="offered")
    h = {"Authorization": f"Bearer {token_for('driver', user_id='user_driver')}"}

    r = await anon_client.post(f"/vehicles/{other['_id']}/position", json={"lon": -111.76, "lat": 34.87}, headers=h)
    assert r.status_code == 403
    r = await anon_client.post(f"/assignments/{theirs['_id']}/accept", headers=h)
    assert r.status_code == 403
    assert (await db.assignments.find_one({"_id": theirs["_id"]}))["status"] == "offered"
    denied = [d async for d in db.audit.find({"kind": "denied"})]
    assert len(denied) == 2
    assert {d["userId"] for d in denied} == {"user_driver"} and {d["role"] for d in denied} == {"driver"}
    assert [d["ids"] for d in denied] == [[other["_id"]], [other["_id"]]]
    # their own vehicle is fine
    r = await anon_client.post(f"/vehicles/{mine['_id']}/position", json={"lon": -111.76, "lat": 34.87}, headers=h)
    assert r.status_code == 200


async def test_ops_drive_only_simulated_vehicles(db, client):
    sim = await make_vehicle(db, simulated=True)
    real = await make_vehicle(db, simulated=False, ownerUserId="user_driver")
    assert (await client.post(f"/vehicles/{sim['_id']}/presence")).status_code == 200
    assert (await client.post(f"/vehicles/{real['_id']}/presence")).status_code == 403
    # but ops may read any run
    assert (await client.get(f"/vehicles/{real['_id']}/run")).status_code == 200


async def test_ops_cannot_drive_simulated_vehicles_in_prod(db, client, monkeypatch):
    from api.core.config import get_settings

    sim = await make_vehicle(db, simulated=True)
    p = access.Principal(user_id="user_op", role="operator", session_id="s", expires_at=None)  # type: ignore[arg-type]
    monkeypatch.setattr(get_settings(), "env", "prod")
    with pytest.raises(HTTPException) as e:
        await access.owns_vehicle(db, p, sim["_id"], drive=True)
    assert e.value.status_code == 403


async def test_ops_view_of_households_is_audited(db, client):
    hh = await make_household(db)
    assert (await client.get("/households")).status_code == 200
    views = [d async for d in db.audit.find({"kind": "households"})]
    assert len(views) == 1
    v = views[0]
    assert v["userId"] == "user_test" and v["role"] == "operator" and v["ids"] == [hh["_id"]] and v["at"]
    assert v["count"] == 1 and "truncated" not in v


async def test_ops_view_of_a_run_is_audited_but_not_the_drivers_own(db, client, anon_client):
    v = await make_vehicle(db, ownerUserId="user_driver")
    r1 = await make_request(db, status="offered")
    r2 = await make_request(db, status="driver_accepted")
    await make_assignment(db, r1["_id"], v["_id"], status="offered")
    await make_assignment(db, r2["_id"], v["_id"], status="accepted")

    assert (await client.get(f"/vehicles/{v['_id']}/run")).status_code == 200
    runs = [d async for d in db.audit.find({"kind": "run"})]
    assert len(runs) == 1 and runs[0]["role"] == "operator"
    assert sorted(runs[0]["ids"]) == sorted([r1["householdId"], r2["householdId"]]) and runs[0]["count"] == 2

    h = {"Authorization": f"Bearer {token_for('driver', user_id='user_driver')}"}
    assert (await anon_client.get(f"/vehicles/{v['_id']}/run", headers=h)).status_code == 200
    assert await db.audit.count_documents({"kind": "run"}) == 1
    assert await db.audit.count_documents({"userId": "user_driver"}) == 0


async def test_vehicle_positions_are_not_audited(db, client):
    """GET /vehicles shows cars, not residents: Fleet polls it, so it writes no audit (code review ruling)."""
    await make_vehicle(db), await make_vehicle(db)
    for _ in range(3):
        assert (await client.get("/vehicles")).status_code == 200
    assert await db.audit.count_documents({}) == 0


async def test_run_views_are_coalesced_to_one_doc_per_vehicle_per_10_minutes(db, client, monkeypatch):
    """Fleet polls a run every few seconds: one audit doc per (operator, vehicle) per 10-minute window, holding
    every household shown in it."""
    from datetime import UTC, datetime, timedelta

    from api.core import audit as core_audit

    clock = [datetime(2026, 12, 17, 10, 0, 30, tzinfo=UTC)]
    monkeypatch.setattr(core_audit, "utcnow", lambda: clock[0])
    v, w = await make_vehicle(db), await make_vehicle(db)
    r1, r2 = await make_request(db, status="offered"), await make_request(db, status="offered")
    await make_assignment(db, r1["_id"], v["_id"], status="offered")
    await make_assignment(db, r2["_id"], w["_id"], status="offered")

    for _ in range(3):
        assert (await client.get(f"/vehicles/{v['_id']}/run")).status_code == 200
    assert await db.audit.count_documents({"kind": "run"}) == 1
    r3 = await make_request(db, status="offered")  # a new pickup shows up in the same window
    await make_assignment(db, r3["_id"], v["_id"], status="offered")
    clock[0] += timedelta(minutes=5)
    assert (await client.get(f"/vehicles/{v['_id']}/run")).status_code == 200
    docs = [d async for d in db.audit.find({"kind": "run"})]
    assert len(docs) == 1 and sorted(docs[0]["ids"]) == sorted([r1["householdId"], r3["householdId"]])
    assert docs[0]["vehicleId"] == v["_id"] and docs[0]["userId"] == "user_test" and docs[0]["count"] == 2

    assert (await client.get(f"/vehicles/{w['_id']}/run")).status_code == 200  # another car: its own doc
    assert await db.audit.count_documents({"kind": "run"}) == 2
    clock[0] += timedelta(minutes=6)  # the next window
    assert (await client.get(f"/vehicles/{v['_id']}/run")).status_code == 200
    assert await db.audit.count_documents({"kind": "run", "vehicleId": v["_id"]}) == 2


async def test_big_views_store_a_count_and_the_first_100_ids(db, client):
    homes = [await make_household(db) for _ in range(105)]
    assert len((await client.get("/households")).json()) == 105
    v = await db.audit.find_one({"kind": "households"})
    assert v["count"] == 105 and v["truncated"] is True
    assert len(v["ids"]) == 100 and set(v["ids"]) <= {h["_id"] for h in homes}


async def test_empty_views_are_not_audited(db, client):
    """The Fleet screen refreshes a run every few seconds: a view of nobody's data writes nothing."""
    v = await make_vehicle(db)
    assert (await client.get(f"/vehicles/{v['_id']}/run")).status_code == 200  # no offers, no pickups
    assert (await client.get("/households")).status_code == 200  # no homes
    assert (await client.get("/requests/open")).status_code == 200
    assert await db.audit.count_documents({}) == 0


async def test_audit_expires_after_90_days_and_is_indexed_per_user(db):
    """ensure_indexes (run by the db fixture) adds a TTL on audit.at and {userId, at} for "what did X look at".
    mongomock keeps both index specs, so this holds on the mock and on a real database (--real-db)."""
    info = (await db.audit.index_information()).values()
    ttl = [i for i in info if [tuple(k) for k in i["key"]] == [("at", 1)]]
    assert len(ttl) == 1 and ttl[0]["expireAfterSeconds"] == 90 * 24 * 3600
    assert any([tuple(k) for k in i["key"]] == [("userId", 1), ("at", -1)] for i in info)


async def test_head_is_checked_like_get(db, anon_client):
    """HEAD has no row of its own: it gets GET's rule, so it neither 403s every caller nor skips the check.
    (FastAPI routes don't answer HEAD today, 405; the rule holds if one ever does.)"""
    from types import SimpleNamespace

    from starlette.requests import Request

    def conn(path: str, role: str | None = None) -> Request:
        headers = [(b"authorization", f"Bearer {token_for(role)}".encode())] if role else []
        return Request(
            {"type": "http", "method": "HEAD", "path": path, "headers": headers, "route": SimpleNamespace(path=path)}
        )

    assert await access.enforce_access(conn("/health")) is None
    assert (await access.enforce_access(conn("/households", "operator"))).role == "operator"
    for role, code in (("resident", 403), (None, 401)):
        with pytest.raises(HTTPException) as e:
            await access.enforce_access(conn("/households", role))
        assert e.value.status_code == code
    assert (await anon_client.head("/households")).status_code in (401, 405)  # never served without a check


async def test_driver_cancels_only_their_own_pickup(db, anon_client):
    mine = await make_vehicle(db, ownerUserId="user_driver")
    other = await make_vehicle(db, ownerUserId="user_someone_else")
    req = await make_request(db, status="offered")
    theirs = await make_assignment(db, req["_id"], other["_id"], status="accepted")
    h = {"Authorization": f"Bearer {token_for('driver', user_id='user_driver')}"}
    assert (await anon_client.post(f"/assignments/{theirs['_id']}/cancel", headers=h)).status_code == 403
    assert (await db.assignments.find_one({"_id": theirs["_id"]}))["status"] == "accepted"
    own_req = await make_request(db, status="driver_accepted")
    own = await make_assignment(db, own_req["_id"], mine["_id"], status="accepted")
    r = await anon_client.post(f"/assignments/{own['_id']}/cancel", headers=h)
    assert r.status_code == 200, r.text


async def test_ops_cancel_is_recorded_as_an_operator_withdrawal(db, client, anon_client):
    vh = await make_vehicle(db, ownerUserId="user_driver")
    req = await make_request(db, status="driver_accepted")
    a = await make_assignment(db, req["_id"], vh["_id"], status="accepted")
    assert (await client.post(f"/assignments/{a['_id']}/cancel")).status_code == 200
    move = await db.auditLog.find_one({"kind": "request_transition", "refs.requestId": req["_id"]})
    assert move["refs"]["reason"] == "withdrawn by an operator" and move["refs"]["by"] == "user_test"
    assert (await db.auditLog.find_one({"kind": "assignment_revoked"}))["refs"]["by"] == "user_test"

    req2 = await make_request(db, status="driver_accepted")
    b = await make_assignment(db, req2["_id"], vh["_id"], status="accepted")
    h = {"Authorization": f"Bearer {token_for('driver', user_id='user_driver')}"}
    assert (await anon_client.post(f"/assignments/{b['_id']}/cancel", headers=h)).status_code == 200
    move = await db.auditLog.find_one({"kind": "request_transition", "refs.requestId": req2["_id"]})
    assert move["refs"]["reason"] == "driver cancelled"


async def test_vehicles_volunteer_is_gone(client, db):
    hh = await make_household(db)
    res = await client.post("/vehicles/volunteer", json={"householdId": hh["_id"], "phone": "+14805551234"})
    assert res.status_code in (404, 405)


async def test_zone_status_takes_an_operator_or_the_internal_token(client, anon_client, db):
    await db.zones.insert_one({"_id": "zone_a", "name": "A", "status": "ready"})
    body = {"status": "set"}
    assert (await anon_client.post("/zones/zone_a/status", json=body)).status_code == 401
    assert (await anon_client.post("/zones/zone_a/status", json=body, headers=AUTH)).status_code == 200
    assert (await client.post("/zones/zone_a/status", json={"status": "clear"})).status_code == 200
    driver = {"Authorization": f"Bearer {token_for('driver')}"}
    assert (await anon_client.post("/zones/zone_a/status", json=body, headers=driver)).status_code == 403


async def test_per_request_headers_override_the_client_default(client):
    """The `client` fixture sends an operator token; a test's own Authorization header wins."""
    assert (await client.get("/vehicles")).status_code == 200
    assert (await client.get("/vehicles", headers={"Authorization": "Bearer nope"})).status_code == 401
    assert (await client.get("/persona", headers=AUTH)).status_code == 200


async def test_websocket_routes_are_not_blocked_by_header_auth(db):
    """Browsers can't send headers on a WebSocket; /live authenticates in its handler (Task 6)."""
    from starlette.testclient import TestClient

    from api.main import create_app

    assert ACCESS[("WS", "/live")] == access.ANY
    with TestClient(create_app()).websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for("operator")})
        assert ws.receive_json() == {"type": "ready", "role": "operator"}
