# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/)
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Removed
- **Breaking for `--json` consumers:** comments (`comment ls`, `comment create`/`update`, `wi show`) no longer carry `body_text` or `comment_stripped`, extra copies of the text (`body_text` also kept HTML entities encoded). Use `body_markdown`, or `comment_html` for the stored HTML

### Added
- `planecli link` (`ls`, `add`, `delete`) manages the URLs linked to a work item; `delete` takes the link id or the exact URL. `planecli relation` (`ls`, `add`, `remove`) manages relations between work items: `relation add ISSUE TYPE TARGET...` with types `blocking`, `blocked_by`, `duplicate`, `relates_to`, `start_before`, `start_after`, `finish_before`, `finish_after`, targets as identifiers (`ABC-123`) or UUIDs. Created links and relations are verified against the server. Self-hosted Plane up to v1.4.2 exposes no API endpoint for removing relations; `relation remove` then fails with a clear error
- `wi show` also fetches the work item's links and relations, in parallel with the comments. In `--json`, `links` and `relations` are lists, or `null` if that fetch fails (the command still exits 0); each relation carries `relation_type`, `issue_id`, `project_id`, `identifier` and `name`. `--no-links` / `--no-relations` skip the fetches
- `wi show` displays the description as Markdown instead of one flattened line: paragraphs, line breaks, lists (including Plane task lists as `- [x]`/`- [ ]`), links, code blocks, tables and images (`![alt](src)`; Plane `image-component` nodes become an image reference to the asset). Comment bodies in `wi show` and `comment ls` are converted the same way. `--format html` on both commands shows the raw editor HTML instead. In `--json`, `description_markdown` (work items) and `body_markdown` (comments) are added; `description_html`, `description_stripped` and `comment_html` are unchanged. New dependency: `markdownify`
- `planecli attachment get` (aliases `download`, `dl`) downloads work item attachments: `get ISSUE [SELECTOR] [--all] [--dir DIR | -o FILE] [--force] [--json]`. SELECTOR is an attachment id or exact file name; a name shared by several attachments needs an id or `--all`, which saves every match with repeated names suffixed (`image-2.png`). Files stream to disk through the presigned storage redirect, and existing files are not overwritten without `--force`
- Several workspaces: optional `[name]` sections in `~/.plane_api` (slug, and optionally their own API key and base URL), a global `--workspace`/`-w NAME` flag that selects a section or any slug for one command, and `planecli workspaces` to list them without secrets. The existing file format keeps working unchanged
- `planecli intake` command group: `ls`, `create`, `accept`, `decline`, `delete`, `enabled` for project intake queues. Mutations take the work item UUID shown in the `Issue ID` column of `intake ls`. `accept`/`decline` require the project Admin role (the API silently ignores the change for lower roles, so the CLI verifies it and fails loudly). `delete` also permanently deletes the underlying work item for any status other than `accepted`

### Changed
- Bare `http(s)` URLs in Markdown are now linked in documents (`doc create`/`update`) and work item descriptions (`wi create`/`update -d`), as they already were in comments. `doc --no-autolink` turns off both URL and work item identifier links; HTML passed as such is unchanged
- `comment create`/`update` read `--body` as Markdown (as `wi -d` and `doc` do): `[text](url)` is no longer stored broken, and lists, emphasis, headings, tables and code render. A single newline is now a space instead of a line break; leave a blank line between paragraphs, or end a line with `\` to break it. A body that opens with a block HTML tag is stored as given, so bare URLs inside it are no longer linked. Bare URLs in Markdown are still linked, and work item identifiers are not
- State names no longer resolve fuzzily in `wi create --state`, `wi update --state`, `wi ls --state` and `state show/update/delete`. An exact case-insensitive name wins; otherwise a partial name is used only if it fits exactly one state, with a `State matched: "x" -> "y"` notice on stderr. An ambiguous or unknown name fails with exit code 5 and lists the project's states (before, `--state qa` could silently pick "pronto p/ qa"; an unknown name exited with 3). `wi ls --state` no longer ORs every state containing the text. State UUIDs work as before

### Fixed
- Bare URLs in comment bodies are linked whole: a closing bracket that has its opening one inside the URL is kept (`.../Foo_(bar)`), and non-ASCII characters no longer cut the link (`.../São_Paulo`; percent-encoded in `href`, shown as typed). CJK text written against a URL with no space or punctuation between them is now part of the link
- A URL inside the text of an HTML link, or inside a tag, in a comment body is no longer turned into a second, nested link
- Attachments: `.md`, `.markdown` and `.log` files are uploaded as `text/plain` (some servers reject `text/markdown`); a missing file (`attachment attach`, `wi create`/`update -i`, `~` included) fails before any API call; a timeout or refused connection during upload or download exits 4 with a message instead of a traceback
- Names and other user text in success messages, table titles and error messages are printed as written: `[draft]` was swallowed and `[/x]` crashed the command
- `wi create` resolves `--module` before creating the item, and when the module or image step fails after the create, the error says the item exists, names it (`ABC-123` and UUID) and says not to create it again (exit 4)
- POST requests (creates, adding to a module or cycle, uploads) are no longer retried on HTTP 429/502/503/504, since a repeat can duplicate the write; reads and updates still retry
- `wi create`/`wi update -d` convert Markdown to HTML (as `doc` does, without work item auto-linking) instead of wrapping the value in one paragraph tag; a value that opens with a block HTML tag is stored as given. A single newline is now a space, as in any Markdown. `wi update -d ""` clears the description, and repeated `wi update -i` no longer nests the description one `div` deeper each time
- `wi search` returns results: it sends the `search` parameter Plane reads, reads the hits under `issues`, honours `--project` and asks the server for `--limit` hits (the server's default is 10). Each hit has `id`, `name`, `sequence_id` (`ABC-123`), `project_id` and `project__identifier`; the table shows ID and Title
- A workspace member with no email no longer breaks every assignee lookup
- Table output no longer treats brackets in data as Rich markup: a value such as `[x] done` lost its `[x]`. Long values (descriptions, comments) and URLs now wrap instead of being cut with an ellipsis
- `project create` without `-i` derives the identifier from the first 5 ASCII letters of the project name, accents stripped (`"My Project"` → `MYPRO`, `"Q4 Plan"` → `QPLAN`); digits are left out because `wi` commands could not resolve `Q4PLA-1`. A name with no usable letter, or a name or identifier already taken (HTTP 409), fails with a clear message and exit code 5. Before, it took the first 3 characters as they were, so a space or punctuation ended up in the identifier (`"MY "`)

## [0.5.1] - 2026-07-03

### Added
- `wi show` now includes the work item's comments in the same call. In `--json` output, the `comments` field is a list (`[]` when there are no comments) or `null` if the comment fetch fails — the work item is still returned and the command exits with code 0. In human-readable output, a `Comments` section follows the details, showing `(none)` or `(failed to load)` as appropriate
- `--no-comments` flag on `wi show` to skip fetching comments (the `comments` key is then omitted from JSON)
- `--limit` / `-l` option on `comment ls` (default 50): selects the N most recent comments, still rendered oldest to newest
- Per-work-item comment cache (1-minute TTL), invalidated on `comment create`/`update`/`delete`
- `--parent` filter on `wi list` to list the child work items of a parent, referenced by identifier (`ABC-123`), UUID, or name
- `--status` option on the `module create` and `module update` commands (values: `backlog`, `planned`, `in-progress`, `paused`, `completed`, `cancelled`), with English and Portuguese aliases (e.g. `em andamento`, `concluído`, `cancelado`) and validation with a clear error message

### Fixed
- `comment ls --limit 0` (or a negative value) now returns no results
- `wi show` no longer claims comments "failed to load" when the fetch was never attempted
- A failure to fetch members now degrades gracefully instead of aborting the comment fetch

### Documentation
- Added the Architecture Decision Records in `docs/adr/`, `docs/architecture.md`, and `AGENTS.md` at the root
- Renamed `docs/03-caching.md` to `docs/caching.md` and fixed the reference to the cached resource

## [0.3.0] - 2026-02-12

### Added
- Structured logging with loguru and fewer API calls via smart caching
- Automatic retry with tenacity for rate limits and transient API errors
- estimate_point UUID resolution in the `--estimate` parameter of the `wi` command

### Changed
- Removed the redundant Project column from the `wi list` output
- Updated the README terminology from "API Key" to "Personal Access Token"

### Fixed
- Fixed the SDK validation bypass for assignees/labels in work item resolution
- Removed the silent suppression of exceptions in the `wi` command's assignees filter

## [0.2.0] - 2026-02-11

### Added
- Disk caching of API responses with cashews for faster repeated requests
- Async execution of all API calls using `asyncio.to_thread` and parallel execution
- Comma-separated state and label filtering in the `wi list` command
- Color styling for labels, states, priorities, and work item tables
- Commands for managing cycles, labels, and states
- Comment update and delete operations
- `--project` became optional in `wi list`, listing all projects when omitted
- Separator lines and vertical spacing in table output
- Comprehensive test coverage for config, fuzzy matching, and resource resolution

### Changed
- Migrated all API calls from synchronous to asynchronous with a thread pool and semaphore-based rate limiting
- Rewrote the README with improved structure, a quick-start guide, and a complete command reference
- Added a Makefile with development tasks
- Updated the installation instructions with the `uv tool install` option

## [0.1.0] - 2026-02-11

### Added
- Initial release of PlaneCLI
- CLI application with commands for projects, work items, comments, documents, users, and modules
- Configuration via arguments, environment variables (`PLANE_BASE_URL`, `PLANE_API_KEY`, `PLANE_WORKSPACE`), and the `~/.plane_api` file
- Fuzzy resource search using rapidfuzz
- Rich table output (stderr) and JSON output (stdout) with the `--json` flag
- Smart resource resolution: UUID, identifier (e.g. `ABC-123`), or name search
- Cursor-based pagination in resource listing
