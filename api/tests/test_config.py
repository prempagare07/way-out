"""Prod refuses unsafe settings; the chat CLI reads its token from Settings."""

import pytest

from api.core.config import Settings, get_settings

WORKOS = {"workos_api_key": "x", "workos_client_id": "x", "workos_organization_id": "x"}
GOOD = {"env": "prod", "cors_origins": "https://a.test", "internal_token": "a-real-token", **WORKOS}


def _prod(**over):
    return Settings(_env_file=None, **{**GOOD, **over})


def test_prod_ok_with_safe_settings():
    assert _prod().env == "prod"


def test_prod_refuses_default_internal_token():
    with pytest.raises(ValueError, match="INTERNAL_TOKEN"):
        _prod(internal_token="dev-token-change-me")


def test_prod_refuses_cors_star():
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        _prod(cors_origins="*")
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        _prod(cors_origins="https://a.test, *")


@pytest.mark.parametrize(
    "name,var",
    [
        ("workos_api_key", "WORKOS_API_KEY"),
        ("workos_client_id", "WORKOS_CLIENT_ID"),
        ("workos_organization_id", "WORKOS_ORGANIZATION_ID"),
    ],
)
def test_prod_needs_workos_settings(name, var):
    with pytest.raises(ValueError, match=var):
        _prod(**{name: ""})


def test_prod_error_never_includes_values():
    with pytest.raises(ValueError) as e:
        _prod(internal_token="dev-token-change-me")
    assert "dev-token-change-me" not in str(e.value).replace("INTERNAL_TOKEN", "")


def test_dev_allows_defaults(monkeypatch):
    monkeypatch.delenv("INTERNAL_TOKEN")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    monkeypatch.delenv("WORKOS_CLIENT_ID")
    s = Settings(_env_file=None, env="dev")
    assert s.cors_origins == "*" and s.internal_token == "dev-token-change-me" and s.workos_client_id == ""


def test_admin_email_set():
    s = Settings(_env_file=None, admin_emails=" A@x.test, ,b@Y.test ")
    assert s.admin_email_set == frozenset({"a@x.test", "b@y.test"})
    assert Settings(_env_file=None).admin_email_set == frozenset()


def test_chat_reads_token_from_settings(monkeypatch):
    from api.agent import chat

    monkeypatch.setattr(get_settings(), "internal_token", "from-settings")
    assert chat._auth_headers() == {"Authorization": "Bearer from-settings"}
