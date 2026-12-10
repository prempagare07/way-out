"""The Cartesia phone agent served from the API at /voice/<VOICE_KEY> (VOICE_MOUNT=true, as on Render).

Proves the SDK's routes work under the prefix on the API's FastAPI/Starlette versions (pyproject overrides
cartesia-line's caps): status, chats pointing at the prefixed websocket, and a whole call over the websocket.
And that the agent is reachable only with the secret key: the SDK's routes have no auth of their own.
The agent's calls to our own /agent/* endpoints are faked; test_agent covers those.
"""

import logging

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from api.core.config import Settings, get_settings

KEY = "a1" * 16
BASE = f"/voice/{KEY}"


class FakeAgentClient:
    turns: list[str] = []

    async def start(self, household_id, call_type, call_id, **kw):
        return {"say": ["Hello from Way Out."], "stage": "greet", "callId": call_id}

    async def turn(self, call_id, household_id, text, language="en"):
        FakeAgentClient.turns.append(text)
        return {"say": ["Thank you. Goodbye."], "stage": "done", "done": True}


@pytest.fixture(autouse=True)
def fresh_settings():
    """Each test reads its own env (monkeypatch.setenv), not settings cached by an earlier test."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def voice_app(monkeypatch):
    monkeypatch.setenv("VOICE_MOUNT", "true")
    monkeypatch.setenv("VOICE_KEY", KEY)
    from api import voice_mount
    from api.main import create_app

    monkeypatch.setattr(voice_mount.load_voice_module(), "AgentClient", FakeAgentClient)
    FakeAgentClient.turns = []
    return create_app()


def test_voice_is_off_unless_enabled():
    from api.main import create_app

    assert not get_settings().voice_mount
    assert TestClient(create_app()).get("/voice/status").status_code == 404


def test_voice_status_answers_under_prefix(voice_app):
    res = TestClient(voice_app).get(f"{BASE}/status")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_voice_chats_points_at_prefixed_websocket(voice_app):
    res = TestClient(voice_app).post(f"{BASE}/chats", json={"call_id": "c1"})
    assert res.status_code == 200
    assert res.json()["websocket_url"] == f"{BASE}/ws"


def test_voice_call_over_prefixed_websocket(voice_app):
    with TestClient(voice_app).websocket_connect(f"{BASE}/ws") as ws:
        ws.send_json({"type": "start", "call_id": "c1", "from": "+15555550100", "agent": {"id": "agent_test"}})
        greeting = ws.receive_json()
        assert greeting["type"] == "message" and greeting["content"] == "Hello from Way Out."
        ws.send_json({"type": "user_state", "value": "speaking"})
        ws.send_json({"type": "message", "content": "yes I need a ride"})
        ws.send_json({"type": "user_state", "value": "idle"})
        # The SDK interleaves control frames (e.g. response_end); keep what the caller hears and the hang-up.
        frames = []
        while not frames or frames[-1]["type"] != "end_call":
            frames.append(ws.receive_json())
        said = [f["content"] for f in frames if f["type"] == "message"]
        assert said == ["Thank you. Goodbye."]
    assert FakeAgentClient.turns == ["yes I need a ride"]


def test_voice_needs_the_key(voice_app):
    """Without the exact key there is no agent: no status, no chat session, no websocket."""
    c = TestClient(voice_app)
    for path in ("/voice/status", f"/voice/{KEY[:-1]}x/status", f"/voice/{KEY.upper()}/status"):
        assert c.get(path).status_code == 404, path
    assert c.post("/voice/chats", json={}).status_code == 404
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/voice/ws"):
            pass


@pytest.mark.parametrize("key", ["", "short", "k" * 31, "k" * 31 + "/", "k" * 31 + "-"])
def test_voice_mount_refuses_a_missing_or_weak_key(monkeypatch, key):
    monkeypatch.setenv("VOICE_MOUNT", "true")
    monkeypatch.setenv("VOICE_KEY", key)
    with pytest.raises(ValidationError, match="VOICE_KEY"):
        Settings(_env_file=None)


def test_settings_error_does_not_print_secrets(monkeypatch):
    """The startup error goes to Render's logs; it must not carry the other settings' values."""
    monkeypatch.setenv("VOICE_MOUNT", "true")
    monkeypatch.setenv("VOICE_KEY", "weak-key-sentinel")
    monkeypatch.setenv("INTERNAL_TOKEN", "token-sentinel")
    with pytest.raises(ValidationError) as err:
        Settings(_env_file=None)
    assert "sentinel" not in str(err.value)


def test_api_does_not_start_without_the_key(monkeypatch):
    from api.main import create_app

    monkeypatch.setenv("VOICE_MOUNT", "true")
    monkeypatch.setenv("VOICE_KEY", "")
    with pytest.raises(ValidationError, match="VOICE_KEY"):
        create_app()


def test_key_is_redacted_from_server_logs(voice_app):
    """uvicorn logs each request path; the key must not reach Render's logs."""
    seen = []

    class Keep(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    access, error = logging.getLogger("uvicorn.access"), logging.getLogger("uvicorn.error")
    handler, levels = Keep(), (access.level, error.level)
    for lg in (access, error):
        lg.addHandler(handler)
        lg.setLevel(logging.INFO)
    try:
        # the shapes of uvicorn's lines: an HTTP request, and a websocket being accepted
        access.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", f"{BASE}/status", "1.1", 200)
        error.info('%s - "WebSocket %s" [accepted]', "1.2.3.4:5", f"{BASE}/ws")
    finally:
        for lg, level in zip((access, error), levels, strict=True):
            lg.removeHandler(handler)
            lg.setLevel(level)
    assert len(seen) == 2 and all(KEY not in line for line in seen)
    assert "/voice/<VOICE_KEY>/status" in seen[0] and "/voice/<VOICE_KEY>/ws" in seen[1]


def test_version_comes_from_git_sha_then_render(monkeypatch):
    monkeypatch.delenv("GIT_SHA", raising=False)
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    assert Settings(_env_file=None).git_sha == "local"
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123render")
    assert Settings(_env_file=None).git_sha == "abc123render"
    monkeypatch.setenv("GIT_SHA", "def456build")
    assert Settings(_env_file=None).git_sha == "def456build"
