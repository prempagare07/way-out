"""`/live` signs in with its first frame and sends each role only its own events (CONTRACT §3).

WebSocket tests use Starlette's TestClient, which runs the app on its own event loop; they sign in as
operators so the handler never touches the test database from that loop. Owned sets are tested directly.
"""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from api import live
from api.core.identity import Principal
from api.live import LiveClient, LiveHub, load_owned, visible
from api.tests.factories import make_assignment, make_household, make_request, make_vehicle, token_for


def _client() -> TestClient:
    from api.main import create_app

    return TestClient(create_app())


def _closed_with(ws) -> int:
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_json()
    return e.value.code


def _p(role: str | None, user_id: str = "user_1") -> Principal:
    return Principal(user_id=user_id, role=role, session_id="s", expires_at=datetime.now(UTC) + timedelta(hours=1))


# ── the handshake ─────────────────────────────────────────────────────────────
def test_live_closes_4401_without_auth(db, monkeypatch):
    monkeypatch.setattr(live, "AUTH_TIMEOUT_S", 0.2)
    with _client().websocket_connect("/live") as ws:  # says nothing
        assert _closed_with(ws) == 4401
    with _client().websocket_connect("/live") as ws:  # first frame isn't an auth frame
        ws.send_text("ping")
        assert _closed_with(ws) == 4401
    with _client().websocket_connect("/live") as ws:  # an auth frame with no token
        ws.send_json({"type": "auth"})
        assert _closed_with(ws) == 4401
    with _client().websocket_connect("/live") as ws:  # an oversized frame is never parsed
        ws.send_json({"type": "auth", "token": token_for("operator"), "pad": "x" * live.MAX_AUTH_FRAME})
        assert _closed_with(ws) == 4401


def test_live_closes_4401_on_bad_token(db):
    for token in ("nope", token_for("operator", exp=int(time.time()) - 60), token_for("operator", iss="https://x")):
        with _client().websocket_connect("/live") as ws:
            ws.send_json({"type": "auth", "token": token})
            assert _closed_with(ws) == 4401


def test_live_closes_4403_without_role(db):
    with _client().websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for(None)})
        assert _closed_with(ws) == 4403


def test_live_replies_ready_with_the_role(db):
    with _client().websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for("operator")})
        assert ws.receive_json() == {"type": "ready", "role": "operator"}
        ws.send_text("ping")  # later non-auth frames are ignored


def test_live_closes_when_token_expires(db):
    with _client().websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for("operator", exp=int(time.time()) + 2)})
        assert ws.receive_json()["type"] == "ready"
        started = time.monotonic()
        assert _closed_with(ws) == 4401
        assert time.monotonic() - started < 5


def test_live_auth_frame_extends_the_session(db):
    with _client().websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for("operator", exp=int(time.time()) + 2)})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "auth", "token": token_for("operator", exp=int(time.time()) + 300)})
        assert ws.receive_json() == {"type": "ready", "role": "operator"}
        time.sleep(2.5)  # past the first token's expiry: still open
        ws.send_json({"type": "auth", "token": token_for("admin", exp=int(time.time()) + 300)})
        assert ws.receive_json() == {"type": "ready", "role": "admin"}


def test_live_auth_frame_for_another_user_closes_4401(db):
    with _client().websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for("operator", user_id="user_a")})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "auth", "token": token_for("operator", user_id="user_b")})
        assert _closed_with(ws) == 4401


def test_live_bad_refresh_closes_4401_and_roleless_refresh_4403(db):
    with _client().websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for("operator")})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "auth", "token": "nope"})
        assert _closed_with(ws) == 4401
    with _client().websocket_connect("/live") as ws:
        ws.send_json({"type": "auth", "token": token_for("operator")})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "auth", "token": token_for(None)})
        assert _closed_with(ws) == 4403


# ── who sees what ─────────────────────────────────────────────────────────────
EVENTS: dict[str, dict[str, Any]] = {
    "household.updated": {"id": "hh_1", "ownerUserId": "user_1"},
    "request.updated": {"id": "rq_1", "householdId": "hh_1"},
    "assignment.updated": {"id": "as_1", "vehicleId": "vh_1", "requestId": "rq_1", "status": "accepted"},
    "vehicle.moved": {"id": "vh_1", "lon": 1.0, "lat": 2.0, "heading": None},
    "vehicle.updated": {"id": "vh_1", "ownerUserId": "user_1"},
    "vehicle.safety": {"id": "vh_1", "state": "sos", "lon": 1.0, "lat": 2.0},
    "call.turn": {"callId": "ca_1", "householdId": "hh_1", "speaker": "resident", "text": "hi"},
    "plan.updated": {"id": "pl_1"},
    "zone.updated": {"id": "zone_1"},
    "hazard.updated": {"id": "hz_1"},
    "something.new": {"id": "hh_1", "vehicleId": "vh_1", "householdId": "hh_1"},  # unknown: default deny
}
OWNS = {"driver": {"vh_1", "rq_1", "hh_1"}, "resident": {"hh_1"}}
EVERYONE = {"zone.updated", "hazard.updated"}
OWN_ONLY = {
    # a driver also lives somewhere: their own household and its requests (/me)
    "driver": {
        "vehicle.moved",
        "vehicle.updated",
        "vehicle.safety",
        "assignment.updated",
        "request.updated",
        "household.updated",
    },
    "resident": {"household.updated", "request.updated"},
}


def _expected(role: str | None, type_: str, owns: bool) -> bool:
    if role in ("admin", "operator"):
        return True
    if role is None:
        return False
    return type_ in EVERYONE or (owns and type_ in OWN_ONLY[role])


@pytest.mark.parametrize("role", ["admin", "operator", "driver", "resident", None])
@pytest.mark.parametrize("type_", list(EVENTS))
@pytest.mark.parametrize("owns", [True, False])
def test_visible_matrix(role, type_, owns):
    owned = OWNS.get(role, {"vh_1", "rq_1", "hh_1"}) if owns else set()
    assert visible(_p(role), owned, type_, EVENTS[type_]) is _expected(role, type_, owns)


def test_visible_does_not_cross_roles():
    """A resident's owned IDs never unlock driver events, and a driver sees a household only when they own it."""
    assert not visible(_p("driver"), {"vh_1", "rq_1"}, "household.updated", EVENTS["household.updated"])
    assert not visible(_p("resident"), {"hh_1", "vh_1"}, "vehicle.moved", EVENTS["vehicle.moved"])
    assert not visible(_p("resident"), {"hh_1", "vh_1"}, "assignment.updated", EVENTS["assignment.updated"])
    # a resident sees a request by its household, not by the request ID
    assert not visible(_p("resident"), {"rq_1"}, "request.updated", EVENTS["request.updated"])


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, msg: dict) -> None:
        self.sent.append(msg)

    def types(self) -> list[tuple[str, str]]:
        return [(m["type"], m["data"].get("id")) for m in self.sent]


async def test_resident_never_receives_other_household(db):
    mine = await make_household(db, ownerUserId="user_res", simulated=False)
    theirs = await make_household(db, ownerUserId="user_other", simulated=False)
    my_rq = await make_request(db, householdId=mine["_id"])
    their_rq = await make_request(db, householdId=theirs["_id"])
    p = _p("resident", "user_res")
    owned = await load_owned(db, p)
    assert owned == {mine["_id"]}

    hub, ws = LiveHub(), FakeWS()
    hub.add(ws, p, owned)
    for hh in (mine, theirs):
        await hub.broadcast("household.updated", {"id": hh["_id"], "ownerUserId": hh["ownerUserId"]})
    for rq in (my_rq, their_rq):
        await hub.broadcast("request.updated", {"id": rq["_id"], "householdId": rq["householdId"]})
    await hub.broadcast("call.turn", {"callId": "ca_1", "householdId": mine["_id"]})
    await hub.broadcast("zone.updated", {"id": "zone_1"})

    assert ws.types() == [
        ("household.updated", mine["_id"]),
        ("request.updated", my_rq["_id"]),
        ("zone.updated", "zone_1"),
    ]


async def test_driver_sees_their_own_household_and_its_requests(db):
    """/me is live for drivers too: their own household (ownerUserId) and its requests, nobody else's."""
    vh = await make_vehicle(db, ownerUserId="user_drv", simulated=False)
    home = await make_household(db, ownerUserId="user_drv", simulated=False)
    other = await make_household(db, ownerUserId="user_other", simulated=False)
    my_rq = await make_request(db, householdId=home["_id"])
    their_rq = await make_request(db, householdId=other["_id"])
    p = _p("driver", "user_drv")
    owned = await load_owned(db, p)
    assert owned == {vh["_id"], home["_id"]}

    hub, ws = LiveHub(), FakeWS()
    hub.add(ws, p, owned)
    for hh in (home, other):
        await hub.broadcast("household.updated", {"id": hh["_id"], "ownerUserId": hh["ownerUserId"]})
    for rq in (my_rq, their_rq):
        await hub.broadcast("request.updated", {"id": rq["_id"], "householdId": rq["householdId"]})
    await hub.broadcast("household.updated", {"id": "hh_new", "ownerUserId": "user_drv"})  # saved mid-session
    await hub.broadcast("request.updated", {"id": "rq_new", "householdId": "hh_new"})
    assert ws.types() == [
        ("household.updated", home["_id"]),
        ("request.updated", my_rq["_id"]),
        ("household.updated", "hh_new"),
        ("request.updated", "rq_new"),
    ]


async def test_driver_owned_set_loads_live_assignments(db):
    vh = await make_vehicle(db, ownerUserId="user_drv", simulated=False)
    await make_vehicle(db, ownerUserId="user_other")
    live_rq, done_rq, declined_rq = [await make_request(db) for _ in range(3)]
    await make_assignment(db, live_rq["_id"], vh["_id"], status="accepted")
    await make_assignment(db, done_rq["_id"], vh["_id"], status="completed")
    await make_assignment(db, declined_rq["_id"], vh["_id"], status="declined")
    assert await load_owned(db, _p("driver", "user_drv")) == {vh["_id"], live_rq["_id"], done_rq["_id"]}
    assert await load_owned(db, _p("operator", "user_drv")) == set()


async def test_driver_owned_set_follows_assignments_and_vehicles():
    hub, ws = LiveHub(), FakeWS()
    hub.add(ws, _p("driver", "user_drv"), {"vh_1"})

    await hub.broadcast("request.updated", {"id": "rq_9", "householdId": "hh_9"})  # not theirs yet
    await hub.broadcast(
        "assignment.updated", {"id": "as_9", "vehicleId": "vh_1", "requestId": "rq_9", "status": "offered"}
    )
    await hub.broadcast("request.updated", {"id": "rq_9", "householdId": "hh_9"})  # now on their run
    await hub.broadcast(
        "assignment.updated", {"id": "as_9", "vehicleId": "vh_1", "requestId": "rq_9", "status": "declined"}
    )
    await hub.broadcast("request.updated", {"id": "rq_9", "householdId": "hh_9"})  # declined: gone again
    await hub.broadcast(
        "assignment.updated", {"id": "as_8", "vehicleId": "vh_2", "requestId": "rq_8", "status": "offered"}
    )
    await hub.broadcast("request.updated", {"id": "rq_8", "householdId": "hh_8"})  # someone else's car

    await hub.broadcast("vehicle.moved", {"id": "vh_new", "lon": 0, "lat": 0})  # not theirs yet
    await hub.broadcast("vehicle.updated", {"id": "vh_new", "ownerUserId": "user_drv"})  # approved mid-session
    await hub.broadcast("vehicle.moved", {"id": "vh_new", "lon": 0, "lat": 0})
    await hub.broadcast("vehicle.updated", {"id": "vh_1", "ownerUserId": "user_someone_else"})  # handed over
    await hub.broadcast("vehicle.moved", {"id": "vh_1", "lon": 0, "lat": 0})

    assert ws.types() == [
        ("assignment.updated", "as_9"),
        ("request.updated", "rq_9"),
        ("assignment.updated", "as_9"),
        ("vehicle.updated", "vh_new"),
        ("vehicle.moved", "vh_new"),
    ]


async def test_resident_owned_set_follows_their_household():
    hub, ws = LiveHub(), FakeWS()
    hub.add(ws, _p("resident", "user_res"), set())
    await hub.broadcast("household.updated", {"id": "hh_new", "ownerUserId": "user_res"})  # signed up mid-session
    await hub.broadcast("request.updated", {"id": "rq_1", "householdId": "hh_new"})
    await hub.broadcast("household.updated", {"id": "hh_x", "ownerUserId": "user_other"})
    assert ws.types() == [("household.updated", "hh_new"), ("request.updated", "rq_1")]


async def test_broadcast_still_drops_dead_sockets():
    class DeadWS(FakeWS):
        async def send_json(self, msg: dict) -> None:
            raise RuntimeError("gone")

    hub, ok, dead = LiveHub(), FakeWS(), DeadWS()
    hub.add(ok, _p("operator"), set())
    hub.add(dead, _p("operator"), set())
    await hub.broadcast("zone.updated", {"id": "zone_1"})
    assert ok.types() == [("zone.updated", "zone_1")]
    assert dead not in hub.clients and ok in hub.clients


# ── fix round 1 ───────────────────────────────────────────────────────────────
def _suspended_load(monkeypatch, snapshot: tuple[set[str], dict[str, str]]):
    """Replace the DB read with one that waits until the test releases it, then returns `snapshot`."""
    entered, release = asyncio.Event(), asyncio.Event()

    async def fake_load(db, p):
        entered.set()
        await release.wait()
        return set(snapshot[0]), dict(snapshot[1])

    monkeypatch.setattr(live, "_load", fake_load)
    return entered, release


OFFER = {"id": "as_9", "vehicleId": "vh_1", "requestId": "rq_9", "status": "offered"}


async def test_offer_during_sign_in_load_is_not_missed(monkeypatch):
    entered, release = _suspended_load(monkeypatch, ({"vh_1"}, {}))  # the snapshot predates the offer
    hub, ws = LiveHub(), FakeWS()
    p = _p("driver", "user_drv")
    client = hub.add(ws, p, set(), ready=False)
    task = asyncio.create_task(client.reload(None, p))
    await entered.wait()
    await hub.broadcast("zone.updated", {"id": "zone_1"})
    await hub.broadcast("assignment.updated", OFFER)
    release.set()
    await task
    assert ws.sent == []  # nothing before `ready`
    client.ready = True
    await hub.broadcast("request.updated", {"id": "rq_9", "householdId": "hh_9"})
    assert ws.types() == [("request.updated", "rq_9")]
    assert client.rides == {"rq_9": "vh_1"}


async def test_offer_during_refresh_load_is_not_missed(monkeypatch):
    hub, ws = LiveHub(), FakeWS()
    old = _p("driver", "user_drv")
    client = hub.add(ws, old, {"vh_1"})
    entered, release = _suspended_load(monkeypatch, ({"vh_1"}, {}))
    fresh = _p("driver", "user_drv")
    task = asyncio.create_task(client.reload(None, fresh))
    await entered.wait()
    await hub.broadcast("assignment.updated", OFFER)  # still delivered on the old session meanwhile
    release.set()
    await task
    assert client.principal is fresh
    await hub.broadcast("request.updated", {"id": "rq_9", "householdId": "hh_9"})
    assert ws.types() == [("assignment.updated", "as_9"), ("request.updated", "rq_9")]


async def test_reload_failure_clears_the_log(monkeypatch):
    async def broken(db, p):
        raise RuntimeError("db down")

    monkeypatch.setattr(live, "_load", broken)
    client = LiveClient(_p("driver"), {"vh_1"})
    with pytest.raises(RuntimeError):
        await client.reload(None, _p("driver"))
    client.follow("zone.updated", {"id": "zone_1"})
    assert client._since_load is None


async def test_handed_over_vehicle_takes_its_rides_with_it(db):
    vh = await make_vehicle(db, ownerUserId="user_drv", simulated=False)
    rq = await make_request(db)
    await make_assignment(db, rq["_id"], vh["_id"], status="accepted")
    p = _p("driver", "user_drv")
    hub, ws = LiveHub(), FakeWS()
    client = hub.add(ws, p, set(), ready=False)
    await client.reload(db, p)
    client.ready = True
    assert client.owned == {vh["_id"], rq["_id"]}

    await hub.broadcast("vehicle.updated", {"id": vh["_id"], "ownerUserId": "user_new"})
    await hub.broadcast("request.updated", {"id": rq["_id"], "householdId": rq["householdId"]})
    await hub.broadcast("assignment.updated", {"id": "as_x", "vehicleId": vh["_id"], "requestId": rq["_id"]})
    assert ws.types() == []
    assert client.owned == set() and client.rides == {}


async def test_decline_on_another_vehicle_keeps_the_ride():
    hub, ws = LiveHub(), FakeWS()
    hub.add(ws, _p("driver", "user_drv"), {"vh_1", "vh_2", "rq_1"}, rides={"rq_1": "vh_1"})
    await hub.broadcast(
        "assignment.updated", {"id": "as_2", "vehicleId": "vh_2", "requestId": "rq_1", "status": "declined"}
    )
    await hub.broadcast("request.updated", {"id": "rq_1", "householdId": "hh_1"})
    assert ws.types()[-1] == ("request.updated", "rq_1")


async def test_one_failing_filter_does_not_stop_the_others():
    class Broken(LiveClient):
        def follow(self, type_: str, data: dict) -> None:
            raise RuntimeError("bug")

    hub, ok, bad = LiveHub(), FakeWS(), FakeWS()
    hub.clients[bad] = Broken(_p("operator"))
    hub.add(ok, _p("operator"), set())
    await hub.broadcast("zone.updated", {"id": "zone_1"})
    assert ok.types() == [("zone.updated", "zone_1")]
    assert bad.sent == []  # denied on error


async def test_vehicles_have_an_owner_index(db):
    keys = [[k for k, _ in ix["key"]] for ix in (await db.vehicles.index_information()).values()]
    assert ["ownerUserId"] in keys
