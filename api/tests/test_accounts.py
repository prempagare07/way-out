"""Accounts: joining the organization, admins, residents' households, driver applications, invites, the
ops switch, and consent-gated calls. WorkOS is replaced by FakeWorkOS (in-memory users, memberships and
invitations); the real client never runs in tests."""

import asyncio
from datetime import timedelta

import pytest
from pymongo.errors import DuplicateKeyError

from api.agent import dialer
from api.core import ratelimit, workos
from api.core.config import get_settings
from api.core.util import utcnow
from api.tests.factories import make_household, make_request, token_for

ZONE = "zone_oak_creek_14"
LON, LAT = -111.73, 34.93


class FakeWorkOS:
    """Same methods as api.core.workos.WorkOS, in memory. `calls` records every write."""

    organization_id = "org_test"

    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.memberships: dict[str, dict] = {}
        self.invitations: list[dict] = []
        self.calls: list[tuple] = []

    def add_user(self, user_id: str, email: str, verified: bool = True) -> None:
        self.users[user_id] = {
            "id": user_id,
            "email": email,
            "email_verified": verified,
            "first_name": "Ana",
            "last_name": "Lopez",
        }

    def role_of(self, user_id: str) -> str | None:
        m = next((m for m in self.memberships.values() if m["user_id"] == user_id), None)
        return m["role"]["slug"] if m else None

    async def get_user(self, user_id: str) -> dict:
        return dict(self.users[user_id])

    async def find_membership(self, user_id: str) -> dict | None:
        return next((dict(m) for m in self.memberships.values() if m["user_id"] == user_id), None)

    async def create_membership(self, user_id: str, role: str) -> dict:
        self.calls.append(("create_membership", user_id, role))
        mid = f"om_{len(self.memberships) + 1}"
        self.memberships[mid] = {
            "id": mid,
            "user_id": user_id,
            "organization_id": self.organization_id,
            "role": {"slug": role},
            "status": "active",
        }
        return dict(self.memberships[mid])

    async def set_role(self, membership_id: str, role: str) -> dict:
        self.calls.append(("set_role", membership_id, role))
        self.memberships[membership_id]["role"] = {"slug": role}
        return dict(self.memberships[membership_id])

    async def invite(self, email: str, role: str) -> dict:
        self.calls.append(("invite", email, role))
        inv = {"id": f"inv_{len(self.invitations) + 1}", "email": email, "state": "pending", "role_slug": role}
        self.invitations.append(inv)
        return {**inv, "expires_at": "2026-12-21T00:00:00Z"}

    async def list_members(self) -> list[dict]:
        return [
            {"userId": m["user_id"], "email": self.users.get(m["user_id"], {}).get("email"), "role": m["role"]["slug"]}
            for m in self.memberships.values()
        ]


@pytest.fixture
def fake(monkeypatch):
    f = FakeWorkOS()
    monkeypatch.setattr(workos, "_factory", lambda: f)
    return f


def h(role: str | None, user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_for(role, user_id=user_id)}"}


def household_body(**kw) -> dict:
    return {
        "address": "1225 N SR 89A, Sedona, AZ",
        "lon": LON,
        "lat": LAT,
        "people": 2,
        "mobility": ["walks", "manual_wheelchair"],
        "phone": "+14805551234",
        "consent": {"calls": True, "texts": False},
        **kw,
    }


def application_body(**kw) -> dict:
    return {
        "name": "Ana Lopez",
        "phone": "+14805550111",
        "seats": 5,
        "wheelchair": True,
        "address": "40 Oak Creek Blvd, Sedona, AZ",
        "lon": -111.76,
        "lat": 34.87,
        "consent": {"calls": True, "texts": True},
        **kw,
    }


# ── joining ──────────────────────────────────────────────────────────────────
async def test_join_creates_resident_membership(anon_client, fake):
    fake.add_user("user_a", "ana@example.com")
    res = await anon_client.post("/me/join", headers=h(None, "user_a"))
    assert res.status_code == 200, res.text
    assert res.json() == {"role": "resident", "organizationId": "org_test"}
    assert fake.calls == [("create_membership", "user_a", "resident")]  # role passed explicitly


async def test_join_is_idempotent(anon_client, fake):
    fake.add_user("user_a", "ana@example.com")
    first = await anon_client.post("/me/join", headers=h(None, "user_a"))
    second = await anon_client.post("/me/join", headers=h("resident", "user_a"))
    assert first.json() == second.json() == {"role": "resident", "organizationId": "org_test"}
    assert len(fake.memberships) == 1 and len(fake.calls) == 1


async def test_join_never_demotes(anon_client, fake):
    fake.add_user("user_op", "op@example.com")
    await fake.create_membership("user_op", "operator")
    fake.calls.clear()
    res = await anon_client.post("/me/join", headers=h("operator", "user_op"))
    assert res.json()["role"] == "operator" and fake.calls == []


async def test_admin_email_verified_becomes_admin(anon_client, fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_emails", "boss@example.com, other@example.com")
    fake.add_user("user_b", "boss@example.com", verified=True)
    res = await anon_client.post("/me/join", headers=h(None, "user_b"))
    assert res.json()["role"] == "admin"
    assert fake.role_of("user_b") == "admin"


async def test_admin_email_unverified_stays_resident(anon_client, fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_emails", "boss@example.com")
    fake.add_user("user_b", "boss@example.com", verified=False)
    res = await anon_client.post("/me/join", headers=h(None, "user_b"))
    assert res.json()["role"] == "resident"
    assert fake.role_of("user_b") == "resident"
    assert not any(c[0] == "set_role" for c in fake.calls)


async def test_admin_email_match_is_case_insensitive(anon_client, fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_emails", "Boss@Example.com")
    fake.add_user("user_b", "BOSS@example.COM", verified=True)
    res = await anon_client.post("/me/join", headers=h(None, "user_b"))
    assert res.json()["role"] == "admin"


async def test_join_rate_limited(anon_client, fake):
    fake.add_user("user_a", "ana@example.com")
    for _ in range(10):
        assert (await anon_client.post("/me/join", headers=h(None, "user_a"))).status_code == 200
    res = await anon_client.post("/me/join", headers=h(None, "user_a"))
    assert res.status_code == 429 and int(res.headers["retry-after"]) >= 1
    # another user is not limited
    fake.add_user("user_c", "c@example.com")
    assert (await anon_client.post("/me/join", headers=h(None, "user_c"))).status_code == 200


def test_ratelimit_check_raises_429_with_retry_after():
    from fastapi import HTTPException

    ratelimit.check("k", 2, 60)
    ratelimit.check("k", 2, 60)
    with pytest.raises(HTTPException) as e:
        ratelimit.check("k", 2, 60)
    assert e.value.status_code == 429 and 1 <= int(e.value.headers["Retry-After"]) <= 60


def test_ratelimit_forgets_keys_whose_window_has_passed(monkeypatch):
    """Keys of people who stopped writing don't pile up: an emptied window is deleted."""
    clock = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    ratelimit.check("join:user_a", 10, 60)
    clock[0] += 61
    ratelimit.check("join:user_b", 10, 60)
    assert "join:user_a" not in ratelimit._hits and "join:user_b" in ratelimit._hits


def test_ratelimit_after_a_window_expires_the_key_is_limited_afresh(monkeypatch):
    """A key whose hits all expired (between sweeps) is recreated with its window, so it stays limited and the
    next sweep can prune it."""
    from fastapi import HTTPException

    clock = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    ratelimit.check("k", 2, 10)
    clock[0] += 11  # expired; no sweep yet (they run once a minute): pruned, deleted, made again for this hit
    ratelimit.check("k", 2, 10)
    assert ratelimit._window["k"] == 10 and len(ratelimit._hits["k"]) == 1
    ratelimit.check("k", 2, 10)
    with pytest.raises(HTTPException) as e:
        ratelimit.check("k", 2, 10)
    assert e.value.status_code == 429
    clock[0] += 61  # the sweep prunes it without error
    ratelimit.check("other", 2, 10)
    assert "k" not in ratelimit._hits and "k" not in ratelimit._window


def test_ratelimit_sweep_survives_orphan_keys(monkeypatch):
    """One inconsistent key (a deque with no window, or a window with no deque) can't abort the sweep."""
    from collections import deque

    clock = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    ratelimit._hits["orphan_hits"] = deque([10.0])
    ratelimit._window["orphan_window"] = 60
    ratelimit._hits["old"], ratelimit._window["old"] = deque([10.0]), 60
    ratelimit.check("k", 2, 60)  # sweeps
    for k in ("orphan_hits", "orphan_window", "old"):
        assert k not in ratelimit._hits and k not in ratelimit._window
    assert "k" in ratelimit._hits and ratelimit._window["k"] == 60


async def test_me_reports_role_household_and_application(anon_client, fake):
    fake.add_user("user_a", "ana@example.com")
    res = await anon_client.get("/me", headers=h(None, "user_a"))
    assert res.status_code == 200
    assert res.json() == {
        "userId": "user_a",
        "email": "ana@example.com",
        "role": None,
        "household": False,
        "driverApplication": None,
        "vehicleIds": [],
    }
    assert (await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_a"))).is_success
    me = (await anon_client.get("/me", headers=h("resident", "user_a"))).json()
    assert me["role"] == "resident" and me["household"] is True


async def test_me_lists_a_drivers_own_real_vehicles_only(anon_client, fake, db):
    fake.add_user("user_v", "val@example.com")
    await db.vehicles.insert_many(
        [
            {"_id": "veh_a", "ownerUserId": "user_v", "simulated": False, "driverName": "Val"},
            {"_id": "veh_sim", "ownerUserId": "user_v", "simulated": True, "driverName": "Val"},
            {"_id": "veh_other", "ownerUserId": "user_w", "simulated": False, "driverName": "Wes"},
        ]
    )
    me = (await anon_client.get("/me", headers=h("driver", "user_v"))).json()
    assert me["vehicleIds"] == ["veh_a"]  # one real car per driver (unique index); not the stand-in, not Wes's
    # Only drivers drive: the same user with another role (before the token refreshes) gets none
    assert (await anon_client.get("/me", headers=h("resident", "user_v"))).json()["vehicleIds"] == []
    assert (await anon_client.get("/me", headers=h("operator", "user_v"))).json()["vehicleIds"] == []


# ── households ───────────────────────────────────────────────────────────────
async def test_household_put_stamps_consent_and_owner(anon_client, db):
    await db.zones.insert_one(
        {
            "_id": ZONE,
            "status": "ready",
            "polygon": {
                "type": "Polygon",
                "coordinates": [[[-111.8, 34.9], [-111.7, 34.9], [-111.7, 35.0], [-111.8, 35.0], [-111.8, 34.9]]],
            },
        }
    )
    res = await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_r"))
    assert res.status_code == 200, res.text
    body = res.json()
    assert "phone" not in body and body["ownerUserId"] == "user_r"
    stored = await db.households.find_one({"ownerUserId": "user_r"})
    assert stored["simulated"] is False and stored["phone"] == "+14805551234"
    assert stored["zoneId"] == ZONE and stored["location"]["coordinates"] == [LON, LAT]
    assert stored["people"] == 2 and stored["mobility"] == ["walks", "manual_wheelchair"]
    c = stored["consent"]
    assert c["calls"] is True and c["texts"] is False
    assert c["source"] == "self" and c["textVersion"] == "2026-12-v1" and c["at"]
    assert stored["reach"] == "not_called"
    # a second save updates the same household (one per user)
    res = await anon_client.put(
        "/me/household",
        json=household_body(people=3, consent={"calls": False, "texts": False}),
        headers=h("resident", "user_r"),
    )
    assert res.status_code == 200
    assert await db.households.count_documents({"ownerUserId": "user_r"}) == 1
    again = await db.households.find_one({"ownerUserId": "user_r"})
    assert again["_id"] == stored["_id"] and again["people"] == 3 and again["consent"]["calls"] is False


async def test_resident_sees_only_own_household(anon_client, db):
    await anon_client.put("/me/household", json=household_body(address="1 A St"), headers=h("resident", "user_1"))
    await anon_client.put("/me/household", json=household_body(address="2 B St"), headers=h("resident", "user_2"))
    one = (await anon_client.get("/me/household", headers=h("resident", "user_1"))).json()
    two = (await anon_client.get("/me/household", headers=h("resident", "user_2"))).json()
    assert one["address"] == "1 A St" and two["address"] == "2 B St"
    none = await anon_client.get("/me/household", headers=h("resident", "user_3"))
    assert none.status_code == 200 and none.json() is None
    assert (await anon_client.get("/households", headers=h("resident", "user_1"))).status_code == 403


async def test_my_household_carries_its_open_request_so_a_reload_shows_the_ride(anon_client, db):
    """/me reads the ride's status from here after a reload: the household's latest open request, or null."""
    first = (await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_r"))).json()
    assert first["request"] is None
    got = (await anon_client.get("/me/household", headers=h("resident", "user_r"))).json()
    assert got["request"] is None
    hid, now = got["id"], utcnow()
    await make_request(db, status="closed", householdId=hid, updatedAt=now)  # newer, but over
    await make_request(db, status="received", householdId=hid, updatedAt=now, dupOf="rq_other")  # a duplicate
    ride = await make_request(db, status="en_route", householdId=hid, updatedAt=now - timedelta(minutes=5))
    await make_request(db, status="driver_accepted")  # someone else's
    got = (await anon_client.get("/me/household", headers=h("resident", "user_r"))).json()
    assert set(got["request"]) == {"id", "status", "updatedAt"}
    assert (
        got["request"]["id"] == ride["_id"] and got["request"]["status"] == "en_route" and got["request"]["updatedAt"]
    )
    # the PUT answer has the same shape, so saving doesn't hide the ride
    saved = (await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_r"))).json()
    assert saved["request"]["id"] == ride["_id"]
    # once it's closed there's nothing open to show
    await db.requests.update_one({"_id": ride["_id"]}, {"$set": {"status": "closed"}})
    assert (await anon_client.get("/me/household", headers=h("resident", "user_r"))).json()["request"] is None
    # nobody else's household or request leaks in
    assert (await anon_client.get("/me/household", headers=h("resident", "user_x"))).json() is None


@pytest.mark.parametrize("phone", ["+441234567890", "4805551234", "+1480555123", "+1480555123x"])
async def test_household_rejects_non_us_phone(anon_client, db, phone):
    res = await anon_client.put("/me/household", json=household_body(phone=phone), headers=h("resident", "user_r"))
    assert res.status_code == 422
    assert await db.households.count_documents({}) == 0


async def test_household_put_rate_limited(anon_client):
    for _ in range(20):
        assert (await anon_client.put("/me/household", json=household_body(), headers=h("resident", "u"))).is_success
    assert (
        await anon_client.put("/me/household", json=household_body(), headers=h("resident", "u"))
    ).status_code == 429


async def test_household_phone_is_kept_when_left_out_after_the_first_save(anon_client, db):
    """Turning calls off must not need the phone typed again (it's never sent back to the browser)."""
    first = household_body()
    del first["phone"]
    res = await anon_client.put("/me/household", json=first, headers=h("resident", "user_r"))
    assert res.status_code == 422 and res.json()["detail"][0]["loc"] == ["body", "phone"]
    assert await db.households.count_documents({}) == 0

    assert (await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_r"))).is_success
    off = household_body(consent={"calls": False, "texts": False})
    del off["phone"]
    res = await anon_client.put("/me/household", json=off, headers=h("resident", "user_r"))
    assert res.status_code == 200, res.text
    stored = await db.households.find_one({"ownerUserId": "user_r"})
    assert stored["phone"] == "+14805551234"
    assert stored["consent"]["calls"] is False and stored["consent"]["textVersion"] == "2026-12-v1"
    # a new number still replaces the old one, and a bad one is still refused
    new_number = household_body(phone="+14805559999")
    assert (await anon_client.put("/me/household", json=new_number, headers=h("resident", "user_r"))).is_success
    assert (await db.households.find_one({"ownerUserId": "user_r"}))["phone"] == "+14805559999"
    bad = await anon_client.put("/me/household", json=household_body(phone="+4412"), headers=h("resident", "user_r"))
    assert bad.status_code == 422


async def test_ops_registers_phone_household_with_verbal_consent(client, db):
    no = await client.post("/households", json=household_body(name="Rosa", consent={"calls": False, "texts": False}))
    assert no.status_code == 422
    res = await client.post("/households", json=household_body(name="Rosa"))
    assert res.status_code == 200, res.text
    stored = await db.households.find_one({"_id": res.json()["id"]})
    assert stored["name"] == "Rosa" and stored["simulated"] is False and "ownerUserId" not in stored
    assert stored["consent"]["source"] == "operator" and stored["consent"]["recordedBy"] == "user_test"
    assert stored["consent"]["calls"] is True and stored["consent"]["textVersion"] == "2026-12-v1"


# ── driver applications ──────────────────────────────────────────────────────
async def test_driver_application_then_approve_creates_owned_vehicle_and_sets_role(anon_client, client, fake, db):
    fake.add_user("user_d", "d@example.com")
    await anon_client.post("/me/join", headers=h(None, "user_d"))
    res = await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", "user_d"))
    assert res.status_code == 200, res.text
    app = res.json()
    assert app["status"] == "pending" and "phone" not in app
    assert (await anon_client.get("/me", headers=h("resident", "user_d"))).json()["driverApplication"] == "pending"
    mine = (await anon_client.get("/me/driver-application", headers=h("resident", "user_d"))).json()
    assert mine["id"] == app["id"]
    # one open application at a time
    again = await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", "user_d"))
    assert again.status_code == 409

    listed = (await client.get("/drivers/applications")).json()
    assert listed["truncated"] is False
    listed = listed["applications"]
    assert [a["id"] for a in listed] == [app["id"]] and listed[0]["address"]
    view = await db.audit.find_one({"kind": "driverApplications"})
    assert view["ids"] == [app["id"]] and view["role"] == "operator"

    res = await client.post(f"/drivers/applications/{app['id']}/approve")
    assert res.status_code == 200, res.text
    vid = res.json()["vehicleId"]
    v = await db.vehicles.find_one({"_id": vid})
    assert v["simulated"] is False and v["ownerUserId"] == "user_d"
    assert v["capacity"] == {"seats": 5, "wheelchair": 1, "stretcher": 0}
    assert v["location"] == {"type": "Point", "coordinates": [-111.76, 34.87]}
    assert v["status"] == "idle" and v["kind"] == "neighbor" and v["driverName"] == "Ana Lopez"
    assert fake.role_of("user_d") == "driver"
    stored = await db.driverApplications.find_one({"_id": app["id"]})
    assert stored["status"] == "approved" and stored["decidedBy"] == "user_test" and stored["vehicleId"] == vid
    assert (await anon_client.get("/me", headers=h("resident", "user_d"))).json()["driverApplication"] == "approved"
    # approving twice is a conflict, not a second car
    assert (await client.post(f"/drivers/applications/{app['id']}/approve")).status_code == 409
    assert await db.vehicles.count_documents({"ownerUserId": "user_d"}) == 1
    # with the refreshed token, the new driver drives their own car
    pos = await anon_client.post(
        f"/vehicles/{vid}/position", json={"lon": -111.76, "lat": 34.87}, headers=h("driver", "user_d")
    )
    assert pos.status_code == 200


async def test_applicant_changes_consent_and_approval_copies_it_to_the_car(anon_client, client, fake, db):
    fake.add_user("user_d", "d@example.com")
    await anon_client.post("/me/join", headers=h(None, "user_d"))
    # nothing to change before applying
    none = await anon_client.put(
        "/me/driver-application/consent", json={"calls": False, "texts": False}, headers=h("resident", "user_d")
    )
    assert none.status_code == 404
    app = (
        await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", "user_d"))
    ).json()

    res = await anon_client.put(
        "/me/driver-application/consent", json={"calls": True, "texts": False}, headers=h("resident", "user_d")
    )
    assert res.status_code == 200, res.text
    assert res.json()["id"] == app["id"] and res.json()["consent"]["texts"] is False
    stored = await db.driverApplications.find_one({"_id": app["id"]})
    c = stored["consent"]
    assert c == {**c, "calls": True, "texts": False, "source": "self", "textVersion": "2026-12-v1"} and c["at"]
    # someone else's application is never touched
    await anon_client.put(
        "/me/driver-application/consent", json={"calls": False, "texts": False}, headers=h("resident", "user_x")
    )
    assert (await db.driverApplications.find_one({"_id": app["id"]}))["consent"]["calls"] is True
    bad = await anon_client.put(
        "/me/driver-application/consent", json={"calls": "no", "extra": 1}, headers=h("resident", "user_d")
    )
    assert bad.status_code == 422

    vid = (await client.post(f"/drivers/applications/{app['id']}/approve")).json()["vehicleId"]
    v = await db.vehicles.find_one({"_id": vid})
    assert v["consent"]["calls"] is True and v["consent"]["texts"] is False
    # after approval, the driver's change reaches their car too
    res = await anon_client.put(
        "/me/driver-application/consent", json={"calls": False, "texts": False}, headers=h("driver", "user_d")
    )
    assert res.status_code == 200
    assert (await db.vehicles.find_one({"_id": vid}))["consent"]["calls"] is False


async def test_pending_application_count_is_ops_only_and_not_audited(anon_client, client, fake, db):
    for uid in ("user_a", "user_b", "user_c"):
        fake.add_user(uid, f"{uid}@example.com")
        await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", uid))
    app = await db.driverApplications.find_one({"userId": "user_c"})
    await client.post(f"/drivers/applications/{app['_id']}/reject")

    res = await client.get("/drivers/applications/count")
    assert res.status_code == 200 and res.json() == {"pending": 2}
    assert await db.audit.count_documents({"kind": "driverApplications"}) == 0
    assert (await anon_client.get("/drivers/applications/count", headers=h("resident", "user_a"))).status_code == 403


async def test_operators_and_admins_cant_be_approved_as_drivers(anon_client, client, fake, db):
    """Applied as a resident, then made operator or admin: approving would make them a driver too. 409."""
    for uid, role in (("user_o", "operator"), ("user_a2", "admin")):
        fake.add_user(uid, f"{uid}@example.com")
        await anon_client.post("/me/join", headers=h(None, uid))
        res = await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", uid))
        assert res.status_code == 200, res.text
        m = await fake.find_membership(uid)
        fake.memberships[m["id"]]["role"] = {"slug": role}

        r = await client.post(f"/drivers/applications/{res.json()['id']}/approve")
        assert r.status_code == 409 and r.json()["detail"] == "Operators and admins can't be drivers"
        assert fake.role_of(uid) == role
        assert await db.vehicles.count_documents({"ownerUserId": uid}) == 0
        assert (await db.driverApplications.find_one({"_id": res.json()["id"]}))["status"] == "pending"


async def _applied(anon_client, fake, uid: str = "user_d") -> str:
    fake.add_user(uid, f"{uid}@example.com")
    await anon_client.post("/me/join", headers=h(None, uid))
    res = await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", uid))
    assert res.status_code == 200, res.text
    return res.json()["id"]


async def test_two_concurrent_approves_make_one_car(anon_client, client, fake, db, monkeypatch):
    """Two operators press Approve at once: one approves (one car), the other is told someone else is on it."""
    app_id = await _applied(anon_client, fake)
    real_set_role = fake.set_role

    async def slow_set_role(membership_id: str, role: str) -> dict:
        await asyncio.sleep(0.2)  # both requests are past their claim before either makes the car
        return await real_set_role(membership_id, role)

    monkeypatch.setattr(fake, "set_role", slow_set_role)
    url = f"/drivers/applications/{app_id}/approve"
    r1, r2 = await asyncio.gather(client.post(url), client.post(url))
    assert sorted([r1.status_code, r2.status_code]) == [200, 409], (r1.text, r2.text)
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["detail"] == "Someone else is approving this application"
    assert await db.vehicles.count_documents({"ownerUserId": "user_d"}) == 1
    stored = await db.driverApplications.find_one({"_id": app_id})
    assert stored["status"] == "approved" and stored["vehicleId"] and "approving" not in stored
    assert fake.role_of("user_d") == "driver"


async def test_a_stale_approval_lease_can_be_taken_over(anon_client, client, fake, db):
    """An approval that died part-way (approved, no car, lease older than 2 minutes) is finished by the next."""
    app_id = await _applied(anon_client, fake)
    old = utcnow() - timedelta(minutes=3)
    await db.driverApplications.update_one(
        {"_id": app_id},
        {
            "$set": {
                "status": "approved",
                "decidedBy": "user_x",
                "decidedAt": old,
                "approving": "lease_x",
                "approvingAt": old,
            }
        },
    )
    r = await client.post(f"/drivers/applications/{app_id}/approve")
    assert r.status_code == 200, r.text
    assert "approving" not in await db.driverApplications.find_one({"_id": app_id})
    # a fresh lease is someone else at work: 409, nothing changes
    app2 = await _applied(anon_client, fake, "user_e")
    now = utcnow()
    await db.driverApplications.update_one(
        {"_id": app2},
        {
            "$set": {
                "status": "approved",
                "decidedBy": "user_x",
                "decidedAt": now,
                "approving": "lease_y",
                "approvingAt": now,
            }
        },
    )
    r = await client.post(f"/drivers/applications/{app2}/approve")
    assert r.status_code == 409 and r.json()["detail"] == "Someone else is approving this application"
    assert await db.vehicles.count_documents({"ownerUserId": "user_e"}) == 0


async def test_a_driver_owns_at_most_one_real_car(db):
    await db.vehicles.insert_one({"_id": "veh_1", "ownerUserId": "user_v", "simulated": False})
    await db.vehicles.insert_one(
        {"_id": "veh_sim", "ownerUserId": "user_v", "simulated": True}
    )  # stand-ins don't count
    with pytest.raises(DuplicateKeyError):
        await db.vehicles.insert_one({"_id": "veh_2", "ownerUserId": "user_v", "simulated": False})


async def test_all_applications_newest_first_and_says_when_cut(client, db):
    now = utcnow()
    await db.driverApplications.insert_many(
        [
            {"_id": f"da_{i:03}", "userId": f"u{i}", "status": "rejected", "createdAt": now + timedelta(seconds=i)}
            for i in range(501)
        ]
    )
    res = (await client.get("/drivers/applications?status=all")).json()
    assert res["truncated"] is True and len(res["applications"]) == 500
    assert res["applications"][0]["id"] == "da_500" and res["applications"][-1]["id"] == "da_001"
    pending = (await client.get("/drivers/applications")).json()
    assert pending == {"applications": [], "truncated": False}


async def test_saving_without_language_keeps_the_stored_one(anon_client, db):
    """The web form doesn't send `language`: a resident who chose Spanish on a call keeps it."""
    assert (await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_r"))).is_success
    assert (await db.households.find_one({"ownerUserId": "user_r"}))["language"] == "en"  # the default, once
    await db.households.update_one({"ownerUserId": "user_r"}, {"$set": {"language": "es"}})
    assert (
        await anon_client.put("/me/household", json=household_body(people=3), headers=h("resident", "user_r"))
    ).is_success
    assert (await db.households.find_one({"ownerUserId": "user_r"}))["language"] == "es"
    res = await anon_client.put("/me/household", json=household_body(language="en"), headers=h("resident", "user_r"))
    assert res.json()["language"] == "en"  # sent: changed


async def test_reject_leaves_role(anon_client, client, fake, db):
    fake.add_user("user_d", "d@example.com")
    await anon_client.post("/me/join", headers=h(None, "user_d"))
    app = (
        await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", "user_d"))
    ).json()
    res = await client.post(f"/drivers/applications/{app['id']}/reject")
    assert res.status_code == 200 and res.json()["status"] == "rejected"
    assert fake.role_of("user_d") == "resident"
    assert not any(c[0] == "set_role" for c in fake.calls)
    assert await db.vehicles.count_documents({"ownerUserId": "user_d"}) == 0
    assert (await client.post(f"/drivers/applications/{app['id']}/approve")).status_code == 409
    assert (await client.post("/drivers/applications/da_missing/reject")).status_code == 404
    # after a rejection they may apply again
    res = await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", "user_d"))
    assert res.status_code == 200


@pytest.mark.parametrize("bad", [{"seats": 0}, {"seats": 9}, {"phone": "+447700900123"}])
async def test_driver_application_validates(anon_client, bad):
    res = await anon_client.post(
        "/me/driver-application", json=application_body(**bad), headers=h("resident", "user_d")
    )
    assert res.status_code == 422


# ── admin ────────────────────────────────────────────────────────────────────
async def test_invite_operator(anon_client, fake):
    res = await anon_client.post(
        "/admin/invites", json={"email": "new.op@example.com", "role": "operator"}, headers=h("admin", "user_admin")
    )
    assert res.status_code == 200, res.text
    assert res.json()["role"] == "operator" and res.json()["email"] == "new.op@example.com"
    assert fake.calls == [("invite", "new.op@example.com", "operator")]
    bad_role = await anon_client.post(
        "/admin/invites", json={"email": "x@example.com", "role": "driver"}, headers=h("admin", "user_admin")
    )
    assert bad_role.status_code == 422
    bad_email = await anon_client.post(
        "/admin/invites", json={"email": "not-an-email", "role": "operator"}, headers=h("admin", "user_admin")
    )
    assert bad_email.status_code == 422
    as_op = await anon_client.post(
        "/admin/invites", json={"email": "x@example.com", "role": "admin"}, headers=h("operator", "user_op")
    )
    assert as_op.status_code == 403
    assert len(fake.invitations) == 1


async def test_admin_lists_members(anon_client, fake):
    fake.add_user("user_a", "ana@example.com")
    await fake.create_membership("user_a", "resident")
    res = await anon_client.get("/admin/members", headers=h("admin", "user_admin"))
    assert res.status_code == 200 and res.json() == [
        {"userId": "user_a", "email": "ana@example.com", "role": "resident"}
    ]


# ── consent-gated calls ──────────────────────────────────────────────────────
async def _active_zone(db) -> None:
    await db.zones.update_one({"_id": ZONE}, {"$set": {"status": "go"}}, upsert=True)


async def test_dialer_skips_real_household_without_call_consent(db, cartesia):
    await _active_zone(db)
    no_consent = await make_household(db, simulated=False)
    declined = await make_household(db, simulated=False, consent={"calls": False, "texts": True})
    agreed = await make_household(db, simulated=False, consent={"calls": True, "texts": False})
    due = {h["_id"] for h in await dialer.due(db, dialer.utcnow())}
    assert agreed["_id"] in due
    assert no_consent["_id"] not in due and declined["_id"] not in due


async def test_dialer_still_calls_simulated_homes(db, cartesia):
    await _active_zone(db)
    await db.simControl.update_one({"_id": "sim"}, {"$set": {"standIns.voice": True}}, upsert=True)
    sim = await make_household(db)  # no consent field: simulated homes are exempt
    due = {h["_id"] for h in await dialer.due(db, dialer.utcnow())}
    assert sim["_id"] in due


# ── the ops switch ───────────────────────────────────────────────────────────
async def test_ops_control_turns_real_calls_off_and_on(client, db):
    assert (await client.get("/ops/control")).json() == {"realCalls": True, "fireZones": True}
    res = await client.post("/ops/control", json={"realCalls": False})
    assert res.status_code == 200 and res.json() == {"realCalls": False, "fireZones": True}
    assert await dialer.real_calls_on(db) is False
    res = await client.post("/ops/control", json={"realCalls": True, "fireZones": False})
    assert res.json() == {"realCalls": True, "fireZones": False}
    assert await dialer.real_calls_on(db) is True
    doc = await db.simControl.find_one({"_id": "sim"})
    assert doc["standIns"]["fireZones"] is False
    assert (await client.post("/ops/control", json={"voice": True})).status_code == 422


async def test_ops_control_works_in_prod(client, db, monkeypatch):
    """Prod has no /sim/control; /ops/control is its only off switch."""
    from api.core.access import iter_routes
    from api.main import create_app

    monkeypatch.setattr(get_settings(), "env", "prod")
    paths = {r.path for r in iter_routes(create_app())}
    assert "/sim/control" not in paths and "/ops/control" in paths


async def test_approve_rolls_back_when_workos_fails(anon_client, client, fake, db, monkeypatch):
    fake.add_user("user_d", "d@example.com")
    await anon_client.post("/me/join", headers=h(None, "user_d"))
    app = (
        await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", "user_d"))
    ).json()

    async def down(*a, **kw):
        raise workos.WorkOSError(503)

    monkeypatch.setattr(fake, "set_role", down)
    res = await client.post(f"/drivers/applications/{app['id']}/approve")
    assert res.status_code == 502
    assert (await db.driverApplications.find_one({"_id": app["id"]}))["status"] == "pending"
    assert await db.vehicles.count_documents({"ownerUserId": "user_d"}) == 0


# ── the real WorkOS client: request shapes (no network) ──────────────────────
async def test_workos_client_sends_documented_requests():
    import httpx

    seen: list[tuple[str, str, dict, bytes]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path, dict(req.url.params), req.content))
        assert req.headers["authorization"] == "Bearer sk_test"
        if req.url.path == "/user_management/organization_memberships" and req.method == "GET":
            data = [{"id": "om_1", "user_id": "u1", "role": {"slug": "resident"}, "status": "active"}]
            return httpx.Response(200, json={"data": data, "list_metadata": {"after": None}})
        if req.url.path == "/user_management/users" and req.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "u1", "email": "a@example.com"}], "list_metadata": {}})
        return httpx.Response(200, json={"id": "x", "role": {"slug": "driver"}})

    w = workos.WorkOS("sk_test", "org_1", transport=httpx.MockTransport(handler))
    assert (await w.find_membership("u1"))["id"] == "om_1"
    await w.create_membership("u1", "resident")
    await w.set_role("om_1", "driver")
    await w.invite("b@example.com", "operator")
    await w.get_user("u1")
    members = await w.list_members()
    assert members[0]["email"] == "a@example.com" and members[0]["role"] == "resident"

    import json

    calls = [(m, p, q, json.loads(b) if b else None) for m, p, q, b in seen]
    assert calls[0] == (
        "GET",
        "/user_management/organization_memberships",
        {"user_id": "u1", "organization_id": "org_1"},
        None,
    )
    assert calls[1][:2] == ("POST", "/user_management/organization_memberships")
    assert calls[1][3] == {"user_id": "u1", "organization_id": "org_1", "role_slug": "resident"}
    assert calls[2][:2] == ("PUT", "/user_management/organization_memberships/om_1")
    assert calls[2][3] == {"role_slug": "driver"}
    assert calls[3][:2] == ("POST", "/user_management/invitations")
    assert calls[3][3] == {"email": "b@example.com", "organization_id": "org_1", "role_slug": "operator"}
    assert calls[4][:2] == ("GET", "/user_management/users/u1")


async def test_workos_error_is_a_502():
    import httpx

    w = workos.WorkOS("sk_test", "org_1", transport=httpx.MockTransport(lambda r: httpx.Response(422, json={})))
    with pytest.raises(workos.WorkOSError) as e:
        await w.create_membership("u1", "resident")
    assert e.value.status_code == 502 and e.value.upstream == 422


async def test_accounts_need_workos_configured(anon_client):
    res = await anon_client.post("/me/join", headers=h(None, "user_a"))
    assert res.status_code == 503


# ── fix round 1 ──────────────────────────────────────────────────────────────
def _square(lon: float, lat: float, d: float = 0.05) -> dict:
    ring = [[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]
    return {"type": "Polygon", "coordinates": [ring]}


async def test_real_household_is_never_placed_in_a_simulated_zone(anon_client, db):
    """A simulated fire moves simulated zones to SET/GO; a real home inside one must not be dialed for it."""
    await db.zones.insert_one({"_id": "zone_sim", "status": "go", "simulated": True, "polygon": _square(LON, LAT)})
    res = await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_r"))
    assert res.status_code == 200 and res.json()["zoneId"] is None
    # a real (non-simulated) zone around the same point is used
    await db.zones.insert_one({"_id": "zone_real", "status": "ready", "polygon": _square(LON, LAT)})
    res = await anon_client.put("/me/household", json=household_body(), headers=h("resident", "user_r"))
    assert res.json()["zoneId"] == "zone_real"


async def test_manual_dial_refuses_real_household_without_call_consent(client, db, fast_dialer):
    real = await make_household(db, simulated=False)
    declined = await make_household(db, simulated=False, consent={"calls": False, "texts": True})
    for hh in (real, declined):
        res = await client.post("/calls/dial", json={"householdId": hh["_id"]})
        assert res.status_code == 409 and res.json()["detail"] == "no consent to automated calls"
        assert (await db.households.find_one({"_id": hh["_id"]}))["reach"] == "not_called"
    sim = await make_household(db, personaId="p18")  # simulated homes need no consent
    res = await client.post("/calls/dial", json={"householdId": sim["_id"]})
    assert res.status_code == 200
    await dialer.drain()


async def test_approve_resumes_after_a_failure_past_the_status_flip(anon_client, client, fake, db, monkeypatch):
    fake.add_user("user_d", "d@example.com")
    await anon_client.post("/me/join", headers=h(None, "user_d"))
    app = (
        await anon_client.post("/me/driver-application", json=application_body(), headers=h("resident", "user_d"))
    ).json()

    from api.routes import drivers

    real_get_db = drivers.get_db
    failed = []

    class Flaky:
        """The database, except the first vehicle write fails (after WorkOS has already said yes)."""

        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            coll = getattr(self._inner, name)
            if name != "vehicles" or failed:
                return coll

            class Once:
                def __getattr__(self, attr):
                    if attr == "find_one_and_update":

                        async def boom(*a, **kw):
                            failed.append(1)
                            raise RuntimeError("vehicle write failed")

                        return boom
                    return getattr(coll, attr)

            return Once()

    monkeypatch.setattr(drivers, "get_db", lambda: Flaky(real_get_db()))
    res = await client.post(f"/drivers/applications/{app['id']}/approve")
    assert res.status_code == 500 and failed
    stored = await db.driverApplications.find_one({"_id": app["id"]})
    assert stored["status"] == "approved" and "vehicleId" not in stored
    assert fake.role_of("user_d") == "driver"

    res = await client.post(f"/drivers/applications/{app['id']}/approve")  # resumes instead of 409
    assert res.status_code == 200, res.text
    vid = res.json()["vehicleId"]
    assert await db.vehicles.count_documents({"ownerUserId": "user_d"}) == 1
    assert (await db.driverApplications.find_one({"_id": app["id"]}))["vehicleId"] == vid
    # fully approved now: a third call is a conflict, still one car
    assert (await client.post(f"/drivers/applications/{app['id']}/approve")).status_code == 409
    assert await db.vehicles.count_documents({"ownerUserId": "user_d"}) == 1
