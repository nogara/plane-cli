"""Browser-session login for the parts of Plane the API token cannot reach.

Some Plane instances answer ``404 Page not found`` on every ``/api/v1/`` pages
endpoint, while the web app's internal API (``/api/...``) serves Pages but only
to a logged-in browser session. This module logs in the way the web app does,
keeps the session cookie, and talks to the internal API with it.

Secrets: the password is read with getpass, sent once to ``/auth/sign-in/``
and never stored or printed. Only the session cookie is kept, in
``~/.plane_sessions`` (mode 0600, JSON keyed by workspace slug). Nothing in
this module prints the cookie. See ADR-0010.
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from planecli.exceptions import APIError, PlaneCLIError

SESSION_FILE = Path.home() / ".plane_sessions"

# Plane's default SESSION_COOKIE_NAME; an instance may rename it, so login
# records whichever non-CSRF cookie the sign-in sets.
DEFAULT_COOKIE_NAME = "session-id"
_TIMEOUT = 30


class SessionExpiredError(PlaneCLIError):
    """The stored session is missing, expired, or was signed out."""

    def __init__(self, workspace: str, base_url: str = "") -> None:
        url = f" --base-url {base_url}" if base_url else ""
        super().__init__(
            f"The Plane session for workspace '{workspace}' has expired or is invalid.",
            exit_code=2,
            hint=f"Log in again: planecli session login -w {workspace}{url}",
        )


@dataclass
class StoredSession:
    """One workspace's session. ``cookie_value`` is a secret: never print it."""

    workspace: str
    base_url: str
    cookie_name: str
    cookie_value: str
    email: str
    created_at: str

    def __repr__(self) -> str:  # keep the cookie out of tracebacks and logs
        return (
            f"StoredSession(workspace={self.workspace!r}, base_url={self.base_url!r}, "
            f"email={self.email!r}, created_at={self.created_at!r})"
        )


def _read_store() -> dict[str, dict[str, Any]]:
    if not SESSION_FILE.exists():
        return {}
    try:
        data = json.loads(SESSION_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_store(data: dict[str, dict[str, Any]]) -> None:
    """Write the store with mode 0600 from the first byte (no world-readable window)."""
    tmp = SESSION_FILE.with_name(SESSION_FILE.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2)
    os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    os.replace(tmp, SESSION_FILE)


def load_session(workspace: str) -> StoredSession | None:
    """The stored session for a workspace slug, or None."""
    entry = _read_store().get(workspace)
    if not isinstance(entry, dict):
        return None
    try:
        return StoredSession(**{k: entry[k] for k in StoredSession.__dataclass_fields__})
    except KeyError:
        return None


def save_session(session: StoredSession) -> None:
    data = _read_store()
    data[session.workspace] = asdict(session)
    _write_store(data)


def delete_session(workspace: str) -> bool:
    data = _read_store()
    if workspace not in data:
        return False
    del data[workspace]
    _write_store(data)
    return True


def list_sessions() -> list[StoredSession]:
    out = []
    for slug in _read_store():
        s = load_session(slug)
        if s is not None:
            out.append(s)
    return out


def _sign_in_error(location: str) -> str | None:
    """The error_message Plane put in the sign-in redirect, if any."""
    params = parse_qs(urlparse(location).query)
    if "error_code" in params or "error_message" in params:
        return (params.get("error_message") or params.get("error_code") or ["unknown"])[0]
    return None


def login(base_url: str, workspace: str, email: str, password: str) -> StoredSession:
    """Sign in like the web app and return the session (not yet saved).

    ``POST /auth/sign-in/`` is a Django form view behind CSRF: it needs the
    csrftoken cookie, the same token as ``csrfmiddlewaretoken``, and a Referer
    on the instance's origin. It answers with a redirect; a failure carries
    ``error_code``/``error_message`` in the redirect's query string.
    """
    import requests

    base_url = base_url.rstrip("/")
    http = requests.Session()
    http.headers["User-Agent"] = "planecli"
    resp = http.get(f"{base_url}/auth/get-csrf-token/", timeout=_TIMEOUT)
    if resp.status_code != 200:
        raise APIError("could not get a CSRF token from the instance.", resp.status_code)
    csrf = resp.json().get("csrf_token") or http.cookies.get("csrftoken")
    if not csrf:
        raise APIError("the instance did not return a CSRF token.")

    resp = http.post(
        f"{base_url}/auth/sign-in/",
        data={"email": email, "password": password, "csrfmiddlewaretoken": csrf},
        headers={"Referer": f"{base_url}/", "Origin": base_url},
        allow_redirects=False,
        timeout=_TIMEOUT,
    )
    if resp.status_code not in (301, 302, 303):
        raise APIError("sign-in did not answer with a redirect.", resp.status_code)
    error = _sign_in_error(resp.headers.get("Location", ""))
    if error:
        raise PlaneCLIError(
            f"Sign-in failed: {error}.",
            exit_code=2,
            hint="Check the email and password. SSO-only accounts cannot use password login.",
        )

    cookies = {c.name: c.value for c in http.cookies if c.name != "csrftoken"}
    name = DEFAULT_COOKIE_NAME if DEFAULT_COOKIE_NAME in cookies else next(iter(cookies), None)
    if name is None:
        raise APIError("sign-in succeeded but set no session cookie.")

    session = StoredSession(
        workspace=workspace,
        base_url=base_url,
        cookie_name=name,
        cookie_value=cookies[name],
        email=email,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    # Prove the cookie works before keeping it.
    SessionClient(session).get("/api/users/me/")
    return session


def sign_out(session: StoredSession) -> None:
    """Best-effort server-side sign-out, so the cookie stops working everywhere."""
    import requests

    http = requests.Session()
    http.headers["User-Agent"] = "planecli"
    http.cookies.set(session.cookie_name, session.cookie_value)
    try:
        resp = http.get(f"{session.base_url}/auth/get-csrf-token/", timeout=_TIMEOUT)
        csrf = resp.json().get("csrf_token") if resp.ok else None
        if csrf:
            http.post(
                f"{session.base_url}/auth/sign-out/",
                data={"csrfmiddlewaretoken": csrf},
                headers={"Referer": f"{session.base_url}/", "Origin": session.base_url},
                allow_redirects=False,
                timeout=_TIMEOUT,
            )
    except (requests.RequestException, ValueError):
        pass


class SessionClient:
    """Minimal client for Plane's internal API, authenticated by the session cookie.

    Session-authenticated REST views skip CSRF (Plane's BaseSessionAuthentication),
    so the cookie alone is enough. A 401 means the session is gone.
    """

    def __init__(self, session: StoredSession) -> None:
        import requests

        self.session = session
        self.base_url = session.base_url
        self._http = requests.Session()
        self._http.headers["User-Agent"] = "planecli"
        self._http.cookies.set(session.cookie_name, session.cookie_value)

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        resp = self._http.request(method, f"{self.base_url}{path}", timeout=_TIMEOUT, **kwargs)
        if resp.status_code == 401:
            raise SessionExpiredError(self.session.workspace, self.base_url)
        if resp.status_code >= 400:
            raise APIError(_error_text(resp), status_code=resp.status_code)
        return resp

    def get(self, path: str, **kwargs: Any) -> Any:
        resp = self.request("GET", path, **kwargs)
        return resp.json() if resp.content else None

    def get_bytes(self, path: str) -> bytes:
        return self.request("GET", path).content

    def post(self, path: str, payload: dict | None = None) -> Any:
        resp = self.request("POST", path, json=payload or {})
        return resp.json() if resp.content else None

    def patch(self, path: str, payload: dict) -> Any:
        resp = self.request("PATCH", path, json=payload)
        return resp.json() if resp.content else None

    def delete(self, path: str) -> None:
        self.request("DELETE", path)


def _error_text(resp: Any) -> str:
    """A short, cookie-free description of an error response."""
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200] or resp.reason
    if isinstance(body, dict):
        for key in ("error", "error_message", "detail", "message"):
            if body.get(key):
                return str(body[key])
    return json.dumps(body)[:200]
