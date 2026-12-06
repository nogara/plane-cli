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
from datetime import date
from typing import Any, Protocol

from planecli.exceptions import APIError, PlaneCLIError, ResourceNotFoundError
from planecli.utils.fuzzy import find_best_match, find_matches


def _is_uuid(value: str) -> bool:
    from planecli.utils.resolve import _is_uuid as is_uuid

    return is_uuid(value)


class PagesBackend(Protocol):
    workspace: str
    mode: str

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


async def resolve_page(backend: PagesBackend, project_id: str | None, query: str) -> dict[str, Any]:
    """A page by UUID, or by title (exact, case-insensitive, then fuzzy)."""
    if _is_uuid(query):
        return await backend.get_page(project_id, query)
    pages = await backend.list_pages(project_id)
    exact = [p for p in pages if (p.get("name") or "").strip().lower() == query.strip().lower()]
    if len(exact) == 1:
        return await backend.get_page(project_id, exact[0]["id"])
    if len(exact) > 1:
        ids = ", ".join(p["id"] for p in exact)
        raise PlaneCLIError(
            f"Several documents are titled '{query}': {ids}.",
            exit_code=5,
            hint="Pass the document UUID instead of its title.",
        )
    # Page titles are long ("ARC · Radar de Contas · ABM ... (v2.3)"), which
    # token_sort_ratio scores low against a short query: a part of the title
    # that fits only one page wins before fuzzy matching.
    needle = query.strip().lower()
    partial = [p for p in pages if needle and needle in (p.get("name") or "").lower()]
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

    async def list_pages(self, project_id: str) -> list[dict[str, Any]]:
        data = await self._call("GET", self._url(project_id))
        if isinstance(data, dict) and "results" in data:
            return data["results"]
        return data if isinstance(data, list) else []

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

    Page bodies live in two forms: ``description_binary`` (the Yjs document
    the collaborative editor loads) and ``description_html``. The web editor
    never PATCHes HTML: it syncs Yjs updates to the live server, which stores
    all three formats through ``PATCH .../pages/<id>/description/``. This
    backend writes that same payload, with the Yjs binary produced by the
    instance's own live server (``POST /live/convert-document/``), so the
    editor loads exactly what was written. A write to the HTML alone would be
    ignored by the editor, which prefers a non-empty binary.
    """

    mode = "session"
    convert_path = "/live/convert-document/"

    def __init__(self, stored: Any) -> None:
        from planecli.session import SessionClient

        self.client = SessionClient(stored)
        self.workspace = stored.workspace
        self.base_url = stored.base_url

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
        projects = await self._run(self.client.get, base) or []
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

    async def _write_body(self, project_id: str | None, page_id: str, html: str) -> None:
        converted = await self._run(self._convert, html)
        payload = {
            "description_binary": converted["description_binary"],
            "description_html": html,
            "description_json": converted.get("description_json"),
        }
        try:
            await self._run(
                self.client.patch, self._pages(project_id, page_id) + "description/", payload
            )
        except APIError as e:
            if "PAGE_LOCKED" in e.message:
                raise APIError("the document is locked; unlock it in Plane first.")
            if "PAGE_ARCHIVED" in e.message:
                raise APIError("the document is archived; restore it in Plane first.")
            raise
        # ADR-0007: the editor shows the binary, so prove the stored binary is ours.
        stored = await self._run(
            self.client.get_bytes, self._pages(project_id, page_id) + "description/"
        )
        if stored != base64.b64decode(converted["description_binary"]):
            raise APIError(
                "the document body was not saved (the stored editor document differs). "
                "The page may be open and being edited in Plane right now."
            )

    async def create_page(
        self, project_id: str | None, name: str, html: str | None
    ) -> dict[str, Any]:
        # The create view stores description_binary without base64-decoding it,
        # so create with the title only and write the body through /description/.
        page = await self._run(
            self.client.post,
            self._pages(project_id),
            {"name": name, "description_html": "<p></p>"},
        )
        if html:
            await self._write_body(project_id, page["id"], html)
        return await self.get_page(project_id, page["id"])

    async def update_page(
        self, project_id: str | None, page_id: str, name: str | None, html: str | None
    ) -> dict[str, Any]:
        if name is not None:
            await self._run(self.client.patch, self._pages(project_id, page_id), {"name": name})
        if html is not None:
            await self._write_body(project_id, page_id, html)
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
