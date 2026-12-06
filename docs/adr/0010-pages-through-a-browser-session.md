---
status: accepted
date: 2026-12-06
decision-makers: PlaneCLI maintainers
---

# ADR-0010: Pages through a browser session where the API token cannot reach them

## Context and Problem Statement

On some self-hosted Plane instances the public API does not serve Pages at all. On a
Plane Community 1.4.2 instance, with an API key that reads the project fine
(`GET /api/v1/workspaces/<ws>/projects/<P>/` = 200), every pages endpoint answers
`404 {"error": "Page not found."}`: the project list, the workspace list, and a page
known to exist. The web app's internal API (`/api/workspaces/<ws>/projects/<P>/pages/`)
does serve them, but it authenticates by session cookie and answers `401` to an API
key. `planecli doc` could not list, read or write a single page there.

Writing is harder than reading. A page body is stored three ways: `description_binary`
(the Yjs document the collaborative editor loads), `description_html` and
`description_json`. The editor never sends HTML: it syncs Yjs updates over a websocket
to Plane's live server, which saves all three through
`PATCH /api/workspaces/<ws>/projects/<P>/pages/<id>/description/`. The live server loads
the binary when a page is opened and falls back to converting the HTML only when the
binary is empty. A write to `description_html` alone is therefore invisible in the
editor, and the next editor save overwrites it.

## Considered Options

- **A. Session mode beside the token** — log in with email and password like the web
  app, keep only the session cookie, and send Pages through the internal API with it.
  Write page bodies through the `/description/` endpoint with a Yjs binary produced by
  the instance's own live server (`POST /live/convert-document/`).
- **B. Session mode writing over the collaboration websocket** — as A, but connect to
  the live server as a Yjs client and apply the change as an update to the live
  document.
- **C. Write HTML and clear the binary** — PATCH `description_html` with an empty
  binary, so the live server rebuilds the binary from HTML on the next open.
- **D. Token only** — document that Pages are unavailable on such instances.

## Decision Outcome

Chosen option: **A**, because it writes exactly what the live server writes, using
Plane's own converter, with plain HTTP and no Yjs implementation in the CLI. B is the
only option that is safe while someone has the page open, but it needs a Yjs/
Hocuspocus client and a ProseMirror tree diff in Python; it stays open as future work.
C depends on a fallback path and loses to any open editor just the same. D leaves the
feature broken.

The contract:

- **Selection.** `get_pages_backend()` uses the session when `~/.plane_sessions` holds an
  entry for the selected workspace slug, and the API token otherwise. There is no
  automatic fallback on a token 404; instead that 404 raises an error whose hint is the
  `planecli session login` command. A stored session is an explicit, visible choice
  (`planecli session status`), and one rule is easier to predict than a retry.
- **Login.** `planecli session login -w WS [--base-url URL]` reads the email and password
  from the controlling terminal (`/dev/tty`, getpass), never from argv or the
  environment, and refuses to run without a terminal rather than echo the password.
  It fetches `/auth/get-csrf-token/`, posts the Django sign-in form with
  `csrfmiddlewaretoken` and a same-origin `Referer`, and reads failure from the
  `error_code`/`error_message` in the redirect. It keeps only the session cookie (not
  the CSRF cookie, not the password), proves it with `GET /api/users/me/`, and writes
  `~/.plane_sessions` with mode 0600 from the first byte. A workspace not configured in
  `~/.plane_api` gets no default base URL, so the password never goes to the default
  instance by accident.
- **Secrets.** No command prints the cookie; `StoredSession.__repr__` omits it. Session
  requests need no CSRF token (Plane's `BaseSessionAuthentication` skips the check).
- **Expiry.** A `401` from the internal API raises `SessionExpiredError` (exit 2) with
  the exact `session login` command to re-run.
- **Writes.** A body goes to `/live/convert-document/` (variant `document`) and then
  `PATCH .../description/` with `description_binary`, `description_html` and
  `description_json`, the payload the live server's own store sends. Create posts the
  title only, because the create view stores `description_binary` without base64
  decoding it, then writes the body the same way. Titles go through `PATCH .../pages/<id>/`.
- **Verification (ADR-0007).** After a body write the CLI reads
  `GET .../description/` and compares the bytes with the binary it sent; after a title
  change it compares the name; after archiving it checks `archived_at`. A mismatch
  raises `APIError` (exit 4).
- **Reads** use `?track_visit=false` so the CLI does not fill the user's recent list.
- **Scope.** Session mode reaches project pages only; workspace pages stay token-only.

## Confirmation

`planecli/session.py` (store, login, `SessionClient`), `planecli/api/pages.py`
(`TokenPages`, `SessionPages`, `get_pages_backend`, `resolve_page`) and
`commands/session_cmd.py`. `tests/test_session.py` covers the 0600 store, the login form,
the error redirect and the expiry hint; `tests/test_commands/test_documents.py` covers
the write payload, the binary read-back mismatch, title verification and backend selection.

## Consequences

**Positive:**
- Pages work on instances whose public API does not serve them, with no API key.
- What the CLI writes is what the editor shows: the binary comes from Plane's converter.
- The password is never stored, logged or passed through argv.

**Negative:**
- A page open in someone's editor at write time keeps its in-memory document; their
  next edit saves it over the CLI's write. The read-back catches a race inside the call,
  not one minutes later. Option B would close this gap.
- The session path depends on internal, unversioned endpoints (`/auth/sign-in/`, the
  `/api/` pages views, `/live/convert-document/`) and may break on a Plane upgrade.
- Password login does not work for SSO-only accounts.
- Session calls bypass the SDK retry wrapper and the cache.

**Neutral:**
- `doc` commands now take Markdown through a CommonMark parser (headings, lists, tables)
  instead of the paragraph-only converter used for comments, on both transports.
