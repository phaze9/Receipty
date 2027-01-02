# Receipty

Receipty is a local-first receipt workspace with a browser UI, REST API, and
Model Context Protocol server. Receipt fields are arbitrary JSON, while source
files remain ordinary files inside the workspace.

## Receipt fields

Receipts have a required, non-empty `title` and `date` (use `"todo"` when the
date is unknown), and an optional `description`; the
list view shows `title`, `date`, and the optional `description` (when set).
The list view can be sorted by date or title
with the "Sort by" bar — clicking a key applies it, clicking again toggles the
direction. Date sorting pins `"todo"` dates last; the REST API accepts the same
with `sort=date|title` and `direction=asc|desc` query parameters.

If `description` is identical to `title`, it is removed. Legacy receipts missing
a title or date are backfilled on startup
(title from description or first attachment name, date to `"todo"`). Organize
receipts with `tags`, a list of lowercase English strings,
instead of a `category` field. A receipt can have multiple tags. Tags are
first-class: they are normalized on write (trimmed, lowercased,
deduplicated) and empty tags are dropped:

```json
{"title": "Example receipt", "date": "2026-11-27", "tags": ["food", "travel"]}
```

The browser editor exposes title, date, description, tags and amount separately
(description as a multi-line field; tags are edited with a tag bar like the
list view's — chips toggle the receipt's tags, the field at the end creates
new ones). The list view
shows a tag bar led by an `all` chip (selected by default, counting every
receipt regardless of tags); clicking a tag filters the list and deselects
`all`, clicking `all` clears the tag filter. Tag bar chips can also be
dragged onto receipt cards or grid tiles to apply the tag in place. A text
field at the end of the bar creates a new tag chip (count 0); since tags
only exist on receipts, it becomes a real tag once dragged onto one.
Receipt search matches tags along with other fields and extracted text.
REST accepts a repeatable `tag` query parameter (a receipt must carry all
listed tags, case-insensitive), and `GET /api/v1/tags` returns every tag
with its receipt count. `POST /api/v1/receipts/{id}/tags` adds a single tag
(idempotent) without touching the other fields. The MCP `search_receipts` tool accepts a `tags`
list and `list_tags` returns the counts. Through REST or MCP,
submitting `fields` replaces the entire fields object, so fetch the receipt
first and preserve unrelated fields.

An optional `amount` is first-class too: it records the receipt total and is
normalized to a number on write — numeric strings like `"1,000.50"` are
accepted, whole numbers are stored as integers, and anything else is rejected
with a 400. The optional `currency` is first-class as well: any string is
accepted (codes like `THB` or symbols like `€`), normalized to trimmed
uppercase on write, and empty values remove the field. The overview shows the
amount with its currency (`500 THB`, or the currency alone when there is no
amount) on each receipt card plus a `Total:` in the "Sort by" bar summing the
amounts of the receipts currently listed, grouped by currency and excluding
receipts without a usable amount; set
`"show_amount": false` in `.receipty/workspace.json` to hide the amounts,
currencies and the total. The setting is read per request, like the theme.

The grid view can be arranged freely: dragging a tile places it anywhere on
the grid, and the corner handle resizes a tile. Whenever a tile is moved,
resized, or reset, tiles in the way are pushed aside to avoid overlap.
Double-clicking the handle resets a tile (size and position) back into the
grid's natural flow. Arrangement is stored per browser in `localStorage`,
never in the workspace database.

Receipts move through states `draft`, `active`, `archived` and `deleted`.
Setting state to `deleted` (detail view combo box, `PATCH /api/v1/receipts/{id}`
or the MCP `update_receipt` tool) keeps the receipt viewable but read-only and
stamps it with `deleted_at`; it stays in that state for 30 days. After that
window, it can be purged permanently via `POST /api/v1/receipts/{id}/purge`
(or the MCP `purge_receipt` tool) or the Purge button on the detail view.
Purging deletes the database record and its attachments/jobs, not the files
on disk. Deleted receipts cannot be edited or restored. Deleted receipts are
excluded from list/search views (UI, REST `GET /api/v1/receipts` and the MCP
`search_receipts` tool) unless the `deleted` state is requested explicitly.

## Development

Receipty requires Python 3.12 and Tesseract with the English and Thai language
packs for image OCR.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev,documents]'
.venv/bin/receipty serve /path/to/workspace
```

`serve` accepts `--port` (default `9000`) and `--host` (default `127.0.0.1`),
e.g. `receipty serve /path/to/workspace --port 9001`. Port is a CLI flag only;
there is no environment variable for it.

Open <http://127.0.0.1:9000/> for the UI, `/docs` for the REST API, or connect
an MCP client to `http://127.0.0.1:9000/mcp/` using Streamable HTTP.

To connect Hermes Agent, register the server with:

```bash
hermes mcp add receipty --url http://127.0.0.1:9000/mcp/
```

This exposes 17 tools (workspace_info, rescan_workspace, search_receipts,
list_tags, get_receipt, create_receipt, update_receipt, attach_workspace_file,
merge_receipts, archive_receipt, restore_receipt, purge_receipt, retry_extraction,
list_photos_albums, list_photos_assets, link_photos_asset, link_photos_album),
prefixed `mcp_receipty_*`. MCP tools load at session start — start a new
session (or run `/reload-mcp`) after adding the server. Verify with
`hermes mcp test receipty`.

The server creates only these reserved paths in a workspace:

```text
receipt-files/       recursively watched receipt files
.receipty/           SQLite database, configuration, and generated caches
LOG.md               Action log (created on first action)
```

Other top-level files and folders are left alone. New supported files below
`receipt-files/`, including yearly subfolders, create draft receipts and are
processed by the background extraction worker.

The browser UI theme is configured per workspace with the `theme` key in
`.receipty/workspace.json`. Available themes: `baby-blue` (default),
`green-hunter`, and `royal-purple`. Missing or unknown values fall back to the
default; the server picks up theme changes on the next page load without a
restart.

Static assets (`/static/…`) are served with `Cache-Control: no-cache` by
default so edits show up on reload. Set `"static_cache": true` in
`.receipty/workspace.json` to re-enable normal browser caching for a
workspace; like the theme, the setting is read per request and needs no
restart.

Templates are re-read from disk on every request, so a running server shows
template, CSS, and JavaScript edits on the next page load — no restart
needed. Restart the server only when Python code changed.

## Action logging

Actions performed in the Receipty server — browser UI, REST API, or MCP tools —
are added as one entry each to `LOG.md` in the workspace root, with the newest
entry first (entries are separated by blank lines so markdown renders each entry
on its own line). Each entry is
`YYYY-MM-DD HH:MM:SS — <message>` where the message is generated by an LLM via a
model-connect library of the deployment's choice; receipt-scoped actions append a
deterministic ` — <link>` (full URL in the UI/API, relative `/receipts/<id>` in
MCP) after the message — it is templated in after generation, never LLM-produced.
Reads (list, get, search) are not logged.

Logging is asynchronous: the action returns immediately while a single
background worker thread processes one receipt at a time, strictly
sequentially, and writes `LOG.md`. Status updates are printed to stdout
(`[receipt-log] queued`, `[receipt-log] generating message`, `[receipt-log]
message`, `[receipt-log] wrote entry to LOG.md`).

Pending entries are persisted to `.receipty/pending-log.json` before they are
queued, so a restart does not lose them: on startup the server replays the file
and writes any missing entries (`[receipt-log] replayed N pending entries`).
A job is removed from the file once its entry has been written; a job whose
write fails is kept for the next startup.

Configuration via environment variables (logging is skipped entirely when the
two required values are unset):

- `RECEIPTY_LOG=1` — enable action logging (off by default).
- `RECEIPTY_LLM_URL` — chat-completions endpoint (required).
- `RECEIPTY_MODEL_CONNECT` — path to `model_connect.py` (required).
- `MODEL_CONNECT_API_KEY` — Bearer key (falls back to `OMLX_API_KEY`).

If the LLM is unreachable, the action is still logged with a deterministic
fallback message marked `(LLM unavailable)`. Logging never fails the action —
generation is bounded (5 minutes) and any failure falls back to the deterministic
message. Each entry records the action type, IDs, and (on create/update) the
non-secret field values — details are truncated to 200 characters. Fields whose
names look secret (e.g. `password`, `token`, `api_key`, `card`) are redacted to
`[redacted]` before anything is logged or sent to the LLM. `LOG.md` is
gitignored and lives in the workspace, not the repo.

## Apple Photos

Build the signed local helper after installing a matching Xcode/Command Line
Tools toolchain:

```bash
sh macos/ReceiptyPhotosHelper/build-helper.sh
```

On first use, macOS asks for Photos access. Individual assets default to a
managed copy under `receipt-files/<year>/` while retaining their PhotoKit ID as
provenance. Albums can be linked dynamically or as a snapshot of asset IDs.

Set `RECEIPTY_PHOTOS_HELPER` to the bundled helper executable if it is installed
outside the repository.

## Tests

```bash
PYTHONPATH=src pytest
```
