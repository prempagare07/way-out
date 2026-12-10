"""Serve the Cartesia phone agent (voice/main.py) from this API, so one Render service runs both.

voice/ stays a thin client: it still reaches this API over HTTP (PUBLIC_API_URL, INTERNAL_TOKEN) exactly as it
did when Cartesia hosted it. This module only hosts its FastAPI app.

The SDK's routes have no authentication, and the agent acts with INTERNAL_TOKEN, so the app is served only
under a secret path, /voice/<VOICE_KEY> (Settings refuses the mount without a strong key). The secret is in
the path, not a header checked by middleware, because Cartesia connects by URL only:
`cartesia connect --url https://<api-url>/voice/<VOICE_KEY>`. The key is redacted from the server's logs.

Routes under the mount: GET .../status, POST .../chats, WebSocket .../ws.
"""

import importlib.util
import logging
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


class RedactKey(logging.Filter):
    """Keeps the key out of the logs: uvicorn logs every request path (`/voice/<key>/ws`)."""

    def __init__(self, key: str):
        super().__init__()
        self.key = key

    def filter(self, record: logging.LogRecord) -> bool:
        if self.key in str(record.msg):
            record.msg = str(record.msg).replace(self.key, "<VOICE_KEY>")
        if isinstance(record.args, tuple):
            record.args = tuple(self._redact(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: self._redact(v) for k, v in record.args.items()}
        return True

    def _redact(self, value: object) -> object:
        return value.replace(self.key, "<VOICE_KEY>") if isinstance(value, str) else value


def mount(app: FastAPI, key: str) -> None:
    # uvicorn: request lines and websocket accept/close lines; api: ErrorsAsJson logs the path of a failed request
    for name in ("uvicorn.access", "uvicorn.error", "api"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, RedactKey) and f.key == key for f in logger.filters):
            logger.addFilter(RedactKey(key))
    path = f"{PREFIX}/{key}"
    voice = load_voice_module().app
    # POST /chats answers with the websocket path. The SDK says "/ws", which ignores the mount; the route
    # itself stays /ws inside the sub-app, so only the advertised path changes.
    voice.ws_route = f"{path}/ws"
    app.mount(path, voice.fastapi_app)
