"""Serve the Cartesia phone agent (voice/main.py) from this API at /voice, so one Render service runs both.

voice/ stays a thin client: it still reaches this API over HTTP (PUBLIC_API_URL, INTERNAL_TOKEN) exactly as it
did when Cartesia hosted it. This module only hosts its FastAPI app. Point Cartesia at it with
`cartesia connect --url https://<api-url>/voice`.

Routes under the mount: GET /voice/status, POST /voice/chats, WebSocket /voice/ws.
"""

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

from fastapi import FastAPI

from api.core.config import get_settings

PREFIX = "/voice"
VOICE_DIR = Path(__file__).resolve().parent.parent / "voice"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_voice_module() -> ModuleType:
    """Import voice/main.py. It reads PUBLIC_API_URL and INTERNAL_TOKEN from the environment at import time,
    so fill them from this API's settings when only a .env file set them: both sides then share one token."""
    s = get_settings()
    os.environ.setdefault("PUBLIC_API_URL", s.public_api_url)
    os.environ.setdefault("INTERNAL_TOKEN", s.internal_token)
    if "wayout_voice" in sys.modules:
        return sys.modules["wayout_voice"]
    # voice/main.py does `from client import AgentClient`; register voice/client.py under that name.
    if "client" not in sys.modules:
        _load("client", VOICE_DIR / "client.py")
    return _load("wayout_voice", VOICE_DIR / "main.py")


def mount(app: FastAPI) -> None:
    voice = load_voice_module().app
    # POST /chats answers with the websocket path. The SDK says "/ws", which ignores the mount; the route
    # itself stays /ws inside the sub-app, so only the advertised path changes.
    voice.ws_route = f"{PREFIX}/ws"
    app.mount(PREFIX, voice.fastapi_app)
