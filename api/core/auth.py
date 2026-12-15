"""`/agent/*` and webhooks need `Authorization: Bearer $INTERNAL_TOKEN` (CONTRACT §2)."""

import hmac

from fastapi import Header, HTTPException, status

from api.core.config import get_settings


def is_internal(authorization: str) -> bool:
    """Is this Authorization header the internal token? Constant-time."""
    expected = f"Bearer {get_settings().internal_token}"
    return hmac.compare_digest(authorization.encode(), expected.encode())


async def require_internal_token(authorization: str = Header(default="")) -> None:
    if not is_internal(authorization):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad or missing internal token")
