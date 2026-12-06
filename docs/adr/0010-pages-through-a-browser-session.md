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

Chosen option: **B, with A as its fallback**. A shipped first; it writes what the live
server writes, but a page open in someone's editor kept its in-memory document and the
next edit saved over the CLI's write. B closes that: the CLI joins the page's
collaboration session as one more editor, so open editors receive the change live and
the live server saves it with their edits. A remains for when the live server cannot be
reached. C depends on a fallback path and loses to any open editor just the same. D
leaves the feature broken.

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
- **The document.** Body and title both live in the page's Yjs document: the
  `default` fragment (body) and the `title` fragment (one level-1 heading; the live
  server copies it to `page.name`). A title changed only through `PATCH .../pages/<id>/`
  would leave the editor showing the old one, so titles are written in Yjs too.
- **Writes (B).** The body is converted by `/live/convert-document/` (variant
  `document`). `api/live_doc.py` connects to `wss://<host>/live/collaboration` with
  `documentType=project_page`, `projectId`, `workspaceSlug`, authenticates with the token
  `{"id": <user id>, "cookie": "<name>=<value>"}` (what the web app sends), syncs, then
  replaces the `default` and/or `title` fragments in one Yjs transaction and sends that
  as an update (Hocuspocus 2.15 wire format, documented in the module). It requires the
  `read-write` scope and a positive SyncStatus ack for every step-2 and update it sent.
  The name is also PATCHed so the new title shows at once. Create posts the title only
  (the create view stores `description_binary` without base64-decoding it), then
  writes the body like an edit.
- **Fallback (A).** If the websocket or its handshake fails before the change is sent,
  the same transformation is applied to the stored document, which is PATCHed to
  `.../description/` with the HTML and JSON; a warning says an open editor could
  overwrite it. A page never opened in the editor has no stored document; the body is
  then rebuilt from its HTML so a title-only write does not blank it.
- **Verification (ADR-0007).** After a live write the CLI polls
  `GET .../description/` until the saved document holds the acknowledged body and title
  (compared as trees, not bytes, since the server re-encodes), for up to 30 s: the live
  server saves at once when the CLI is the only client, and after its 10 s debounce
  when editors are connected. After a fallback write it compares the stored bytes with
  what it sent; after a title change it compares the name; after archiving it checks
  `archived_at`. A mismatch raises `APIError` (exit 4).
- **Refusals.** A locked or archived page is refused before any write (the live server
  would accept the update in memory and then fail to save it).
- **Reads** use `?track_visit=false` so the CLI does not fill the user's recent list.
- **Scope.** Session mode reaches project pages only; workspace pages stay token-only.

## Confirmation

`planecli/session.py` (store, login, `SessionClient`), `planecli/api/pages.py`
(`TokenPages`, `SessionPages`, `get_pages_backend`, `resolve_page`),
`planecli/api/live_doc.py` (collaboration client) and `commands/session_cmd.py`.
`tests/test_live_doc.py` covers the wire format, the fragment replacement, the merge
into a concurrent editor's document, read-only and negative acks against a fake server. `tests/test_session.py` covers the 0600 store, the login form,
the error redirect and the expiry hint; `tests/test_commands/test_documents.py` covers
the live write, the unsaved-change timeout, the fallback payload, locked pages and
backend selection. On a Plane 1.4.2 instance a second client held the page open during
`doc update`: it received the change live, its own later edit was saved on top, and
the saved document held both.

## Consequences

**Positive:**
- Pages work on instances whose public API does not serve them, with no API key.
- What the CLI writes is what the editor shows: the binary comes from Plane's converter.
- The password is never stored, logged or passed through argv.

**Negative:**
- With an editor open, a write takes 10–15 s (the live server's save debounce).
- Two new dependencies, `pycrdt` (Yjs) and `websockets`, and a hand-written client for
  the Hocuspocus 2.x wire format, which a Plane upgrade to Hocuspocus 3 would break
  (the fallback still works then, without the open-editor guarantee).
- The session path depends on internal, unversioned endpoints (`/auth/sign-in/`, the
  `/api/` pages views, `/live/convert-document/`) and may break on a Plane upgrade.
- Password login does not work for SSO-only accounts.
- Session calls bypass the SDK retry wrapper and the cache.

**Neutral:**
- `doc` commands now take Markdown through a CommonMark parser (headings, lists, tables)
  instead of the paragraph-only converter used for comments, on both transports.
