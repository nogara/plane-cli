---
status: accepted
date: 2026-12-06
decision-makers: PlaneCLI maintainers
---

# ADR-0011: Link work item identifiers in document content

## Context and Problem Statement

Pages often cite work items as `ABC-123`. Plane Community 1.4.2 has no work item embed
in Pages (a commercial feature; the sanitizer strips `issue-embed-component`), and its
mentions are for users only. A reader had to copy the identifier and search for it.

## Considered Options

- **A. Plain links, checking only the project prefix** — turn `ABC-123` into a link to
  `<web>/<workspace>/browse/ABC-123/` when `ABC` is a project of the workspace.
- **B. Plain links, checking that each work item exists** — as A, plus a lookup of the
  numbers.
- **C. Write nothing** — leave linking to the author.

## Decision Outcome

Chosen option: **A**. It costs at most one project list request per write. B needs a
request per identifier, or a paginated work item list per cited project.

- Only Markdown content is linked, by default; `--no-autolink` turns it off and `--html`
  content is passed through untouched.
- Bare `http(s)` URLs are linked too, in documents as in work item descriptions and
  comments. In documents `--no-autolink` turns off both kinds of link, so one flag gives a
  conversion that adds no link. Descriptions and comments have no such flag.
- Linking happens on the markdown-it tokens (`utils/markdown_html.py`). Code spans and
  blocks, links, images and raw HTML are never rewritten, and no identifier inside a URL
  is linked on its own.
- Identifiers match in upper case only, so `UTF-8` and `ISO-9001` stay text unless a
  project has that prefix.
- The project list is requested only when the content has a candidate. The token
  transport reads the cached list (ADR-0004); the session transport asks the web API,
  reusing the list that resolved `--project`.

## Consequences

**Positive:**
- Identifiers in a page are clickable in any Plane edition.

**Negative:**
- A number that does not exist (`ABC-999999`) is linked too and leads to a not-found page.
- A project created in the last 5 minutes may be missing from the token mode's cached list
  (`--no-cache` refreshes it).
