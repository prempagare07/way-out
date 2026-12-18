"""A thin client for the WorkOS User Management REST API: users, organization memberships, invitations.

The API alone writes memberships, roles and invitations. Everything is scoped to one organization
(WORKOS_ORGANIZATION_ID). Roles are always passed explicitly (`role_slug`); we never rely on the WorkOS
default role. Logs carry status codes and paths only: never the API key, and never an email.

Routes take `Depends(get_workos)`; tests replace `_factory` with an in-memory fake.
"""

import logging
from typing import Any

import httpx
from fastapi import HTTPException, status

from api.core.config import get_settings

log = logging.getLogger(__name__)

BASE_URL = "https://api.workos.com"
TIMEOUT_S = 10.0
PAGE = 100
MAX_PAGES = 20  # 2,000 members is far past one Way Out organization


class WorkOSError(HTTPException):
    """WorkOS refused or failed a call: `502` to our caller. `upstream` is WorkOS's status (0 = no answer)."""

    def __init__(self, upstream: int) -> None:
        super().__init__(status.HTTP_502_BAD_GATEWAY, "the account service failed; try again")
        self.upstream = upstream


class WorkOS:
    def __init__(self, api_key: str, organization_id: str, *, base_url: str = BASE_URL, transport=None) -> None:
        self.organization_id = organization_id
        self._client_args: dict[str, Any] = {
            "base_url": base_url,
            "timeout": TIMEOUT_S,
            "headers": {"Authorization": f"Bearer {api_key}"},
            "transport": transport,
        }

    async def _call(self, method: str, path: str, **kw) -> dict:
        try:
            async with httpx.AsyncClient(**self._client_args) as c:
                res = await c.request(method, path, **kw)
        except httpx.HTTPError as e:
            log.warning("WorkOS %s %s unreachable (%s)", method, path.split("?")[0], type(e).__name__)
            raise WorkOSError(0) from None
        if res.is_error:
            log.warning("WorkOS %s %s → %s", method, path.split("?")[0], res.status_code)
            raise WorkOSError(res.status_code)
        return res.json()

    async def get_user(self, user_id: str) -> dict:
        """→ {id, email, email_verified, first_name, last_name, ...}"""
        return await self._call("GET", f"/user_management/users/{user_id}")

    async def find_membership(self, user_id: str) -> dict | None:
        """This user's membership in our organization (→ {id, user_id, organization_id, role: {slug}, status}),
        or None."""
        res = await self._call(
            "GET",
            "/user_management/organization_memberships",
            params={"user_id": user_id, "organization_id": self.organization_id},
        )
        data = res.get("data") or []
        return data[0] if data else None

    async def create_membership(self, user_id: str, role: str) -> dict:
        return await self._call(
            "POST",
            "/user_management/organization_memberships",
            json={"user_id": user_id, "organization_id": self.organization_id, "role_slug": role},
        )

    async def set_role(self, membership_id: str, role: str) -> dict:
        return await self._call(
            "PUT", f"/user_management/organization_memberships/{membership_id}", json={"role_slug": role}
        )

    async def invite(self, email: str, role: str) -> dict:
        """→ the invitation {id, email, state, expires_at, ...}. WorkOS emails the invite link."""
        return await self._call(
            "POST",
            "/user_management/invitations",
            json={"email": email, "organization_id": self.organization_id, "role_slug": role},
        )

    async def _list(self, path: str, params: dict) -> list[dict]:
        rows: list[dict] = []
        after = None
        for _ in range(MAX_PAGES):
            page = await self._call(
                "GET", path, params={**params, "limit": PAGE, **({"after": after} if after else {})}
            )
            rows += page.get("data") or []
            after = (page.get("list_metadata") or {}).get("after")
            if not after:
                break
        return rows

    async def list_members(self) -> list[dict]:
        """Everyone in our organization → [{userId, email, firstName, lastName, role, status}]."""
        org = {"organization_id": self.organization_id}
        memberships = await self._list("/user_management/organization_memberships", org)
        users = {u["id"]: u for u in await self._list("/user_management/users", org)}
        out = []
        for m in memberships:
            u = users.get(m.get("user_id"), {})
            out.append(
                {
                    "userId": m.get("user_id"),
                    "email": u.get("email"),
                    "firstName": u.get("first_name"),
                    "lastName": u.get("last_name"),
                    "role": (m.get("role") or {}).get("slug"),
                    "status": m.get("status"),
                }
            )
        return out


def role_of(membership: dict) -> str | None:
    return (membership.get("role") or {}).get("slug")


def _factory() -> WorkOS:
    s = get_settings()
    if not (s.workos_api_key and s.workos_organization_id):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "accounts are not configured (WORKOS_API_KEY)")
    return WorkOS(s.workos_api_key, s.workos_organization_id)


def get_workos() -> WorkOS:
    """FastAPI dependency. 503 when WORKOS_API_KEY or WORKOS_ORGANIZATION_ID is not set."""
    return _factory()
