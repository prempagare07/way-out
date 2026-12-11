"""Settings, read from env vars (see .env.example). ENV picks the database: wayout_<env>."""

import os
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

VERSION = "0.0.1"
VOICE_KEY_MIN_LENGTH = 32  # e.g. `openssl rand -hex 24`


class Settings(BaseSettings):
    # hide_input_in_errors: a ValidationError would otherwise print every setting, secrets included, to the logs.
    # The test suite (ENV=test, set by tests/conftest.py) never reads a developer's .env: only the env vars it sets.
    model_config = SettingsConfigDict(
        env_file=None if os.environ.get("ENV") == "test" else (".env", "../.env"),
        extra="ignore",
        hide_input_in_errors=True,
    )

    env: Literal["dev", "staging", "prod", "test"] = "dev"
    # Build version for /health: GIT_SHA (docker build arg), else Render's RENDER_GIT_COMMIT, else "local".
    git_sha: str = ""
    render_git_commit: str = ""

    mongodb_uri: str = "mongodb://localhost:27017"

    # Live calls: Claude interprets what the resident said when this key is set, else the free rules.
    # Simulated calls (stand-ins, evals) always use the rules, whatever is set here.
    anthropic_api_key: str = ""
    # CLAUDE_FALLBACK_MODEL is the older name; it still works.
    claude_model: str = Field(
        "claude-haiku-5-5", validation_alias=AliasChoices("CLAUDE_MODEL", "CLAUDE_FALLBACK_MODEL")
    )
    claude_judge_model: str = "claude-opus-5-5"  # evals/run.py --judge claude only (bills; run by hand)

    cartesia_api_key: str = ""
    cartesia_agent_id: str = ""
    cartesia_from_number_id: str = ""

    # Dialer. Cartesia numbers place at most 1 outbound call/s; stand-ins have no such limit.
    dial_rate_per_s: float = 1.0
    standin_rate_per_s: float = 2.0
    standin_concurrency: int = 20
    standin_turn_delay_s: float = 0.6  # pause between stand-in turns, so /calls looks like a call
    reach_ladder_scale: float = 1.0  # 0.1 = retries after 12 s / 30 s instead of 2 / 5 min (demo)
    public_api_url: str = "http://localhost:8000"
    internal_token: str = "dev-token-change-me"
    cors_origins: str = "*"  # comma-separated

    # Serve the Cartesia phone agent at /voice/<voice_key> (api/voice_mount.py). On in render.yaml.
    voice_mount: bool = False
    voice_key: str = ""

    # Background workers (offer expiry, change streams). Off in tests.
    run_workers: bool = True
    offer_ttl_seconds: int = 120

    @model_validator(mode="after")
    def _version_fallback(self) -> "Settings":
        self.git_sha = self.git_sha or self.render_git_commit or "local"
        return self

    @model_validator(mode="after")
    def _voice_needs_key(self) -> "Settings":
        if self.voice_mount and not (
            len(self.voice_key) >= VOICE_KEY_MIN_LENGTH and self.voice_key.isascii() and self.voice_key.isalnum()
        ):
            raise ValueError(
                f"VOICE_MOUNT=true needs VOICE_KEY: at least {VOICE_KEY_MIN_LENGTH} ASCII letters or digits "
                "(openssl rand -hex 24)"
            )
        return self

    @property
    def standins_allowed(self) -> bool:
        """Prod has no simulator, so it never acts on stored stand-in drivers, approval or voice."""
        return self.env != "prod"

    @property
    def db_name(self) -> str:
        return f"wayout_{self.env}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
