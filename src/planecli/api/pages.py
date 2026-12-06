"""Pages (documents) through one of two transports: the API token or a browser session.

The token transport uses ``/api/v1/`` (public API, ``X-Api-Key``). Some
instances answer 404 there for every page, so the session transport uses the
web app's internal API (``/api/workspaces/...``) with a session cookie from
``planecli session login`` and writes page bodies the way Plane's live
(collaboration) server does. ``get_pages_backend`` picks one: a stored session
for the workspace wins, otherwise the token. See ADR-0010.

Every method returns plain dicts and raises PlaneCLIError subclasses.
"""

from __future__ import annotations

import asyncio
import base64
import time
from datetime import date
from typing import Any, Protocol

from planecli.exceptions import (
    APIError,
    PlaneCLIError,
    ResourceNotFoundError,
    ValidationError,
)
from planecli.utils.fuzzy import find_best_match, find_matches


def _is_uuid(value: str) -> bool:
    from planecli.utils.resolve import _is_uuid as is_uuid

    return is_uuid(value)


class PagesBackend(Protocol):
    workspace: str
    mode: str
    base_url: str  # of the web app, for links in page content

    async def project_identifiers(self) -> set[str]: ...
    async def resolve_project(self, query: str) -> dict[str, Any]: ...
    async def list_pages(self, project_id: str) -> list[dict[str, Any]]: ...
    async def get_page(self, project_id: str | None, page_id: str) -> dict[str, Any]: ...
    async def create_page(
        self, project_id: str | None, name: str, html: str | None
    ) -> dict[str, Any]: ...
    async def update_page(
        self, project_id: str | None, page_id: str, name: str | None, html: str | None
    ) -> dict[str, Any]: ...
    async def delete_page(self, project_id: str | None, page_id: str) -> None: ...


async def resolve_page(
    backend: PagesBackend, project_id: str | None, query: str, *, exact: bool = False
) -> dict[str, Any]:
    """A page by UUID, or by title (exact, case-insensitive, then partial, then fuzzy).

    With ``exact``, for destructive commands, only a UUID or a title that fits
    exactly one page resolves; anything looser raises and lists the candidates.
    """
    if _is_uuid(query):
        return await backend.get_page(project_id, query)
    needle = query.strip().lower()
    # A blank title would exactly match an untitled page.
    if exact and not needle:
        raise ValidationError("The document title is blank.", hint="Pass the document UUID.")
    pages = await backend.list_pages(project_id)
    same_title = [p for p in pages if (p.get("name") or "").strip().lower() == needle]
    if len(same_title) == 1:
        return await backend.get_page(project_id, same_title[0]["id"])
    if exact:
        raise _not_exact(query, same_title, pages)
    if len(same_title) > 1:
        ids = ", ".join(p["id"] for p in same_title)
        raise PlaneCLIError(
            f"Several documents are titled '{query}': {ids}.",
            exit_code=5,
            hint="Pass the document UUID instead of its title.",
        )
    # Page titles are long ("ARC · Radar de Contas · ABM ... (v2.3)"), which
    # token_sort_ratio scores low against a short query: a part of the title
    # that fits only one page wins before fuzzy matching.
    partial = _partial_matches(needle, pages)
    if len(partial) == 1:
        return await backend.get_page(project_id, partial[0]["id"])
    match = find_best_match(query, pages, key=lambda p: p.get("name") or "")
    if match:
        return await backend.get_page(project_id, match.item["id"])
    suggestions = find_matches(query, pages, key=lambda p: p.get("name") or "", threshold=30)
    if suggestions:
        names = ", ".join(f'"{m.matched_value}"' for m in suggestions[:3])
        raise ResourceNotFoundError("Document", f"{query} (did you mean: {names}?)")
    raise ResourceNotFoundError("Document", query)


def _partial_matches(needle: str, pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [p for p in pages if needle and needle in (p.get("name") or "").lower()]


def _not_exact(
    query: str, same_title: list[dict[str, Any]], pages: list[dict[str, Any]]
) -> PlaneCLIError:
    """Why ``query`` does not name exactly one page, listing the pages it could mean."""
    from rich.markup import escape

    candidates = same_title
    if not candidates:
        fuzzy = find_matches(query, pages, key=lambda p: p.get("name") or "")
        found = _partial_matches(query.strip().lower(), pages) + [m.item for m in fuzzy]
        candidates = list({p["id"]: p for p in found}.values())
    if not candidates:
        return ResourceNotFoundError("Document", query)
    # The error is printed as Rich markup, which would swallow "[draft]" in a title.
    listed = "".join(f'\n  "{escape(p.get("name") or "")}" ({p["id"]})' for p in candidates)
    problem = "Several documents are titled" if same_title else "No document is titled exactly"
    return ValidationError(
        f"{problem} '{escape(query)}'. Candidates:{listed}",
        hint="Pass the document UUID.",
    )


def get_pages_backend() -> PagesBackend:
    """The session backend when a session is stored for the selected workspace, else the token."""
    from planecli.config import resolve_workspace_target
    from planecli.session import load_session

    slug, _ = resolve_workspace_target()
    if slug:
        stored = load_session(slug)
        if stored is not None:
            return SessionPages(stored)
    return TokenPages()


# ---------------------------------------------------------------- token (/api/v1/)


class TokenPages:
    """Pages through the public API with the API token.

    NOTE: direct HTTP, not the SDK — the SDK's Pages support is incomplete
    (ADR-0003). Calls still run in a worker thread.
    """

    mode = "token"

    def __init__(self) -> None:
        from planecli.api.client import get_config

        self.config = get_config()
        self.workspace = self.config.workspace
        # Plane's cloud serves the API and the web app on different hosts.
        base_url = self.config.base_url
        self.base_url = "https://app.plane.so" if base_url == "https://api.plane.so" else base_url

    async def project_identifiers(self) -> set[str]:
        from plane.errors import PlaneError

        from planecli.api.client import handle_api_error
        from planecli.cache import cached_list_projects

        try:
            projects = await cached_list_projects(self.workspace)
        except PlaneError as e:
            raise handle_api_error(e)
        return {p["identifier"] for p in projects if p.get("identifier")}

    def _url(self, project_id: str | None, page_id: str | None = None) -> str:
        """Project page URL, or a workspace page URL when project_id is None."""
        base = f"{self.config.base_url}/api/v1/workspaces/{self.workspace}"
        url = f"{base}/projects/{project_id}/pages/" if project_id else f"{base}/pages/"
        return f"{url}{page_id}/" if page_id else url

    async def _call(self, method: str, url: str, payload: dict | None = None) -> Any:
        import requests

        headers = {"X-Api-Key": self.config.api_key, "Content-Type": "application/json"}
        resp = await asyncio.to_thread(
            requests.request, method, url, headers=headers, json=payload, timeout=30
        )
        if resp.status_code == 404 and "/pages/" in url:
            raise PlaneCLIError(
                "The API token cannot reach Pages on this instance (HTTP 404).",
                exit_code=3,
                hint=(
                    "Some Plane instances serve Pages only to a browser session. Run "
                    f"'planecli session login -w {self.workspace}' and retry."
                ),
            )
        if resp.status_code == 401:
            from planecli.exceptions import AuthenticationError

            raise AuthenticationError()
        if resp.status_code >= 400:
            raise APIError(resp.text[:200], status_code=resp.status_code)
        return resp.json() if resp.content else None

    async def resolve_project(self, query: str) -> dict[str, Any]:
        from plane.errors import PlaneError

        from planecli.api.client import get_client, handle_api_error
        from planecli.utils.resolve import resolve_project_async

        try:
            return await resolve_project_async(query, get_client(), self.workspace)
        except PlaneError as e:
            raise handle_api_error(e)

    max_list_requests = 100

    async def list_pages(self, project_id: str) -> list[dict[str, Any]]:
        return await self._list_all(self._url(project_id))

    async def _list_all(self, url: str) -> list[dict[str, Any]]:
        """Every result behind ``url``, following Plane's cursor pagination.

        Raises rather than return a partial list, which title lookup would trust.
        """
        from urllib.parse import urlencode

        results: list[dict[str, Any]] = []
        params: dict[str, Any] = {"per_page": 100}
        for _ in range(self.max_list_requests):
            data = await self._call("GET", f"{url}?{urlencode(params)}")
            if isinstance(data, list):
                return results + data
            data = data or {}
            results.extend(data.get("results") or [])
            cursor = data.get("next_cursor")
            if data.get("next_page_results") is not True or not isinstance(cursor, str):
                return results
            params["cursor"] = cursor
        raise APIError(
            f"the page list did not end after {self.max_list_requests} requests, "
            "so it was not used."
        )

    async def get_page(self, project_id: str | None, page_id: str) -> dict[str, Any]:
        return await self._call("GET", self._url(project_id, page_id))

    async def create_page(
        self, project_id: str | None, name: str, html: str | None
    ) -> dict[str, Any]:
        payload = {"name": name, "description_html": html or "<p></p>"}
        return await self._call("POST", self._url(project_id), payload)

    async def update_page(
        self, project_id: str | None, page_id: str, name: str | None, html: str | None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if name is not None:
            payload["name"] = name
        if html is not None:
            payload["description_html"] = html
        return await self._call("PATCH", self._url(project_id, page_id), payload)

    async def delete_page(self, project_id: str | None, page_id: str) -> None:
        # The API deletes only archived pages and ignores unknown fields on the
        # archive request, so verify archived_at came back set (ADR-0007).
        url = self._url(project_id, page_id)
        today = date.today().isoformat()
        data = await self._call("PATCH", url, {"archived_at": today})
        if (data or {}).get("archived_at") != today:
            raise APIError(
                "the document was not archived, so it was not deleted. "
                "Archiving may require a higher project role."
            )
        await self._call("DELETE", url)


# ---------------------------------------------------------------- session (/api/)


class SessionPages:
    """Pages through the web app's internal API with a stored session cookie.

    A page's body and title live in a Yjs document (``description_binary``, with
    ``default`` and ``title`` fragments) that Plane's live server holds in memory
    while anyone has the page open, and saves itself. Writes therefore join the
    page's collaboration session like another editor (``live_doc.write_page``):
    open editors see the change at once and the live server saves it. The body's
    Yjs form comes from the instance's own converter (``/live/convert-document/``).
    When the live server cannot be reached, the same change is applied to the
    stored document and written through ``PATCH .../description/`` instead.
    Either way the saved document is read back and compared (ADR-0007).
    """

    mode = "session"
    convert_path = "/live/convert-document/"

    persist_timeout = 30.0

    def __init__(self, stored: Any) -> None:
        from planecli.session import SessionClient

        self.client = SessionClient(stored)
        self.stored = stored
        self.workspace = stored.workspace
        self.base_url = stored.base_url
        self._user_id: str | None = None
        self._projects: list[dict[str, Any]] | None = None

    async def _list_projects(self) -> list[dict[str, Any]]:
        """The workspace's projects, requested once per command."""
        if self._projects is None:
            path = f"/api/workspaces/{self.workspace}/projects/"
            self._projects = await self._run(self.client.get, path) or []
        return self._projects

    async def project_identifiers(self) -> set[str]:
        return {p["identifier"] for p in await self._list_projects() if p.get("identifier")}

    def _pages(self, project_id: str | None, page_id: str | None = None) -> str:
        if not project_id:
            from planecli.exceptions import ValidationError

            raise ValidationError(
                "Session mode reaches project pages only.",
                hint="Pass --project/-p PROJECT.",
            )
        path = f"/api/workspaces/{self.workspace}/projects/{project_id}/pages/"
        return f"{path}{page_id}/" if page_id else path

    async def _run(self, fn: Any, *args: Any) -> Any:
        return await asyncio.to_thread(fn, *args)

    async def resolve_project(self, query: str) -> dict[str, Any]:
        base = f"/api/workspaces/{self.workspace}/projects/"
        if _is_uuid(query):
            try:
                return await self._run(self.client.get, f"{base}{query}/")
            except APIError as e:
                if e.status_code == 404:
                    raise ResourceNotFoundError("Project", query)
                raise
        projects = await self._list_projects()
        for p in projects:
            if (p.get("identifier") or "").upper() == query.upper():
                return p
        match = find_best_match(query, projects, key=lambda p: p.get("name") or "")
        if match:
            return match.item
        raise ResourceNotFoundError("Project", query)

    async def list_pages(self, project_id: str) -> list[dict[str, Any]]:
        data = await self._run(self.client.get, self._pages(project_id))
        return data if isinstance(data, list) else []

    async def get_page(self, project_id: str | None, page_id: str) -> dict[str, Any]:
        # track_visit=false: reading from the CLI should not show up in the
        # user's "recently visited" list.
        path = self._pages(project_id, page_id) + "?track_visit=false"
        try:
            return await self._run(self.client.get, path)
        except APIError as e:
            if e.status_code == 404:
                raise ResourceNotFoundError("Document", page_id)
            raise

    def _convert(self, html: str) -> dict[str, Any]:
        """Plane's own HTML -> Yjs/ProseMirror conversion, from the live server."""
        import requests

        resp = requests.post(
            f"{self.base_url}{self.convert_path}",
            json={"description_html": html, "variant": "document"},
            headers={"User-Agent": "planecli"},
            timeout=30,
        )
        if resp.status_code != 200:
            raise APIError(
                "the live server could not convert the content for the editor "
                f"({self.convert_path}).",
                status_code=resp.status_code,
            )
        data = resp.json()
        if not data.get("description_binary"):
            raise APIError("the live server returned no editor document for the content.")
        return data

    def _description(self, project_id: str | None, page_id: str) -> str:
        return self._pages(project_id, page_id) + "description/"

    async def _stored_doc(self, project_id: str | None, page_id: str) -> tuple[Any, bytes]:
        from pycrdt import Doc

        data = await self._run(self.client.get_bytes, self._description(project_id, page_id))
        doc = Doc()
        if data:
            doc.apply_update(data)
        return doc, data

    async def _write(
        self, project_id: str | None, page_id: str, name: str | None, html: str | None
    ) -> None:
        from planecli.api.live_doc import LiveServerUnavailable, write_page

        page = await self.get_page(project_id, page_id)
        if page.get("is_locked"):
            raise APIError("the document is locked; unlock it in Plane first.")
        if page.get("archived_at"):
            raise APIError("the document is archived; restore it in Plane first.")
        converted = await self._run(self._convert, html) if html is not None else None
        body = base64.b64decode(converted["description_binary"]) if converted else None

        if self._user_id is None:
            self._user_id = (await self._run(self.client.get, "/api/users/me/"))["id"]
        try:
            result = await asyncio.to_thread(
                write_page,
                base_url=self.base_url,
                workspace=self.workspace,
                project_id=project_id,
                page_id=page_id,
                user_id=self._user_id,
                cookie=f"{self.stored.cookie_name}={self.stored.cookie_value}",
                body_update=body,
                title=name,
            )
        except LiveServerUnavailable as e:
            from loguru import logger

            logger.warning(
                "Live server unreachable ({}); writing to the stored document instead. "
                "An editor open on this page right now could overwrite the change.",
                e,
            )
            await self._write_stored(project_id, page_id, page, name, html, converted, body)
            return
        if name is not None:
            # The live server copies the title fragment to the page name on its own;
            # setting it here too makes the new name visible at once.
            await self._run(self.client.patch, self._pages(project_id, page_id), {"name": name})
        await self._await_persisted(
            project_id,
            page_id,
            body=result.body if body is not None else None,
            title=result.title if name is not None else None,
        )

    async def _await_persisted(
        self, project_id: str | None, page_id: str, *, body: Any, title: Any
    ) -> None:
        """Wait until the saved document holds what the live server acknowledged."""
        from planecli.api.live_doc import fragment_tree

        deadline = time.monotonic() + self.persist_timeout
        while True:
            doc, _ = await self._stored_doc(project_id, page_id)
            if (body is None or fragment_tree(doc, "default") == body) and (
                title is None or fragment_tree(doc, "title") == title
            ):
                return
            if time.monotonic() >= deadline:
                raise APIError(
                    "the live server accepted the change but the saved document does not "
                    f"hold it after {self.persist_timeout:.0f}s. Someone may be editing the "
                    "page; check it in Plane."
                )
            await asyncio.sleep(1.0)

    async def _write_stored(
        self,
        project_id: str | None,
        page_id: str,
        page: dict[str, Any],
        name: str | None,
        html: str | None,
        converted: dict[str, Any] | None,
        body: bytes | None,
    ) -> None:
        """Fallback: apply the change to the stored Yjs document and PATCH it back."""
        from planecli.api.live_doc import replace_content

        doc, data = await self._stored_doc(project_id, page_id)
        if not data and body is None:
            # Never opened in the editor: no stored document yet. Build the body from
            # the HTML, or a title-only write would leave the editor an empty page.
            body = base64.b64decode(
                (await self._run(self._convert, page.get("description_html") or "<p></p>"))[
                    "description_binary"
                ]
            )
        replace_content(doc, body, name)
        state = doc.get_update()
        payload: dict[str, Any] = {"description_binary": base64.b64encode(state).decode()}
        if html is not None and converted is not None:
            payload["description_html"] = html
            payload["description_json"] = converted.get("description_json")
        try:
            await self._run(self.client.patch, self._description(project_id, page_id), payload)
        except APIError as e:
            if "PAGE_LOCKED" in e.message:
                raise APIError("the document is locked; unlock it in Plane first.")
            if "PAGE_ARCHIVED" in e.message:
                raise APIError("the document is archived; restore it in Plane first.")
            raise
        if name is not None:
            await self._run(self.client.patch, self._pages(project_id, page_id), {"name": name})
        stored = await self._run(self.client.get_bytes, self._description(project_id, page_id))
        if stored != state:
            raise APIError(
                "the document was not saved (the stored editor document differs). "
                "The page may be open and being edited in Plane right now."
            )

    async def create_page(
        self, project_id: str | None, name: str, html: str | None
    ) -> dict[str, Any]:
        # The create view stores description_binary without base64-decoding it,
        # so create with the title only and write the body like an edit.
        page = await self._run(
            self.client.post,
            self._pages(project_id),
            {"name": name, "description_html": "<p></p>"},
        )
        if html:
            await self._write(project_id, page["id"], None, html)
        return await self.get_page(project_id, page["id"])

    async def update_page(
        self, project_id: str | None, page_id: str, name: str | None, html: str | None
    ) -> dict[str, Any]:
        await self._write(project_id, page_id, name, html)
        page = await self.get_page(project_id, page_id)
        if name is not None and page.get("name") != name:
            raise APIError(
                f"the document title was not changed (still '{page.get('name')}'). "
                "Locked pages and pages owned by someone else may refuse edits."
            )
        return page

    async def delete_page(self, project_id: str | None, page_id: str) -> None:
        # Plane deletes only archived pages; archiving needs the owner or a project admin.
        path = self._pages(project_id, page_id)
        await self._run(self.client.post, path + "archive/")
        page = await self.get_page(project_id, page_id)
        if not page.get("archived_at"):
            raise APIError("the document was not archived, so it was not deleted.")
        await self._run(self.client.delete, path)
