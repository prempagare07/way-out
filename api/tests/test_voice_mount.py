"""The Cartesia phone agent served from the API at /voice (VOICE_MOUNT=true, as on Render).

Proves the SDK's routes work under the prefix on the API's FastAPI/Starlette versions (pyproject overrides
cartesia-line's caps): /voice/status, /voice/chats pointing at the prefixed websocket, and a whole call
over /voice/ws. The agent's calls to our own /agent/* endpoints are faked; test_agent covers those.
"""

import pytest
from starlette.testclient import TestClient

from api.core.config import Settings, get_settings


class FakeAgentClient:
    turns: list[str] = []

    async def start(self, household_id, call_type, call_id, **kw):
        return {"say": ["Hello from Way Out."], "stage": "greet", "callId": call_id}

    async def turn(self, call_id, household_id, text, language="en"):
        FakeAgentClient.turns.append(text)
        return {"say": ["Thank you. Goodbye."], "stage": "done", "done": True}


@pytest.fixture
def voice_app(monkeypatch):
    monkeypatch.setenv("VOICE_MOUNT", "true")
    get_settings.cache_clear()
    from api import voice_mount
    from api.main import create_app

    monkeypatch.setattr(voice_mount.load_voice_module(), "AgentClient", FakeAgentClient)
    FakeAgentClient.turns = []
    yield create_app()
    get_settings.cache_clear()


def test_voice_is_off_unless_enabled():
    from api.main import create_app

    get_settings.cache_clear()
    assert not get_settings().voice_mount
    assert TestClient(create_app()).get("/voice/status").status_code == 404


def test_voice_status_answers_under_prefix(voice_app):
    res = TestClient(voice_app).get("/voice/status")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_voice_chats_points_at_prefixed_websocket(voice_app):
    res = TestClient(voice_app).post("/voice/chats", json={"call_id": "c1"})
    assert res.status_code == 200
    assert res.json()["websocket_url"] == "/voice/ws"


def test_voice_call_over_prefixed_websocket(voice_app):
    with TestClient(voice_app).websocket_connect("/voice/ws") as ws:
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


def test_version_comes_from_git_sha_then_render(monkeypatch):
    monkeypatch.delenv("GIT_SHA", raising=False)
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    assert Settings(_env_file=None).git_sha == "local"
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123render")
    assert Settings(_env_file=None).git_sha == "abc123render"
    monkeypatch.setenv("GIT_SHA", "def456build")
    assert Settings(_env_file=None).git_sha == "def456build"
