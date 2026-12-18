"""Zone status: the webhook (a county alert feed later) sets a zone, and SET starts the calls."""

import pytest

from api.agent import dialer
from api.tests.factories import AUTH, make_household

ZONE = "zone_oak_creek_14"


@pytest.fixture(autouse=True)
def fast(fast_dialer, monkeypatch):
    monkeypatch.setattr(dialer, "STANDIN_NEVER", 0.0)


async def test_webhook_set_starts_the_calls(client, db):
    await db.zones.update_one({"_id": ZONE}, {"$set": {"name": "Oak Creek 14", "status": "ready"}}, upsert=True)
    hh = await make_household(db, personaId="p02", zoneId=ZONE)
    await db.simControl.update_one({"_id": "sim"}, {"$set": {"standIns.voice": True}}, upsert=True)
    assert await dialer.tick(db, dialer.Pacer()) == 0  # READY: nobody is called

    r = await client.post(
        f"/zones/{ZONE}/status", json={"status": "set", "sourceUrl": "https://feed.example.test"}, headers=AUTH
    )
    assert r.status_code == 200
    zone = await db.zones.find_one({"_id": ZONE})
    assert zone["status"] == "set" and zone["source"] == "webhook" and zone["sourceUrl"] == "https://feed.example.test"

    assert await dialer.tick(db, dialer.Pacer()) == 1  # SET → the dialer calls the home, no other click
    await dialer.drain()
    assert (await db.households.find_one({"_id": hh["_id"]}))["reach"] == "answered"


async def test_webhook_needs_the_token(anon_client, db):
    assert (await anon_client.post(f"/zones/{ZONE}/status", json={"status": "go"})).status_code == 401
