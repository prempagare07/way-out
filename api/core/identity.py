"""Verify WorkOS access tokens (RS256, checked against the WorkOS JWKS) and expose the caller."""

import logging
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Literal, get_args

import jwt
from fastapi import Header, HTTPException, status
from starlette.concurrency import run_in_threadpool

from api.core.config import get_settings

Role = Literal["admin", "operator", "driver", "resident"]
ROLES: frozenset[str] = frozenset(get_args(Role))


log = logging.getLogger(__name__)


class Unauthenticated(HTTPException):
    def __init__(self, detail: str = "sign in required") -> None:
        super().__init__(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: Role | None
    session_id: str
    expires_at: datetime


@lru_cache
def _jwks_client(client_id: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"https://api.workos.com/sso/jwks/{client_id}", cache_keys=True, lifespan=3600, timeout=5)


LEEWAY_S = 30  # clock skew allowed on exp and iat
REFETCH_EVERY_S = 60.0  # an unknown kid fetches the JWKS again at most this often (process-wide)
_last_refetch: float | None = None
_refetch_lock = threading.Lock()


def _key_for(jwks, token: str):
    """The key in `jwks` for `token`'s kid. The cached set (refreshed hourly) is tried first. An unknown kid
    (WorkOS rotated keys, or a forged header) fetches the set again only if no other did in the last minute,
    so junk tokens can't make every request a call to WorkOS. Otherwise: PyJWKClientError, a 401."""
    global _last_refetch
    kid = jwt.get_unverified_header(token).get("kid")
    for k in jwks.get_signing_keys():
        if k.key_id == kid:
            return k.key
    with _refetch_lock:
        now = time.monotonic()
        if _last_refetch is not None and now - _last_refetch < REFETCH_EVERY_S:
            raise jwt.PyJWKClientError("unknown signing key")
        _last_refetch = now
    for k in jwks.get_signing_keys(refresh=True):
        if k.key_id == kid:
            return k.key
    raise jwt.PyJWKClientError("unknown signing key")


def _signing_key(token: str):
    """The key that signed `token`. Tests replace this so they never fetch the real JWKS."""
    return _key_for(_jwks_client(get_settings().workos_client_id), token)


def verify_token(token: str) -> Principal:
    s = get_settings()
    if not s.workos_client_id:
        raise Unauthenticated("invalid token")
    try:
        claims = jwt.decode(
            token,
            _signing_key(token),
            algorithms=["RS256"],
            leeway=LEEWAY_S,
            issuer=f"https://api.workos.com/user_management/{s.workos_client_id}",
            options={"require": ["exp", "iat", "sub", "sid"], "verify_aud": False},
        )
    except jwt.PyJWKClientConnectionError as e:
        log.warning("WorkOS JWKS unreachable (%s); refusing token", type(e).__name__)
        raise Unauthenticated("invalid token") from None
    except jwt.PyJWTError:  # bad signature, expired, wrong issuer, unknown key: the normal 401
        raise Unauthenticated("invalid token") from None
    except Exception as e:  # a bug or outage: fail closed, log the type only (never the token)
        log.warning("unexpected error verifying token (%s); refusing token", type(e).__name__)
        raise Unauthenticated("invalid token") from None
    if claims.get("client_id") != s.workos_client_id:
        raise Unauthenticated("invalid token")
    slug = claims.get("role")
    in_org = bool(s.workos_organization_id) and claims.get("org_id") == s.workos_organization_id
    role = slug if in_org and slug in ROLES else None
    return Principal(
        user_id=claims["sub"],
        role=role,
        session_id=claims["sid"],
        expires_at=datetime.fromtimestamp(claims["exp"], UTC),
    )


def _bearer(authorization: str) -> str | None:
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


async def current_principal(authorization: str = Header(default="")) -> Principal:
    token = _bearer(authorization)
    if token is None:
        raise Unauthenticated()
    return await run_in_threadpool(verify_token, token)


async def optional_principal(authorization: str = Header(default="")) -> Principal | None:
    token = _bearer(authorization)
    return await run_in_threadpool(verify_token, token) if token else None
