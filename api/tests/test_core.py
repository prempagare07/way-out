from datetime import timedelta

import pytest

from api import callbacks
from api.core.config import get_settings
from api.core.util import utcnow
from api.live import LiveHub, events_for_change
from api.tests.factories import AUTH, make_household, make_request, token_for


def _operator() -> dict[str, str]:
    return {"Authorization": f"Bearer {token_for('operator')}"}


async def test_health(client):
    body = (await client.get("/health")).json()
    assert body["ok"] is True and body["env"] == "test" and "gitSha" in body and "version" in body


async def test_duplicate_callback_ignored(db):
    first = await callbacks.enqueue(db, "rq_1", "as_1", "driver_accepted")
    second = await callbacks.enqueue(db, "rq_1", "as_1", "driver_accepted")
    assert first is not None and second is None
    assert await db.callbacks.count_documents({}) == 1
    assert await db.auditLog.count_documents({"kind": "duplicate_callback_ignored"}) == 1


@pytest.mark.parametrize("status", ["received", "approved", "closed"])
async def test_silent_statuses_never_queue_callbacks(db, status):
    with pytest.raises(ValueError):
        await callbacks.enqueue(db, "rq_1", "as_1", status)


async def test_open_requests_sorted(client, db):
    late = await make_request(db, deadlineAt=utcnow() + timedelta(minutes=50))
    soon = await make_request(db, deadlineAt=utcnow() + timedelta(minutes=5))
    re = await make_request(db, status="reassigning", deadlineAt=utcnow() + timedelta(minutes=40))
    await make_request(db, status="closed")
    rows = (await client.get("/requests/open")).json()
    assert [r["id"] for r in rows] == [re["_id"], soon["_id"], late["_id"]]
    assert rows[0]["household"]["id"] == re["householdId"]


async def test_households_by_zone(client, db):
    await make_household(db, zoneId="z1")
    await make_household(db, zoneId="z2")
    rows = (await client.get("/households", params={"zoneId": "z1"})).json()
    assert len(rows) == 1 and rows[0]["zoneId"] == "z1"


async def test_patch_record_needs_token_and_logs_corrections(client, db):
    hh = await make_household(db)
    url = f"/households/{hh['_id']}/record"
    assert (await client.patch(url, json={"peopleCount": 1})).status_code == 401
    await client.patch(url, json={"peopleCount": 1}, headers=AUTH)
    res = await client.patch(url, json={"peopleCount": 2, "mobility": "power_wheelchair"}, headers=AUTH)
    body = res.json()
    assert body["record"] == {"peopleCount": 2, "mobility": "power_wheelchair"}
    assert [(c["field"], c["from"], c["to"]) for c in body["corrections"]] == [("peopleCount", 1, 2)]
    assert (await client.patch(url, json={"mobility": "flying"}, headers=AUTH)).status_code == 422


async def test_zone_status_webhook(client, anon_client, db):
    url = "/zones/zone_oak_creek_14/status"
    assert (await anon_client.post(url, json={"status": "set"})).status_code == 401
    body = (await client.post(url, json={"status": "set", "sourceUrl": "https://x"}, headers=AUTH)).json()
    assert body["status"] == "set"
    assert await db.auditLog.count_documents({"kind": "zone_status"}) == 1


async def test_zone_status_names_the_operator_and_the_webhook(client, db):
    url = "/zones/zone_oak_creek_14/status"
    assert (await client.post(url, json={"status": "set"})).status_code == 200  # signed-in operator
    zone = await db.zones.find_one({"_id": "zone_oak_creek_14"})
    assert zone["source"] == "operator" and zone["updatedBy"] == "user_test"
    assert (await db.auditLog.find_one({"kind": "zone_status"}))["refs"]["by"] == "user_test"
    assert (await client.post(url, json={"status": "go"}, headers=AUTH)).status_code == 200  # internal token
    zone = await db.zones.find_one({"_id": "zone_oak_creek_14"})
    assert zone["source"] == "webhook" and zone.get("updatedBy") is None


async def test_stubs_say_who_owns_them(client):
    # Every endpoint is built except photo reports, which are still a stub.
    res = await client.post("/hazards/photo")
    assert res.status_code in (422, 501)


def test_live_event_mapping():
    hub = LiveHub()
    doc = {"_id": "rq_1", "status": "approved"}
    assert events_for_change("requests", {"operationType": "update", "fullDocument": doc}, hub) == [
        ("request.updated", {"id": "rq_1", "status": "approved"})
    ]

    veh = {"_id": "vh_1", "location": {"coordinates": [1.0, 2.0]}, "heading": 90, "safety": {"state": "ok"}}
    moved = {
        "operationType": "update",
        "fullDocument": veh,
        "updateDescription": {"updatedFields": {"location": {}, "heading": 90}},
    }
    assert [t for t, _ in events_for_change("vehicles", moved, hub)] == ["vehicle.moved"]
    assert events_for_change("vehicles", moved, hub) == []  # throttled (≤ 2/s)

    sos = {
        "operationType": "update",
        "fullDocument": {**veh, "safety": {"state": "sos"}},
        "updateDescription": {"updatedFields": {"safety": {}}},
    }
    assert events_for_change("vehicles", sos, hub)[0] == (
        "vehicle.safety",
        {"id": "vh_1", "state": "sos", "lon": 1.0, "lat": 2.0},
    )

    call = {
        "_id": "ca_1",
        "householdId": "hh_1",
        "turns": [{"speaker": "resident", "text": "hello", "latencyMs": None}],
    }
    turn = {"operationType": "update", "fullDocument": call, "updateDescription": {"updatedFields": {"turns.0": {}}}}
    assert events_for_change("calls", turn, hub)[0][0] == "call.turn"


async def test_unexpected_errors_are_readable_and_keep_cors(db, monkeypatch):
    """A crash must reach the console as a message, not as the browser's opaque "Failed to fetch"."""
    from httpx import ASGITransport, AsyncClient

    from api.main import create_app
    from api.sim import seed as sim_seed

    async def boom(*a, **k):
        raise RuntimeError("database said no")

    monkeypatch.setattr(sim_seed, "seed", boom)
    transport = ASGITransport(app=create_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=_operator()) as c:
        res = await c.post("/sim/seed", headers={"Origin": "https://console.example.test"})
    assert res.status_code == 500
    assert res.json() == {"detail": "RuntimeError: database said no"}
    assert res.headers.get("access-control-allow-origin") in ("*", "https://console.example.test")


def test_tests_never_read_a_developers_env_file(tmp_path, monkeypatch):
    """A local .env (real CORS origins, VOICE_MOUNT, WorkOS keys...) must not change how the suite behaves."""
    from api.core.config import Settings

    (tmp_path / ".env").write_text("CORS_ORIGINS=https://only.example.test\nVOICE_MOUNT=true\n")
    monkeypatch.chdir(tmp_path)
    s = Settings()
    assert s.cors_origins == "*"
    assert s.voice_mount is False


async def test_pitch_endpoints_are_gone(client):
    assert (await client.get("/system/metrics")).status_code == 404


async def test_drill_and_county_check_are_gone(client, db):
    zone = "/zones/zone_oak_creek_14"
    assert (await client.get(f"{zone}/drill")).status_code == 404
    assert (await client.post(f"{zone}/drill", json={"status": "set"}, headers=AUTH)).status_code == 404
    assert (await client.post(f"{zone}/drill/watch", json={}, headers=AUTH)).status_code == 404
    assert (await client.post("/zones/county-check", headers=AUTH)).status_code == 404


async def test_the_kiosk_is_gone(client, db):
    """AUDIT S3: anyone could hand a real household's calls to their own phone."""
    hh = await make_household(db, simulated=False, phone="+14805551234")
    r = await client.post("/calls/kiosk", json={"householdId": hh["_id"], "phone": "+14805550000"})
    assert r.status_code in (404, 405)
    assert (await db.households.find_one({"_id": hh["_id"]}))["phone"] == "+14805551234"


async def test_prod_has_no_sim_routes(db, monkeypatch):
    """The simulator can replace the world; prod never serves it."""
    from httpx import ASGITransport, AsyncClient

    from api.main import create_app

    s = get_settings()
    monkeypatch.setattr(s, "env", "prod")
    monkeypatch.setattr(s, "cors_origins", "https://a.example.test")
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test", headers=_operator()) as c:
        assert (await c.post("/sim/seed")).status_code == 404
        assert (await c.get("/sim/evacuation")).status_code == 404
        assert (await c.post("/sim/drive-test")).status_code == 404
        assert (await c.get("/sim/control")).status_code == 404
        health = await c.get("/health")
        assert health.status_code == 200 and health.json()["env"] == "prod"
        assert (await c.get("/households")).status_code == 200


async def test_prod_serves_no_api_docs(db, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from api.main import create_app

    s = get_settings()
    monkeypatch.setattr(s, "env", "prod")
    monkeypatch.setattr(s, "cors_origins", "https://a.example.test")
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert (await c.get(path)).status_code == 404, path


async def test_dev_serves_api_docs(client):
    assert (await client.get("/openapi.json")).status_code == 200


async def test_dev_keeps_sim_routes(client):
    assert (await client.get("/sim/control")).status_code != 404


@pytest.mark.parametrize("env,on", [("prod", False), ("dev", True)])
async def test_prod_ignores_stored_stand_ins(db, monkeypatch, env, on):
    """A drive test leaves flags in the database. Prod has no route to reset them, so it must not act on them."""
    from api.agent import dialer
    from api.dispatch.loop import sim_control
    from api.sim import drivers

    monkeypatch.setattr(get_settings(), "env", env)
    await db.simControl.insert_one(
        {"_id": "sim", "standIns": {"drivers": True, "approval": True, "voice": True, "realCalls": False}}
    )
    flags = await sim_control(db)
    assert (flags["drivers"], flags["approval"], flags["voice"]) == (on, on, on)
    assert (await drivers.control(db))[0] is on
    assert await dialer._voice_standins_on(db) is on
    # Real calls stay off in every env: ignoring a stored "off" could ring real phones.
    assert flags["realCalls"] is False
    assert await dialer.real_calls_on(db) is False
