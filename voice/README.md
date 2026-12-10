# voice/: Cartesia Line agent

Thin client: `main.py` relays every caller turn to the API and speaks back `say[]` exactly. No LLM runs
here; interpretation, the state machine, templates and the honesty guard all live in `api/agent/`.

| | |
|---|---|
| Where it runs | Inside the API service, mounted at `/voice` when `VOICE_MOUNT=true` (see `api/voice_mount.py`). Routes: `GET /voice/status`, `POST /voice/chats`, WebSocket `/voice/ws` |
| Cartesia agent and number | Your own, from config only: `CARTESIA_AGENT_ID`, `CARTESIA_FROM_NUMBER_ID` (Render env; see docs/MIGRATION.md §3). Never hardcode them |
| Call context | Outbound calls pass `householdId`, `callId`, `callType`, `language` as dynamic variables (set by `api/agent/dialer.py` and `callbacks.py`). Inbound calls use `DEFAULT_HOUSEHOLD_ID` |
| Env it reads | `PUBLIC_API_URL`, `INTERNAL_TOKEN` (the same token as the API), `DEFAULT_HOUSEHOLD_ID` (optional). When mounted, these come from the API service's env |
| If the API is down | The agent says a fixed safety line ("If you can leave safely, leave now. If fire reaches your home, call 911.") and hangs up |

## Connect Cartesia to it (self-hosted)

Cartesia stopped hosting Line SDK code on Dec 1, 2026, so the agent runs in our API service and Cartesia
connects to it:

```bash
curl -fsSL https://cartesia.sh | sh              # CLI, once
cartesia auth login                             # paste CARTESIA_API_KEY when asked
cartesia connect --url https://<api-url>/voice  # <api-url> = the Render URL, e.g. wayout-api.onrender.com
curl https://<api-url>/voice/status             # {"status":"ok", ...}
```

On Render Free the service sleeps after 15 idle minutes. Wake it (`curl https://<api-url>/health`) before a
test call, and move to Starter before real residents are called.

## Test without a phone

- `cd api && uv run pytest tests/test_voice_mount.py` runs a whole call over `/voice/ws` with the API calls faked.
- Locally: start the API with `VOICE_MOUNT=true`, then `curl localhost:8000/voice/status`. To try turns,
  drive `main.WayOutAgent` with `CallStarted` / `UserTurnEnded` events.
