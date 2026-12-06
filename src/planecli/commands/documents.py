"""Document / page commands.

Pages go through one of two transports (see ``planecli.api.pages`` and
ADR-0010): the API token, or a browser session stored by
``planecli session login`` for the selected workspace.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Literal

import cyclopts
from cyclopts import Parameter

from planecli.api.pages import get_pages_backend, resolve_page
from planecli.formatters import output, output_single

doc_app = cyclopts.App(
    name=["document", "documents", "doc", "docs"],
    help="Manage project documents / pages.",
)

BodyFormat = Literal["markdown", "html"]

DOC_COLUMNS = [
    ("id", "ID"),
    ("name", "Title"),
    ("created_at", "Created"),
    ("updated_at", "Updated"),
]


def _doc_fields(fmt: BodyFormat = "markdown") -> list[tuple[str, str]]:
    return [
        ("id", "UUID"),
        ("name", "Title"),
        ("description_markdown" if fmt == "markdown" else "description_html", "Content"),
        ("created_at", "Created"),
        ("updated_at", "Updated"),
    ]


DOC_FIELDS = _doc_fields()


def _enrich_doc(data: dict) -> dict:
    """Add description_markdown and the plain-text content_text to a document dict."""
    import re

    from planecli.utils.html_markdown import html_to_markdown

    data = {**data}
    desc_html = data.get("description_html") or ""
    data["content_text"] = re.sub(r"<[^>]+>", "", desc_html).strip() if desc_html else ""
    data["description_markdown"] = html_to_markdown(desc_html) if desc_html else ""
    return data


def _read_body(content: str | None, file: str | None, html: bool) -> str | None:
    """The new body as HTML, from --content or --file (- for stdin), or None."""
    from planecli.exceptions import ValidationError
    from planecli.utils.markdown_html import markdown_to_html

    if content is not None and file is not None:
        raise ValidationError("Pass --content or --file, not both.")
    if file is not None:
        try:
            text = sys.stdin.read() if file == "-" else Path(file).read_text()
        except OSError as e:
            raise ValidationError(f"Cannot read {file}: {e.strerror}.")
    elif content is not None:
        text = content
    else:
        return None
    if html:
        return text.strip() or "<p></p>"
    return markdown_to_html(text)


async def _project_id(backend, project: str | None) -> str | None:
    if project is None:
        return None
    return (await backend.resolve_project(project))["id"]


@doc_app.command(name="list", alias="ls")
async def list_(
    *,
    project: Annotated[str | None, Parameter(alias="-p")] = None,
    json: bool = False,
) -> None:
    """List a project's documents.

    Parameters
    ----------
    project
        Project name, identifier, or UUID.
    """
    from planecli.exceptions import ValidationError

    if project is None:
        raise ValidationError(
            "Project is required for listing documents.",
            hint="Use --project <name-or-id> to specify the project.",
        )
    backend = get_pages_backend()
    pages = await backend.list_pages(await _project_id(backend, project))
    output(pages, DOC_COLUMNS, title="Documents", as_json=json)


@doc_app.command(alias="read")
async def show(
    document: str,
    *,
    project: Annotated[str | None, Parameter(alias="-p")] = None,
    format: BodyFormat = "markdown",
    json: bool = False,
) -> None:
    """Show a document.

    Parameters
    ----------
    document
        Document UUID or title.
    project
        Project name/ID (required for project-level pages).
    format
        How the table shows the content: markdown (default) or the raw editor
        html. JSON always carries description_html and description_markdown.
    """
    backend = get_pages_backend()
    page = await resolve_page(backend, await _project_id(backend, project), document)
    output_single(_enrich_doc(page), _doc_fields(format), title="Document Details", as_json=json)


@doc_app.command
async def export(
    document: str,
    *,
    output_path: Annotated[str, Parameter(name=["--output", "-o"])],
    project: Annotated[str | None, Parameter(alias="-p")] = None,
    format: BodyFormat = "markdown",
    force: bool = False,
) -> None:
    """Export a document's content to a file as Markdown or raw HTML.

    Parameters
    ----------
    document
        Document UUID or title.
    output_path
        File to write; - writes to stdout.
    project
        Project name/ID (required for project-level pages).
    format
        markdown (default) or html, the editor HTML exactly as stored.
    force
        Overwrite the output file if it exists.
    """
    from planecli.exceptions import ValidationError
    from planecli.formatters import console

    backend = get_pages_backend()
    page = _enrich_doc(await resolve_page(backend, await _project_id(backend, project), document))
    body = page["description_markdown"] if format == "markdown" else page["description_html"]
    body = (body or "").rstrip("\n") + "\n"
    if output_path == "-":
        sys.stdout.write(body)
        return
    target = Path(output_path)
    if target.exists() and not force:
        raise ValidationError(f"{target} exists.", hint="Pass --force to overwrite it.")
    target.write_text(body)
    console.print(f"[green]Exported '{page.get('name')}' to {target} ({format}).[/]")


@doc_app.command(alias="new")
async def create(
    *,
    title: str,
    content: Annotated[str | None, Parameter(alias="-c")] = None,
    file: Annotated[str | None, Parameter(alias="-f")] = None,
    html: bool = False,
    project: Annotated[str | None, Parameter(alias="-p")] = None,
    json: bool = False,
) -> None:
    """Create a new document.

    Parameters
    ----------
    title
        Document title.
    content
        Document content, Markdown (converted to HTML).
    file
        Read the content from this file instead; - reads stdin.
    html
        The content is the editor HTML itself, not Markdown.
    project
        Project to create the document in. Without it the token mode creates
        a workspace page.
    """
    body = _read_body(content, file, html)
    backend = get_pages_backend()
    page = await backend.create_page(await _project_id(backend, project), title, body)
    output_single(_enrich_doc(page), DOC_FIELDS, title="Document Created", as_json=json)


@doc_app.command
async def update(
    document: str,
    *,
    title: str | None = None,
    content: Annotated[str | None, Parameter(alias="-c")] = None,
    file: Annotated[str | None, Parameter(alias="-f")] = None,
    html: bool = False,
    project: Annotated[str | None, Parameter(alias="-p")] = None,
    json: bool = False,
) -> None:
    """Update a document's title and/or content (the content is replaced).

    Parameters
    ----------
    document
        Document UUID or title.
    title
        New document title.
    content
        New content, Markdown (converted to HTML).
    file
        Read the new content from this file instead; - reads stdin.
    html
        The content is the editor HTML itself, not Markdown.
    project
        Project name/ID (required for project-level pages).
    """
    from planecli.exceptions import ValidationError

    body = _read_body(content, file, html)
    if title is None and body is None:
        raise ValidationError("Nothing to update.", hint="Pass --title, --content or --file.")
    backend = get_pages_backend()
    project_id = await _project_id(backend, project)
    page = await resolve_page(backend, project_id, document)
    updated = await backend.update_page(project_id, page["id"], title, body)
    output_single(_enrich_doc(updated), DOC_FIELDS, title="Document Updated", as_json=json)


@doc_app.command
async def delete(
    document: str,
    *,
    project: Annotated[str | None, Parameter(alias="-p")] = None,
) -> None:
    """Delete a document: archive it, then delete it permanently.

    Plane deletes only archived pages, so this archives first and verifies the
    archive took before deleting. Archiving needs the page owner or a project
    admin. Not prompted (ADR-0008), so the document must be named precisely: a
    partial or approximate title deletes nothing and lists the candidates.

    Parameters
    ----------
    document
        Document UUID, or the whole title of exactly one document (case and
        surrounding spaces are ignored).
    project
        Project name/ID (required for project-level pages).
    """
    from planecli.formatters import console

    backend = get_pages_backend()
    project_id = await _project_id(backend, project)
    page = await resolve_page(backend, project_id, document, exact=True)
    await backend.delete_page(project_id, page["id"])
    console.print(f"[green]Document {page['id']} ('{page.get('name')}') deleted.[/]")
