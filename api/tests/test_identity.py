import base64
import json
import time
from types import SimpleNamespace

import jwt
import pytest
from fastapi import HTTPException

from api.core import identity
from api.core.identity import Unauthenticated, current_principal, optional_principal, verify_token
from api.tests.factories import TEST_PUBLIC_KEY, token_for


def test_valid_token_gives_principal():
    p = verify_token(token_for("operator", user_id="user_42"))
    assert (p.user_id, p.role, p.session_id) == ("user_42", "operator", "session_test")
    assert p.expires_at.tzinfo is not None


def test_other_org_has_no_role():
    assert verify_token(token_for("admin", org_id="org_other")).role is None


def test_no_org_has_no_role():
    assert verify_token(token_for("admin", org_id=None)).role is None


def test_unknown_role_slug_is_none():
    assert verify_token(token_for("superuser")).role is None


def test_missing_role_claim_is_none():
    assert verify_token(token_for(None)).role is None


def test_wrong_issuer_401():
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin", iss="https://evil.example/user_management/client_test"))


def test_wrong_client_id_401():
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin", client_id="client_other"))


def test_expired_401():
    # 30 s of clock skew is allowed (test_clock_skew_*); past that, expired is expired
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin", exp=int(time.time()) - 60))


def test_clock_skew_within_30s_is_accepted():
    now = int(time.time())
    assert verify_token(token_for("admin", exp=now - 20)).role == "admin"
    assert verify_token(token_for("admin", iat=now + 20)).role == "admin"


def test_clock_skew_beyond_30s_is_401():
    now = int(time.time())
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin", exp=now - 45))
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin", iat=now + 120))


class FakeJWKS:
    """Stands in for PyJWKClient: the cached key set, what WorkOS serves now, and how often it was refetched."""

    def __init__(self, *kids: str) -> None:
        self.cached, self.remote, self.refreshes = list(kids), list(kids), 0

    def get_signing_keys(self, refresh: bool = False):
        if refresh:
            self.refreshes += 1
            self.cached = list(self.remote)
        return [SimpleNamespace(key_id=k, key=f"key-{k}") for k in self.cached]


def _with_kid(kid: str) -> str:
    return jwt.encode({"sub": "x"}, "not-a-real-key-not-a-real-key-123", algorithm="HS256", headers={"kid": kid})


def test_unknown_kid_refetches_the_jwks_at_most_once_a_minute(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(identity.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(identity, "_last_refetch", None)
    jwks = FakeJWKS("k1")
    assert identity._key_for(jwks, _with_kid("k1")) == "key-k1" and jwks.refreshes == 0
    with pytest.raises(jwt.PyJWKClientError):
        identity._key_for(jwks, _with_kid("k2"))
    assert jwks.refreshes == 1
    # another unknown kid within the minute: refused at once, no fetch (process-wide, any kid)
    clock[0] += 59
    with pytest.raises(jwt.PyJWKClientError):
        identity._key_for(jwks, _with_kid("k3"))
    assert jwks.refreshes == 1
    # a minute on, WorkOS rotated: one fetch finds the new key
    clock[0] += 2
    jwks.remote.append("k3")
    assert identity._key_for(jwks, _with_kid("k3")) == "key-k3" and jwks.refreshes == 2


def test_unknown_kid_is_401(monkeypatch):
    monkeypatch.setattr(identity, "_last_refetch", None)
    jwks = FakeJWKS("k1")
    monkeypatch.setattr(identity, "_signing_key", lambda token: identity._key_for(jwks, token))
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin"))  # no kid matches
    assert jwks.refreshes == 1


@pytest.mark.parametrize("claim", ["exp", "iat", "sub", "sid"])
def test_missing_required_claim_401(claim):
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin", **{claim: None}))


def test_alg_none_401():
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    now = int(time.time())
    body = {
        "iss": "https://api.workos.com/user_management/client_test",
        "client_id": "client_test",
        "org_id": "org_test",
        "role": "admin",
        "sub": "u",
        "sid": "s",
        "iat": now,
        "exp": now + 300,
    }
    with pytest.raises(Unauthenticated):
        verify_token(f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(body)}.")


def test_hs256_with_public_key_401():
    from cryptography.hazmat.primitives import serialization

    pem = TEST_PUBLIC_KEY.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    now = int(time.time())
    body = {
        "iss": "https://api.workos.com/user_management/client_test",
        "client_id": "client_test",
        "org_id": "org_test",
        "role": "admin",
        "sub": "u",
        "sid": "s",
        "iat": now,
        "exp": now + 300,
    }
    # PyJWT refuses to sign HS256 with a PEM key, so build the forgery by hand.
    import hashlib
    import hmac

    def b64(b):
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = b64(json.dumps(body).encode())
    sig = b64(hmac.new(pem, f"{head}.{payload}".encode(), hashlib.sha256).digest())
    with pytest.raises(Unauthenticated):
        verify_token(f"{head}.{payload}.{sig}")


def test_garbage_token_401_without_echo():
    with pytest.raises(Unauthenticated) as e:
        verify_token("not.a.jwt-secret-value")
    assert "secret-value" not in str(e.value.detail)


def test_unauthenticated_shape():
    e = Unauthenticated()
    assert isinstance(e, HTTPException)
    assert e.status_code == 401
    assert e.headers == {"WWW-Authenticate": "Bearer"}


async def test_missing_header_401():
    with pytest.raises(Unauthenticated):
        await current_principal("")
    assert await optional_principal("") is None


async def test_current_principal_reads_bearer():
    p = await current_principal(f"Bearer {token_for('driver')}")
    assert p.role == "driver"
    with pytest.raises(Unauthenticated):
        await current_principal(token_for("driver"))  # no Bearer prefix


async def test_optional_principal_bad_token_401():
    with pytest.raises(Unauthenticated):
        await optional_principal("Bearer junk")
    assert (await optional_principal(f"Bearer {token_for('driver')}")).role == "driver"


def test_jwks_down_is_401_and_logged(monkeypatch, caplog):
    def boom(token):
        raise jwt.PyJWKClientConnectionError("down: secret-url")

    monkeypatch.setattr("api.core.identity._signing_key", boom)
    with pytest.raises(Unauthenticated) as e:
        verify_token(token_for("admin"))
    assert e.value.status_code == 401
    assert "PyJWKClientConnectionError" in caplog.text
    assert "secret-url" not in caplog.text


def test_unexpected_error_is_401_and_logged_by_type(monkeypatch, caplog):
    def boom(token):
        raise RuntimeError("tok-leak")

    monkeypatch.setattr("api.core.identity._signing_key", boom)
    with pytest.raises(Unauthenticated):
        verify_token(token_for("admin"))
    assert "RuntimeError" in caplog.text
    assert "tok-leak" not in caplog.text


async def test_dependency_runs_off_the_loop(monkeypatch):
    import threading

    seen = []
    real = verify_token

    def spy(token):
        seen.append(threading.current_thread())
        return real(token)

    monkeypatch.setattr("api.core.identity.verify_token", spy)
    await current_principal(f"Bearer {token_for('driver')}")
    assert seen and seen[0] is not threading.main_thread()
