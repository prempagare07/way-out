"""Test setup. Uses an in-memory mock Mongo by default.

Set MONGODB_TEST_URI (CI does) to run against a real MongoDB, which is what proves atomic accept.
"""

import os
import uuid

os.environ.setdefault("ENV", "test")
os.environ["RUN_WORKERS"] = "false"
os.environ["INTERNAL_TOKEN"] = "test-token"
os.environ["WORKOS_CLIENT_ID"] = "client_test"
os.environ["WORKOS_ORGANIZATION_ID"] = "org_test"
os.environ["WORKOS_API_KEY"] = ""
# Tests never call real services, even if a developer's .env has keys (env vars override .env).
for _k in (
    "ANTHROPIC_API_KEY",
    "CARTESIA_API_KEY",
):
    os.environ[_k] = ""

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from api.core import db as dbmod  # noqa: E402
from api.core.config import get_settings  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _test_jwks(monkeypatch):
    """Token verification uses the test RSA key, never the real WorkOS JWKS."""
    from api.core import identity
    from api.tests.factories import TEST_PUBLIC_KEY

    monkeypatch.setattr(identity, "_signing_key", lambda token: TEST_PUBLIC_KEY)


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Rate limits are in memory; each test starts with none used."""
    from api.core import ratelimit

    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture
def token_for():
    from api.tests.factories import token_for as _token_for

    return _token_for


@pytest.fixture
async def db():
    uri = os.environ.get("MONGODB_TEST_URI")
    if uri:
        from motor.motor_asyncio import AsyncIOMotorClient

        client = AsyncIOMotorClient(uri, tz_aware=True)
        name = f"wayout_test_{uuid.uuid4().hex[:8]}"
        database = client[name]
    else:
        from mongomock_motor import AsyncMongoMockClient

        client = AsyncMongoMockClient(tz_aware=True)
        name = None
        database = client["wayout_test"]

    await dbmod.ensure_indexes(database)
    dbmod.set_db(database)
    yield database
    if name:
        await client.drop_database(name)
        client.close()


@pytest.fixture
async def client(db):
    """Signed in as an operator (user_test). A request's own Authorization header overrides this one."""
    from api.main import create_app
    from api.tests.factories import token_for

    headers = {"Authorization": f"Bearer {token_for('operator')}"}
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test", headers=headers) as c:
        yield c


@pytest.fixture
async def anon_client(db):
    """No Authorization header."""
    from api.main import create_app

    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        yield c


@pytest.fixture
def cartesia(monkeypatch):
    """Cartesia looks configured, and every call is recorded instead of placed. → [(phone, callId)]"""
    s = get_settings()
    for k in ("cartesia_api_key", "cartesia_agent_id", "cartesia_from_number_id"):
        monkeypatch.setattr(s, k, "x")
    calls = []

    async def fake(hh, call_id, call_type="outbound"):
        calls.append((hh["phone"], call_id))
        return "ac_1"

    monkeypatch.setattr("api.agent.dialer._cartesia_call", fake)
    return calls


@pytest.fixture
def fast_dialer(monkeypatch):
    """No paid models, no Cartesia, no rate limits or pauses, and stand-ins always answer."""
    s = get_settings()
    for k, v in {
        "anthropic_api_key": "",
        "standin_turn_delay_s": 0.0,
        "standin_rate_per_s": 1e9,
        "dial_rate_per_s": 1e9,
        "cartesia_api_key": "",
    }.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr("api.agent.dialer.STANDIN_NO_ANSWER", 0.0)
