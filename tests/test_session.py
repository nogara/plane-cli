"""Tests for the browser-session store and login (ADR-0010)."""

from __future__ import annotations

import stat
from unittest.mock import MagicMock, patch

import pytest

from planecli import session as session_mod
from planecli.session import (
    SessionClient,
    SessionExpiredError,
    StoredSession,
    delete_session,
    load_session,
    save_session,
)


@pytest.fixture(autouse=True)
def _session_file(tmp_path, monkeypatch):
    monkeypatch.setattr(session_mod, "SESSION_FILE", tmp_path / ".plane_sessions")


def _stored(workspace="ws"):
    return StoredSession(
        workspace=workspace,
        base_url="https://plane.example.com",
        cookie_name="session-id",
        cookie_value="s3cret-cookie",
        email="me@example.com",
        created_at="2026-12-06T00:00:00+00:00",
    )


def test_store_round_trip_and_mode_0600():
    save_session(_stored())
    mode = stat.S_IMODE(session_mod.SESSION_FILE.stat().st_mode)
    assert mode == 0o600
    assert load_session("ws") == _stored()
    assert load_session("other") is None


def test_store_keyed_by_workspace_and_delete():
    save_session(_stored("a"))
    save_session(_stored("b"))
    assert delete_session("a") is True
    assert load_session("a") is None
    assert load_session("b") is not None
    assert delete_session("a") is False


def test_repr_hides_cookie():
    assert "s3cret-cookie" not in repr(_stored())


def _login_http(location: str, cookies: dict[str, str]):
    http = MagicMock()
    http.headers = {}
    csrf = MagicMock(status_code=200)
    csrf.json.return_value = {"csrf_token": "tok"}
    http.get.return_value = csrf
    http.post.return_value = MagicMock(status_code=302, headers={"Location": location})
    jar = []
    for name, value in {"csrftoken": "tok", **cookies}.items():
        c = MagicMock()
        c.name, c.value = name, value
        jar.append(c)
    http.cookies = MagicMock(__iter__=lambda self: iter(jar))
    return http


@patch.object(session_mod.SessionClient, "get", return_value={"id": "u1"})
@patch("requests.Session")
def test_login_posts_csrf_form_and_keeps_only_session_cookie(mock_session, mock_me):
    http = _login_http("https://plane.example.com/ws/", {"session-id": "abc"})
    mock_session.return_value = http

    s = session_mod.login("https://plane.example.com/", "ws", "me@example.com", "pw")

    url = http.post.call_args[0][0]
    assert url == "https://plane.example.com/auth/sign-in/"
    assert http.post.call_args.kwargs["data"] == {
        "email": "me@example.com",
        "password": "pw",
        "csrfmiddlewaretoken": "tok",
    }
    assert http.post.call_args.kwargs["headers"]["Referer"] == "https://plane.example.com/"
    assert (s.cookie_name, s.cookie_value) == ("session-id", "abc")
    assert s.base_url == "https://plane.example.com"
    mock_me.assert_called_once_with("/api/users/me/")


@patch("requests.Session")
def test_login_error_redirect_raises(mock_session):
    from planecli.exceptions import PlaneCLIError

    mock_session.return_value = _login_http(
        "https://plane.example.com/?error_code=5020&error_message=INVALID_PASSWORD", {}
    )

    with pytest.raises(PlaneCLIError, match="INVALID_PASSWORD"):
        session_mod.login("https://plane.example.com", "ws", "me@example.com", "bad")


@patch("requests.Session")
def test_client_401_is_session_expired_with_login_hint(mock_session):
    http = MagicMock()
    http.headers = {}
    http.request.return_value = MagicMock(status_code=401)
    mock_session.return_value = http

    with pytest.raises(SessionExpiredError) as exc:
        SessionClient(_stored()).get("/api/users/me/")
    assert "planecli session login -w ws" in exc.value.hint
    assert "s3cret-cookie" not in exc.value.message + exc.value.hint


def test_resolve_workspace_target_without_api_key(tmp_path, monkeypatch):
    from planecli import config

    cfg = tmp_path / ".plane_api"
    cfg.write_text(
        "workspace=main\nbase_url=https://a.example\n[other]\nbase_url=https://b.example\n"
    )
    monkeypatch.setattr(config, "CONFIG_FILE", cfg)
    monkeypatch.delenv("PLANE_WORKSPACE", raising=False)
    monkeypatch.delenv("PLANE_BASE_URL", raising=False)
    monkeypatch.setattr(config, "_cli_workspace", None)

    assert config.resolve_workspace_target() == ("main", "https://a.example")
    assert config.resolve_workspace_target("other") == ("other", "https://b.example")
    assert config.resolve_workspace_target("adhoc") == ("adhoc", None)
