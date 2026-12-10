"""Phone numbers never leave the API through its open reads or the /live socket (AUDIT S2).

Real residents' and volunteer drivers' numbers are private. Only token-gated endpoints (/persona) return
them. `phoneKey` counts too: it's a short hash of the number, cheap to reverse over the US number space.
"""

from typing import Any

from api.core.util import PRIVATE_FIELDS
from api.live import LiveHub, events_for_change
from api.tests.factories import make_household, make_request, make_vehicle

PRIVATE = PRIVATE_FIELDS
assert {"phone", "standInPhone", "phoneKey"} <= PRIVATE  # the list can grow, never lose these


def leaked(value: Any) -> set[str]:
    """Every private field name anywhere in a JSON-like value."""
    if isinstance(value, dict):
        return (PRIVATE & value.keys()) | {k for v in value.values() for k in leaked(v)}
    if isinstance(value, list):
        return {k for v in value for k in leaked(v)}
    return set()


async def _world(db) -> tuple[dict, dict]:
    hh = await make_household(db, simulated=False, phone="+14805551234", standInPhone="+15550000009")
    await make_request(db, householdId=hh["_id"])  # /requests/open embeds this household
    vh = await make_vehicle(db, kind="volunteer", phone="+14805550000", phoneKey="abc123def456")
    return hh, vh


async def test_open_reads_carry_no_phone_numbers(client, db):
    _, vh = await _world(db)
    for path in ("/households", "/requests/open", "/vehicles", f"/vehicles/{vh['_id']}/run"):
        r = await client.get(path)
        assert r.status_code == 200, path
        assert r.json(), path  # the test world shows up, so an empty answer can't pass
        assert not leaked(r.json()), (path, leaked(r.json()))


async def test_open_reads_keep_everything_else(client, db):
    hh, _ = await _world(db)
    (got,) = [h for h in (await client.get("/households")).json() if h["id"] == hh["_id"]]
    assert got["address"] == hh["address"] and got["location"] == hh["location"]


def test_live_events_carry_no_phone_numbers():
    hub = LiveHub()
    household = {"_id": "hh_1", "phone": "+14805551234", "standInPhone": "+15550000009", "address": "1 Main St"}
    vehicle = {"_id": "vh_1", "phone": "+14805550000", "phoneKey": "abc123def456", "location": None}
    for coll, doc in (("households", household), ("vehicles", vehicle)):
        events = events_for_change(coll, {"operationType": "insert", "fullDocument": doc}, hub)
        assert events, coll
        assert not leaked([data for _, data in events]), coll
        if coll == "households":
            assert events[0][1]["address"] == "1 Main St"
