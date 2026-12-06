"""Browser-session login, used for Pages where the API token cannot reach them (ADR-0010)."""

from __future__ import annotations

from typing import Annotated

import cyclopts
from cyclopts import Parameter
from rich.markup import escape

from planecli.formatters import output

session_app = cyclopts.App(
    name=["session", "sessions"],
    help="Log in with email and password for Pages the API token cannot reach.",
)

SESSION_COLUMNS = [
    ("workspace", "Workspace"),
    ("base_url", "Base URL"),
    ("email", "Email"),
    ("created_at", "Logged in"),
    ("valid", "Valid"),
]


def _target(base_url: str | None) -> tuple[str, str]:
    """The selected workspace slug and the base URL to log in to."""
    from planecli.config import resolve_workspace_target
    from planecli.exceptions import ValidationError

    slug, configured_url = resolve_workspace_target()
    if not slug:
        raise ValidationError(
            "No workspace selected.", hint="Pass --workspace/-w SLUG before the command."
        )
    url = base_url or configured_url
    if not url:
        raise ValidationError(
            f"No base URL known for workspace '{slug}'.",
            hint="Pass --base-url https://your-plane-host.",
        )
    return slug, url.rstrip("/")


@session_app.command
def login(
    *,
    base_url: str | None = None,
    email: Annotated[str | None, Parameter(alias="-e")] = None,
) -> None:
    """Log in with email and password and store the session cookie for the workspace.

    Select the workspace with the global --workspace/-w flag. The password is
    always prompted, never taken from flags or the environment, and never
    stored: only the session cookie is kept, in ~/.plane_sessions (mode 0600).
    No API key is needed.

    Parameters
    ----------
    base_url
        Plane instance URL, e.g. https://plane.example.com. Defaults to the
        base URL configured for the workspace.
    email
        Account email. Prompted when omitted.
    """
    import getpass

    from planecli.exceptions import ValidationError
    from planecli.formatters import console
    from planecli.session import SESSION_FILE, save_session
    from planecli.session import login as do_login

    slug, url = _target(base_url)
    # Prompt on the controlling terminal, not stdin: getpass would otherwise
    # fall back to an echoing read when stdin is not a terminal.
    # Opened the way getpass does: open(..., "r+") fails on a terminal because
    # a tty is not seekable.
    import io
    import os

    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        tty = io.TextIOWrapper(io.FileIO(fd, "w+"), line_buffering=True)
    except OSError:
        raise ValidationError(
            "session login needs a terminal to prompt for the password.",
            hint="Run it in a terminal window, not through a pipe or a non-interactive shell.",
        )
    with tty:
        console.print(
            f"Logging in to [bold]{escape(str(url))}[/] for workspace [bold]{escape(str(slug))}[/]."
        )
        if not email:
            tty.write("Email: ")
            tty.flush()
            email = tty.readline().strip()
        password = getpass.getpass("Password: ", stream=tty)
    if not email or not password:
        raise ValidationError("Email and password are required.")
    try:
        session = do_login(url, slug, email, password)
    finally:
        del password
    save_session(session)
    console.print(
        f"[green]Logged in as {escape(str(session.email))}. Session saved to "
        f"{escape(str(SESSION_FILE))}.[/]"
    )


@session_app.command
def logout(*, all_: Annotated[bool, Parameter(name="--all")] = False) -> None:
    """Forget the stored session for the selected workspace (or every workspace).

    The session is signed out on the server first when it is still valid.

    Parameters
    ----------
    all_
        Forget every stored session.
    """
    from planecli.config import resolve_workspace_target
    from planecli.exceptions import ValidationError
    from planecli.formatters import console
    from planecli.session import delete_session, list_sessions, load_session, sign_out

    if all_:
        targets = list_sessions()
    else:
        slug, _ = resolve_workspace_target()
        if not slug:
            raise ValidationError("No workspace selected.", hint="Pass --workspace/-w SLUG.")
        stored = load_session(slug)
        if stored is None:
            console.print(f"No session stored for workspace '{escape(str(slug))}'.")
            return
        targets = [stored]
    for stored in targets:
        sign_out(stored)
        delete_session(stored.workspace)
        console.print(f"[green]Logged out of workspace '{escape(str(stored.workspace))}'.[/]")


@session_app.command
def status(*, check: bool = False, json: bool = False) -> None:
    """List stored sessions (never the cookie).

    Parameters
    ----------
    check
        Ask each instance whether the session is still valid.
    """
    from planecli.session import SessionClient, SessionExpiredError, list_sessions

    rows = []
    for s in list_sessions():
        valid: bool | None = None
        if check:
            try:
                SessionClient(s).get("/api/users/me/")
                valid = True
            except SessionExpiredError:
                valid = False
        rows.append(
            {
                "workspace": s.workspace,
                "base_url": s.base_url,
                "email": s.email,
                "created_at": s.created_at,
                "valid": valid,
            }
        )
    output(rows, SESSION_COLUMNS, title="Sessions", as_json=json)
