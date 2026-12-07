# PlaneCLI Command Reference

## Table of Contents
- [Global Options](#global-options)
- [Work Items](#work-items)
- [Projects](#projects)
- [Cycles](#cycles)
- [Modules](#modules)
- [Labels](#labels)
- [States](#states)
- [Documents](#documents)
- [Session](#session-mode-instances-where-the-token-cannot-reach-pages)
- [Comments](#comments)
- [Attachments](#attachments)
- [Links](#links)
- [Relations](#relations)
- [Intake](#intake)
- [Users](#users)
- [Cache](#cache)

## Global Options

| Flag | Description |
|---|---|
| `--verbose` / `-v` | Enable verbose logging |
| `--no-cache` | Bypass cache for this command |
| `--workspace` / `-w NAME` | Run in another workspace: a `[NAME]` section of `~/.plane_api` or any slug (`planecli workspaces` lists them) |
| `--json` | Output JSON to stdout (available on most commands) |
| `--version` | Show version |
| `--help` / `-h` | Show help |

Environment variable `PLANECLI_NO_CACHE=1` disables cache globally.
Environment variable `PLANE_WORKSPACE=NAME` selects the workspace for a whole shell; `-w` overrides it.

### Command aliases

| Full | Aliases |
|---|---|
| `work-item` | `wi`, `issues`, `issue` |
| `project` | `projects` |
| `document` | `doc`, `docs`, `documents` |
| `session` | `sessions` |
| `comment` | `comments` |
| `attachment` | `attachments` |
| `link` | `links` |
| `relation` | `relations` |
| `module` | `modules` |
| `label` | `labels` |
| `state` | `states` |
| `cycle` | `cycles` |
| `user` | `users` |
| `list` | `ls` |
| `show` | `read` |
| `create` | `new` |

## Work Items

Command group: `planecli wi` (aliases: `work-item`, `issues`, `issue`)

### wi ls

```
planecli wi ls [OPTIONS]
```

| Flag | Description |
|---|---|
| `--project` / `-p` | Project name, identifier, or UUID (omit for all projects) |
| `--assignee` | Filter by assignee name or `me` |
| `--state` | Filter by state name (comma-separated for OR); exact name, or a partial name that fits one state |
| `--labels` | Filter by label name (comma-separated for OR) |
| `--sort` | Sort by: `created` (default), `updated` |
| `--limit` / `-l` | Max results (default: 50) |
| `--json` | JSON output |

### wi show

```
planecli wi show ISSUE [OPTIONS]
```

| Parameter | Description |
|---|---|
| `ISSUE` | Work item identifier (ABC-123), UUID, or name (required) |
| `--project` / `-p` | Project (required for name-based lookup) |
| `--no-comments` | Skip fetching the work item's comments |
| `--no-links` / `--no-relations` | Skip fetching the work item's links / relations |
| `--format` | `markdown` (default) or `html`: how the table shows the description and comments |
| `--json` | JSON output |

Bundles the work item's comments in the same call (chronological, oldest → newest;
same data `comment ls` returns). In `--json` output, the `comments` field is a list
(`[]` if there are none), or `null` if the comment fetch failed — the work item
itself still returns and the command still exits 0. In human output, a `Comments`
section follows the work item details, showing `(none)` or `(failed to load)` as
appropriate. Pass `--no-comments` to skip the fetch entirely (the `comments` key is
then omitted from JSON output).

The description is shown as Markdown (task lists as `- [x]`, images as `![alt](src)`).
`--json` carries the raw `description_html` plus `description_markdown`; each comment
carries `comment_html` plus `body_markdown` (the only two copies of the text).

Links and relations are fetched in parallel with the comments and degrade the same way:
`links` / `relations` are lists, or `null` when that fetch failed. Each relation row is
`{relation_type, issue_id, project_id, identifier, name}`.

### wi create

```
planecli wi create TITLE [OPTIONS]
```

| Parameter | Description |
|---|---|
| `TITLE` | Work item title (required) |
| `--project` / `-p` | Project (required) |
| `--assignee` / `--assign` | Assignee name, email, or `me` |
| `--state` | State name (e.g. `Todo`, `In Progress`) |
| `--labels` | Comma-separated label names |
| `--priority` | `urgent`, `high`, `medium`, `low`, `none` (or 0-4) |
| `--module` | Module name or UUID |
| `--parent` | Parent work item identifier (ABC-123) for sub-issues |
| `--estimate` / `-e` | Story point estimate |
| `--description` / `-d` | Description in Markdown, converted to HTML, bare `http(s)` URLs linked; a value opening with a block HTML tag is stored as given |
| `--json` | JSON output |

### wi update

```
planecli wi update ISSUE [OPTIONS]
```

| Parameter | Description |
|---|---|
| `ISSUE` | Work item identifier, UUID, or name (required) |
| `--project` / `-p` | Project (required for name-based lookup) |
| `--state` | New state name |
| `--priority` | New priority |
| `--assignee` / `--assign` | New assignee name or `me` |
| `--labels` | Comma-separated labels to set |
| `--clear-labels` | Remove all labels |
| `--name` | New title |
| `--description` / `-d` | New description (replaces the old one), Markdown or block HTML as in `wi create` |
| `--json` | JSON output |

### wi delete

```
planecli wi delete ISSUE [OPTIONS]
```

| Parameter | Description |
|---|---|
| `ISSUE` | Work item identifier, UUID, or name (required) |
| `--project` / `-p` | Project (required for name-based lookup) |

### wi search

```
planecli wi search QUERY [OPTIONS]
```

| Parameter | Description |
|---|---|
| `QUERY` | Search text: title, project identifier or work item number (required) |
| `--project` / `-p` | Limit to one project |
| `--sort` | Accepted but not applied: search hits carry no dates |
| `--limit` / `-l` | Max results (default: 20) |
| `--json` | JSON output: `id`, `name`, `sequence_id`, `project_id`, `project__identifier` per hit |

### wi assign

```
planecli wi assign ISSUE [OPTIONS]
```

| Parameter | Description |
|---|---|
| `ISSUE` | Work item identifier, UUID, or name (required) |
| `--assignee` / `--assign` | Assignee (default: `me`) |
| `--project` / `-p` | Project (required for name-based lookup) |

## Projects

Command group: `planecli project` (alias: `projects`)

### project ls

```
planecli project ls [OPTIONS]
```

| Flag | Description |
|---|---|
| `--state` / `-s` | Filter: `planned`, `started`, `paused`, `completed`, `canceled` |
| `--limit` / `-l` | Max results (default: 50) |
| `--sort` | Sort: `linear` (default), `created`, `updated` |
| `--json` | JSON output |

### project show

```
planecli project show PROJECT [OPTIONS]
```

### project create

```
planecli project create NAME [OPTIONS]
```

| Parameter | Description |
|---|---|
| `NAME` | Project name (required) |
| `--identifier` / `-i` | Short identifier (e.g. `API`) |
| `--description` / `-d` | Description |
| `--json` | JSON output |

### project update / delete

```
planecli project update PROJECT [OPTIONS]
planecli project delete PROJECT
```

## Cycles

Command group: `planecli cycle` (alias: `cycles`)

### cycle ls / show / create / update / delete

```
planecli cycle ls -p PROJECT
planecli cycle show CYCLE -p PROJECT
planecli cycle create NAME -p PROJECT --start-date YYYY-MM-DD --end-date YYYY-MM-DD
planecli cycle update CYCLE -p PROJECT [OPTIONS]
planecli cycle delete CYCLE -p PROJECT
```

### cycle add-item / remove-item / items

```
planecli cycle add-item CYCLE ISSUE -p PROJECT
planecli cycle remove-item CYCLE ISSUE -p PROJECT
planecli cycle items CYCLE -p PROJECT
```

## Modules

Command group: `planecli module` (alias: `modules`)

```
planecli module ls -p PROJECT
planecli module show MODULE -p PROJECT
planecli module create NAME -p PROJECT [-d DESCRIPTION] [--start-date DATE] [--end-date DATE] [--status STATUS]
planecli module update MODULE -p PROJECT [--name NAME] [-d DESCRIPTION] [--start-date DATE] [--end-date DATE] [--status STATUS]
planecli module delete MODULE -p PROJECT
```

**Module status values** (`--status`): `backlog`, `planned`, `in-progress`, `paused`, `completed`, `cancelled`.
Also accepts Portuguese aliases: `planejado`, `em andamento`, `pausado`, `concluído`, `cancelado` (and `canceled`, `in progress`).

## Labels

Command group: `planecli label` (alias: `labels`)

```
planecli label ls -p PROJECT
planecli label show LABEL -p PROJECT
planecli label create NAME -p PROJECT [--color "#HEX"]
planecli label update LABEL -p PROJECT [--name NAME] [--color "#HEX"]
planecli label delete LABEL -p PROJECT
```

## States

Command group: `planecli state` (alias: `states`)

State groups: `backlog`, `unstarted`, `started`, `completed`, `cancelled`, `triage`

```
planecli state ls -p PROJECT [--group GROUP]
planecli state show STATE -p PROJECT
planecli state create NAME -p PROJECT --group GROUP [--color "#HEX"]
planecli state update STATE -p PROJECT [--color "#HEX"]
planecli state delete STATE -p PROJECT
```

## Documents

Command group: `planecli doc` (aliases: `document`, `documents`, `docs`)

```
planecli doc ls -p PROJECT
planecli doc show DOC -p PROJECT [--format markdown|html]
planecli doc export DOC -p PROJECT -o FILE [--format markdown|html] [--force]
planecli doc create --title TITLE [--content MARKDOWN | --file/-f PATH] [--html] [--no-autolink] -p PROJECT
planecli doc update DOC [--title TITLE] [--content MARKDOWN | --file/-f PATH] [--html] [--no-autolink] -p PROJECT
planecli doc delete DOC -p PROJECT
```

For `show`, `export` and `update`, DOC is a document UUID or title (exact, case-insensitive; then a part of the title that fits one page; then fuzzy; two pages with
the same title fail and ask for the UUID). Content is Markdown, converted to HTML
(headings, lists, tables, code blocks); `--html` sends it as editor HTML unchanged.
Bare `http(s)` URLs and work item identifiers (`ABC-123`) of the workspace's projects
are linked; `--no-autolink` turns off both.
`--file -` reads stdin. `update` replaces the whole content.

`show --json` carries both `description_html` and `description_markdown`.
`export` writes the body to a file (`-o -` writes it to stdout) and never prints
anything else to stdout. `delete` archives the page, checks the archive took, then
deletes it permanently; it needs the page owner or a project admin.

`delete` is stricter about DOC: only a document UUID, or the whole title of exactly
one document (case and surrounding spaces ignored). A partial, fuzzy or duplicated
title deletes nothing, exits 5 and lists the candidates with their UUIDs. A title
that resembles no document exits 3.

### Session mode (instances where the token cannot reach Pages)

Some Plane instances answer `404 Page not found` on every `/api/v1/` pages endpoint.
There, log in once with email and password; every `doc` command for that workspace
then uses the web app's session instead of the API token, and needs no API key.

```
planecli session login -w WORKSPACE [--base-url URL] [--email/-e EMAIL]
planecli session status [--check] [--json]
planecli session logout -w WORKSPACE | --all
```

- `login` prompts for the password on the terminal (never a flag or env var) and must
  be run by a person in an interactive terminal. `--base-url` is required unless the
  workspace is configured in `~/.plane_api`.
- Only the session cookie is kept, in `~/.plane_sessions` (mode 0600, one entry per
  workspace slug). No command prints it.
- An expired session fails with exit 2 and the `session login` command to re-run.
- Writes join the page's live collaboration session like another editor: anyone with
  the page open sees the change at once, and it is not lost to their next edit. With an
  editor open, a write waits up to ~15 s for Plane to save it. If the live server is
  unreachable the CLI writes to the stored page instead and warns that an open editor
  could overwrite it.
- Locked or archived pages are refused.
- Session mode reaches project pages only (`-p` is required).

## Comments

Command group: `planecli comment` (alias: `comments`)

```
planecli comment ls ISSUE [--project/-p PROJECT] [--limit/-l N] [--format markdown|html]
planecli comment create ISSUE --body "TEXT" [--project/-p PROJECT]
planecli comment update COMMENT_ID --issue ISSUE --body "TEXT" [--project/-p PROJECT]
planecli comment delete COMMENT_ID --issue ISSUE [--project/-p PROJECT]
```

`--body` is Markdown, converted to HTML (a single newline is a space; bare URLs are
linked, `ABC-123` is not). A body that opens with a block HTML tag is stored as given.

`--limit` (default 50) selects the **most recent** N comments, still rendered
oldest → newest — not the first N chronologically. A limit of `0` or a negative
value returns no comments (consistent with the `[:limit]` semantics used elsewhere,
where `0` means "none").

## Attachments

Command group: `planecli attachment` (alias: `attachments`)

```
planecli attachment ls ISSUE [--project/-p PROJECT]
planecli attachment attach ISSUE -f FILE [--force] [--project/-p PROJECT]
planecli attachment get ISSUE [SELECTOR] [--all] [--dir/-d DIR | --output/-o FILE] [--force] [--project/-p PROJECT]
```

`get` (aliases `download`, `dl`) saves files to disk and never prints their content.
SELECTOR is an attachment id or exact file name; it may be omitted when the work item
has one attachment or `--all` is given. A name shared by several attachments
(screenshots are all `image.png`) fails with the list of ids unless `--all` is given,
which saves every match as `image.png`, `image-2.png`, ... Existing files in `--dir`
(default: the current directory) are sidestepped the same way unless `--force`;
`-o` saves exactly one attachment and overwrites. `--json` prints
`[{id, name, type, size, path}]` with absolute paths.

## Links

Command group: `planecli link` (alias: `links`)

```
planecli link ls ISSUE [--project/-p PROJECT]
planecli link add ISSUE URL [--title/-t TITLE] [--project/-p PROJECT]
planecli link delete ISSUE LINK_ID_OR_URL [--project/-p PROJECT]
```

A URL can be linked once per work item, so `delete` accepts the exact URL. Without
`--title`, Plane fills the title in from the page. `--json` drops the crawled favicon.

## Relations

Command group: `planecli relation` (alias: `relations`)

```
planecli relation ls ISSUE [--project/-p PROJECT]
planecli relation add ISSUE TYPE TARGET... [--project/-p PROJECT]
planecli relation remove ISSUE TARGET... [--project/-p PROJECT]
```

TYPE: `blocking`, `blocked_by`, `duplicate`, `relates_to`, `start_before`, `start_after`,
`finish_before`, `finish_after` (hyphens accepted). `relation add ABC-1 blocking ABC-2`
means ABC-1 blocks ABC-2. Targets are identifiers or UUIDs (names need `--project`).
`add` re-reads the relations and fails if one did not land. `remove` deletes one relation
per pair, whatever its type. Self-hosted Plane up to v1.4.2 has no API endpoint for
removing relations: `remove` then exits 4 without changing anything.

## Intake

Command group: `planecli intake` (no alias)

```
planecli intake ls -p PROJECT
planecli intake create NAME -p PROJECT [--description/-d TEXT] [--priority/-P PRIORITY]
planecli intake accept ISSUE_ID -p PROJECT
planecli intake decline ISSUE_ID -p PROJECT
planecli intake delete ISSUE_ID -p PROJECT
planecli intake enabled PROJECT
```

| Parameter | Description |
|---|---|
| `ISSUE_ID` | **Work item UUID** — the `Issue ID` column of `intake ls`, not the intake wrapper `Intake ID` |
| `--project` / `-p` | Project name, identifier, or UUID (required on every subcommand except `enabled`, which takes the project as its argument) |
| `--description` / `-d` | Item description, plain text (wrapped in a paragraph tag and HTML-escaped) |
| `--priority` / `-P` | `none` (default), `low`, `medium`, `high`, `urgent` — an unknown value exits `5` |
| `--json` | JSON output (all subcommands except `delete`) |

Item `status` is reported as a label: `pending`, `rejected`, `snoozed`, `accepted`, `duplicate`.

`accept` and `decline` **require the project Admin role**. Plane answers `HTTP 200` with the
record unchanged for lower roles, so the CLI compares the returned status against the requested
one and exits `4` ("the intake status was not changed") instead of reporting a false success.

`delete` is destructive beyond the queue: for any status other than `accepted` it also
**permanently deletes the underlying work item**. There is no confirmation prompt and no undo —
use `decline` when the intent is only to reject the submission.

`ls` returns an empty list when the project's intake view is off; `enabled` reports the same
project flag (`intake_enabled`).

## Users

```
planecli users ls        # List workspace members
planecli whoami          # Show authenticated user
```

## Cache

```
planecli cache clear     # Clear all cached data
```
