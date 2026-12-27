# Repo memory

Durable facts about the Receipty project. Keep this to facts only.

## Project

- Receipty OCRs receipts and saves the extracted text. Previously named "Receipts" — renamed repo, folder, and IntelliJ module to "Receipty" on 2026-11-11:
  - GitHub repo: `phaze9/Receipty` (was `phaze9/Receipts`; remote redirected, so old URLs still work).
  - Folder: `Receipty`, renamed from `Receipts`.
  - IntelliJ module: `Receipty.iml` at repo root, tracked. Uses the relative `$MODULE_DIR$` path, so the module reference is the filename itself — no `.idea/` project cache is tracked.
  - README title is `# Receipty`.

## Legacy scripts

The original scripts remain available alongside the workspace server:

- `grab_text.py` — OCR. Takes one or more files/folders as CLI args; walks subfolders; only processes `.jpg/.jpeg/.png/.bmp`. Uses `pytesseract.image_to_string` with `lang='eng+tha'` (English + Thai, since these are receipts). Prints for each file a `File: <path>` line, the OCR text, then a separator of 80 dashes, streaming results per file. Exits 1 with a usage message if no args.
- `main.py` — driver. Runs `python3 grab_text.py <args…>` via `subprocess.run` (capture stdout, `check=True`), parses the output against the same `File: ` / 80-dash separator protocol, and writes each file's OCR text to `<original path>.text` (same base name, `.text` extension) via `save_ocr_text`. The protocol (prefix `File: ` and separator `-` × 80) is shared between the two scripts by convention — change one, change the other.
- `translate_to_english.py` — translation, not called from `main.py`; a standalone pipe target. Reads text from stdin, sends it to Ollama (`http://localhost:11434/v1/`) through the OpenAI Python SDK, model `llama3.1-8b-q8` (comment notes the model string can be any loaded local model), temperature 0.9, prints the translation to stdout; empty stdin exits silently.

## Environment

- `pyproject.toml` declares the workspace server dependencies and the `receipty` CLI; Python 3.12 or newer is required. Image OCR needs Tesseract with `eng` and `tha` language data. The legacy translation script additionally needs the OpenAI Python SDK and its configured Ollama model.
- `.worktrees/` is gitignored (holds linked git worktrees, e.g. `hermes-f37c8d92`).
- The `mcp` dependency is pinned `>=2.1,<3`. The MCP server uses the 2.x API: `MCPServer` from `mcp.server.mcpserver` — v1's `mcp.server.fastmcp.FastMCP` does not exist in 2.x (importing it raises a ModuleNotFoundError shim). Transport settings (`streamable_http_path`, `json_response`) are passed to `mcp.streamable_http_app()`, not to the `MCPServer` constructor; `mcp.session_manager` is available only after `streamable_http_app()` has been called.

## Workspace server

- `src/receipty/` contains the FastAPI browser UI, REST API, Streamable HTTP MCP server, SQLite models, recursive watcher, and extraction worker. Start with `receipty serve /path/to/workspace`; the default UI is `http://127.0.0.1:9000/`, REST documentation is `/docs`, and MCP is `/mcp/`.
- The workspace reserves `receipt-files/` for source files and `.receipty/` for its database, configuration, and caches, plus `LOG.md` (action log, created on first action). Other top-level workspace entries are left alone. Supported new files create draft receipts; receipt fields support arbitrary JSON.
- The web UI header (shared `templates/base.html`) shows the workspace name as `Workspace: <name>`, where the name is the workspace root folder's name (`Workspace.name`). The UI render contexts pass `workspace_name` to the templates.
- UI themes are per-workspace via the `theme` key in `.receipty/workspace.json`: `baby-blue` (default), `green-hunter`, or `royal-purple`; missing/unknown values fall back to the default (`src/receipty/theme.py`, `Workspace.theme`). `base.html` renders `<body data-theme="...">` and `app.css` maps themes to the `--theme-header-bg`/`--theme-accent` variables via `body[data-theme]` blocks (the default palette lives in `:root`); `GET /api/v1/workspace` reports the theme. New workspaces get the default theme written into their config by `initialize()`.
- `receipty.sh` launches the server using an available virtual environment and forwards the workspace and CLI options. It reads the checkout path from `RECEIPTY_PROJECT` and falls back to the current working directory, so run it from the checkout root or set `RECEIPTY_PROJECT`.
- The launcher requires a workspace argument, accepts options such as `--port`, and selects Python from project `.venv`, project `venv`, `$HOME/venv`, then `python3`. It sets `PYTHONPATH` to the checkout's `src/` directory. Its shell syntax and CLI help were checked. The launcher is available at the repository root.
- 2026-11-27: the running workspace server was registered as a Hermes MCP server (`hermes mcp add receipty --url http://127.0.0.1:9000/mcp/`). `hermes mcp test receipty` connects in ~310 ms and discovers 16 tools (prefixed `mcp_receipty_*`), including `purge_receipt`. MCP tools load at session start; start a new session or run `/reload-mcp` to enable them. This replaces the REST-only fallback in the installed receipty skill.
- Deletion: receipts can move to a `deleted` state via the state combo box on the detail view or the API (`state: "deleted"`). Moving to `deleted` stamps `deleted_at` (UTC); any non-deleted transition clears it. Deleted receipts stay viewable but read-only (`patch()` refuses changes with 400). They are kept for 30 days (`DELETE_RETENTION_DAYS`), then become purgeable — purge via `POST /receipts/{id}/purge` (API/MCP/detail-view Purge button) deletes the receipt, its attachments and jobs from the database, but leaves files on disk untouched. Purge is refused while inside the 30-day retention window or while the receipt is not deleted. `deleted_at` is a nullable column added to existing databases by a lightweight startup migration (PRAGMA + ALTER TABLE), not Alembic.

## Action logging

- The server logs actions performed in the browser UI, REST API, and MCP tools (create, update, archive/restore, purge, merge, attach file, rescan, retry extraction, detach attachment, photo authorization, photo link, etc.) to `LOG.md` in the workspace root — one entry per action, `YYYY-MM-DD HH:MM:SS — <message>`, newest entry first (entries are separated by blank lines so markdown renders each entry on its own line). Receipt-scoped actions append a deterministic ` — <link>` (full URL built from the request's base URL in the UI/API, relative `/receipts/<id>` in MCP) after the message — never LLM-generated. The message is generated by the LLM via the deployment's model-connect library (`src/receipty/receipt_log.py`).
- Reads (list, get, search) are never logged. The server owns LOG.md; the agent must not append to it manually.
- Logging is asynchronous: `log_action()` enqueues the job and returns immediately; a single background worker thread (daemon, `receipt-log-worker`) processes jobs strictly one at a time and writes `LOG.md`. Status updates are printed to stdout (`[receipt-log] queued` / `generating message` / `message` / `wrote entry to LOG.md`). Tests use `receipt_log.wait_for_idle()` to block until the queue drains before asserting on LOG.md.
- Pending log jobs are persisted to `.receipty/pending-log.json` before enqueueing, so a restart does not lose entries. On startup the server replays the file (`replay_pending()` in the lifespan) and writes any missing entries — `[receipt-log] replayed N pending entries`. A job is removed from the file once its entry is written; a job whose write fails is kept for the next startup.
- Configuration is via environment variables only — no hardcoded endpoint or model-connect path in the repo: `RECEIPTY_LLM_URL` (chat-completions endpoint, required) and `RECEIPTY_MODEL_CONNECT` (path to `model_connect.py`, required). Logging is skipped entirely when either is unset. `RECEIPTY_LOG=1` enables it (off by default; `RECEIPTY_LOG=0` keeps it off); the Bearer key comes from `MODEL_CONNECT_API_KEY` (falling back to `OMLX_API_KEY`).
- Logging never raises: on LLM failure the action is logged with a deterministic fallback message marked `(LLM unavailable)`. Logging is bounded (300 s = 5 min generation timeout) and details are truncated to 200 characters. Create/update actions also log the non-secret field values; fields whose names look secret (`secret`, `password`, `token`, `api_key`, `card`, `cvv`, `pin`, `ssn`, `auth`, ...) are redacted to `[redacted]` before anything is logged or sent to the LLM.
- The workspace reserves `LOG.md` alongside `receipt-files/` and `.receipty/`.

## Receipt field conventions

- Use `tags` (a JSON list of lowercase English strings) instead of `category`. A receipt can have multiple tags. This is a field convention within the existing arbitrary JSON model, not a dedicated database column or tag picker.
- Receipts require a non-empty string `title` and `date`; `date` may be the
  literal `"todo"` when unknown. `description` is optional. The list view shows
  `title`, `date`, and the optional `description` (when set); the browser
  editor exposes all three separately (description
  as a multi-line field) and keeps tags in Additional fields (JSON). Description
  is removed when it is identical to the title. Receipt search matches tags as
  part of the JSON fields. Legacy receipts missing `title` or `date` are backfilled
  on startup (title from description or first attachment name, date to `"todo"`).
- The quick-create form on the list view shows only `title` and `date` (no
  description). It sits next to the search form on the same toolbar line: both
  forms are flex:1 1 0 so the line fills the available width, both main inputs
  (`query` and `title`) flex to equal width, the state select is fixed at 7rem
  (border-box), the date picker is ~8.5rem, and the Search/Create buttons are
  fixed at 5.5rem. The quick-create right-hand column (`.create-col`) stacks the
  todo checkbox at the top of the row and the Create button at the bottom,
  filling the full row height (like the Search button); the button grows with
  the space below the checkbox and is slimmer than the Search button.
  The toolbar gap is 1.5rem. The detail editor still exposes `description`.
  When the fields would drop below 250px wide (toolbar container < 962px, a
  `@container` rule with a `@media (max-width: 1070px)` fallback), both forms
  stack full-width on separate lines (mobile-first).
- Both date fields (quick-create and the detail editor) use a native
  `<input type="date">` picker (YYYY-MM-DD) plus a "todo" checkbox. The picker
  is unnamed; a hidden `name="date"` input carries the submitted value —
  `"todo"` when the checkbox is checked, otherwise the picker's date. The
  shared `static/date-picker.js` (loaded by `base.html`) disables and greys the
  picker when "todo" is checked, finds the checkbox and hidden input via the
  enclosing form, and syncs the hidden field on change. Hidden value
  empty + unchecked => server 400 (unchanged). The list-view CSS gives the
  picker ~8.5rem.
- REST and MCP field updates replace the entire fields object. Fetch the current receipt, merge requested changes, and preserve unrelated fields before submitting an update.
- Keep project documentation general: omit workspace-specific paths, receipt contents, identifiers, and inventories.

## Implementation limits

- The initial implementation is partial relative to the original v1 plan. Search currently uses SQL `LIKE`, not FTS5. Database initialization uses SQLAlchemy `create_all`; Alembic is declared but no migrations are implemented. There is no `uv.lock`.
- Current watcher rename reconciliation uses filesystem identity, not a hash fallback. Existing file modifications do not automatically enqueue fresh extraction. Managed Photos imports currently export directly to their destination; atomic import and watcher deduplication coordination remain to be implemented.
- PDF and DOCX extraction require the `documents` extra; missing optional libraries are reported through extraction method metadata. Image/PDF OCR needs the external Tesseract installation and language packs.

## Apple Photos

- The native PhotoKit helper lives in `macos/ReceiptyPhotosHelper/`. Build its ad-hoc signed app using `sh macos/ReceiptyPhotosHelper/build-helper.sh`. `RECEIPTY_PHOTOS_HELPER` overrides the helper executable path.
- Individual assets support managed copies under `receipt-files/<year>/` with PhotoKit provenance or references. Albums support dynamic links and snapshots of asset IDs. PhotoKit identifiers are device-local.
- On 2026-11-19, the installed helper's live `authorization` response was `denied`. Repeated permission requests retain that status; the UI now explains how to enable access in System Settings → Privacy & Security → Photos and provides a settings link and refresh link. Restricted access has separate guidance.
- Authorization request failures render on the Photos page. Helper startup failures and timeouts become `PhotosUnavailable` errors. Successful request redirects preserve the target receipt.
- Access must still be enabled in macOS settings by the user. Authorized library browsing and imports were not verified during this fix.

## Receipty agent skill

- Always return a clickable receipt detail link when creating a new receipt, including through imports or watcher discovery. Use the connected server's base URL plus `/receipts/<receipt_id>`; include a link for each new receipt even when extraction is pending.
- `skills/receipty/SKILL.md` is the repo-maintained skill for searching, importing, organizing, and correcting receipts through Receipty MCP tools or the REST API. `skills/receipty/references/api.md` documents REST endpoints and request shapes.
- The skill covers workspace verification, full-replacement field updates, watcher-created drafts, merge behavior, background extraction, Apple Photos authorization and attachment modes, and server-side action logging (LOG.md is owned by the server, never appended by the agent).
- On 2026-11-19, the skill was copied to this machine's `~/.hermes/skills/productivity/receipty/` and byte-verified. On 2026-11-27 it was re-copied and byte-verified after adding the title-required/description-optional field rules; the same session then patched the installed copy in place (title+date required, date in list view) via skill_manage rather than a byte-verified copy. On 2026-11-27 the installed copy was verified byte-identical to the repo (diff and shasum). On 2026-11-27 the repo skill was updated to add the server-side action-logging section and re-copied to the installed location; both files (SKILL.md and references/api.md) were byte-verified after the copy. The installed files are a separate copy; future repo edits need to be copied to Hermes again.
- Skill structure validation passed with the skill-creator `quick_validate.py` script. Discovery was verified; an end-to-end Hermes receipt workflow was not run.

## Verification

- 2026-11-19: denied-access guidance, permission request error rendering, and receipt preservation verified; existing receipt, workspace, and managed Photos import tests passed.
- 2026-11-27: `pytest -q` passed all 12 tests. Coverage includes mandatory title/date enforcement (create, patch, merge), legacy title/date backfill, duplicate description removal, and UI create/list/detail date rendering, plus the existing receipt, workspace, and managed Photos import tests.
- 2026-11-27: the list-view quick-create form was changed to title+date only (description removed) and laid out on one toolbar line (search form left, title filling the remaining space, fixed 7rem date, 1.5rem toolbar gap). Layout was verified live in a browser (element rects and date-overflow check with a sample date) on a scratch workspace; the 12 tests were re-run after the CSS changes.
- 2026-11-27: search and title fields in the list-view toolbar were made equal width (both forms flex:1 1 0, both inputs flex:1 1 auto, state select and date fixed at 7rem, Search/Create buttons fixed at 5.5rem, toolbar gap 1.5rem). `pytest -q` passed all 12 tests after the CSS changes.
- 2026-11-27: the list-view toolbar became a CSS container and both forms stack full-width on separate lines when the search/title inputs would drop below 250px (`@container (max-width: 962px)` with a `@media (max-width: 1070px)` fallback). Verified live in a browser at 1280px (side by side, 268.8px inputs) and 375px (stacked) plus 756px (stacked); `pytest -q` passed all 12 tests.
- 2026-11-27: the quick-create and detail date fields were changed from free-text inputs to native date pickers (YYYY-MM-DD) with a "todo" checkbox. `pytest -q` passed all 12 tests; pages were rendered over HTTP and the picker, hidden input, checkbox, and shared JS were verified in the markup and the JS served 200. Browser popup behavior not visually verified.
- 2026-11-27: the receipt list gained sorting by date and title (UI "Sort by" bar, REST `sort`/`direction` query params; date sort pins "todo" dates last). `pytest -q` passed all 13 tests; the UI was verified live in a browser (sort links, active state, toggle). Note: a running server keeps its loaded Python code — restart it after code changes or the UI can render new templates against stale routes (e.g. empty sort-bar links).
- 2026-11-27: the state select on the list view now submits the search form immediately on change (`onchange` → `form.submit()`), with hidden `sort`/`direction` inputs so a state change keeps the active sort. `pytest -q` passed all 14 tests.
- 2026-11-27: the toolbar text fields above the list view (search `query` and quick-create `title`) select their existing text on click/tab-focus via the new shared `static/select-on-focus.js` (loaded by `base.html`). Focus defers `select()` past the browser's caret placement; click re-asserts it after mouseup. `pytest -q` passed all 14 tests. Live browser confirmation of the selection was not completed (browser session unresponsive); the served JS was verified over HTTP but visual selection is unconfirmed.
- 2026-11-27: the list-view quick-create right-hand column was restructured — the todo checkbox now sits above the Create button inside a `.create-col` that spans the full row height (checkbox pinned to the top, button pinned to the bottom filling the space below), so the button is slimmer than the Search button but the row height is unchanged. The shared date-picker JS now also sets `picker.disabled` when todo is checked (previously only greyed the picker), and resolves the checkbox/hidden input via the enclosing form so it works for the moved checkbox in the quick-create column. `pytest -q` passed all 14 tests; layout verified live in a browser (form 46px, column 46px, button 25px, checkbox top-aligned, button bottom-aligned) and the picker enable/disable toggle was exercised by clicking the checkbox.
- 2026-11-27: the list-view card meta line (date · state · attachment count) is wrapped in a `.card-head`; below 760px viewport it stacks under the title as before, at 760px+ title and meta sit side by side with the meta right-aligned (`text-align: right`). `pytest -q` passed all 14 tests.
- 2026-11-27: the list-view receipt card now shows the optional `description` (as a `.card-desc` small line between the `.card-head` and the attachment lines, rendered only when set, with `white-space: pre-wrap`). `pytest -q` passed all 15 tests.
- 2026-11-27: added the `deleted` state — delete via the state combo box on the detail view and the API, 30-day retention, read-only view, and Purge (DB record + attachments + jobs removed; files on disk untouched). `pytest -q` passed all 17 tests. The running server was stale (old code in memory) after the change; it was restarted to pick up the fix and the updated OpenAPI schema (`state: deleted`, `POST /receipts/{id}/purge`) was verified live.
- 2026-11-27: action logging moved into the server — `ui_log.py` renamed to `receipt_log.py`, and UI, REST API, and MCP actions are logged to `LOG.md` (one line each, message generated by the LLM); reads are never logged. Configuration is via environment variables only (`RECEIPTY_LLM_URL`, `RECEIPTY_MODEL_CONNECT`; `RECEIPTY_LOG=0` disables) — no hardcoded endpoint or model-connect path in the repo; unconfigured means logging is skipped entirely. `pytest -q` passed all 25 tests. Live verified against a scratch workspace: REST `POST /api/v1/receipts` and MCP `create_receipt` both logged real LLM entries; the repo skill was updated and re-copied to the installed Hermes skill byte-identically.
- 2026-11-28: action logging now includes field values on create/update (UI, REST API, MCP) — non-secret fields rendered as `key: "value"`, secret-looking fields (matched by name against `secret|password|passwd|token|credential|api_key|private_key|card|cvv|pin|ssn|auth`) redacted to `[redacted]` before logging or sending to the LLM. `pytest -q` passed all 27 tests.
- 2026-11-28: receipt-scoped log entries now append a deterministic ` — <link>` after the message (full URL from UI/API, relative `/receipts/<id>` from MCP) — templated in after LLM generation, never LLM-produced. Entries are also separated by blank lines so markdown renders one entry per line. `pytest -q` passed all 29 tests. The running server was restarted (via the agent launcher, persisted) after the code change; a running server keeps its loaded code, so restart it after code changes.
- 2026-11-28: deleted receipts are excluded from list/search views — UI "all" filter (empty `state`), REST `GET /api/v1/receipts` with no `state` (or empty), and the MCP `search_receipts` tool — unless `state="deleted"` is requested explicitly. Implemented as `exclude_deleted` on `service.list()`; the UI/API/MCP pass `exclude_deleted=not state`. `pytest -q` passed all 31 tests. The running server was restarted (via the agent launcher, persisted; old process needed a SIGINT after SIGTERM was ignored) and verified live: default REST list returns 7 active/draft receipts, `state=deleted` returns the 1 deleted receipt. The repo skill (`skills/receipty/SKILL.md`, `references/api.md`) was updated to document the filtering and re-copied byte-identically to the installed `~/.hermes/skills/productivity/receipty/` copy.
- 2026-11-28: pending log jobs are persisted to `.receipty/pending-log.json` before enqueueing; on startup the server replays the file and writes any missing LOG.md entries (kept on write failure). `pytest -q` passed all 33 tests. The running server was restarted (via the agent launcher, persisted) and verified live (workspace endpoint responds); startup replayed nothing since the workspace had no pending file.
- 2026-12-20: migrated the MCP server from the mcp 1.x API to 2.x (`FastMCP` → `MCPServer` from `mcp.server.mcpserver`; `streamable_http_path`/`json_response` moved from the constructor to `streamable_http_app()`); the `mcp` pin is now `>=2.1,<3`. The v1 code had broken against mcp 2.1.1 in the runtime venv. Verified: in-process app boot plus an mcp 2.x client handshake over Streamable HTTP listed all 16 tools and `workspace_info` returned data; the workspace server then booted via `receipty.sh` with MCP `initialize` answering over HTTP and the UI returning 200. The pytest suite was not run — pytest is not installed in the active virtualenv.
- 2026-12-27: the web UI header now shows the workspace name (`Workspace: <root folder name>`) instead of the static "Local receipt workspace" text, via a new `Workspace.name` property passed as `workspace_name` into the index/detail/photos templates. `pytest -q` passed all 33 tests (including a new header assertion in `test_ui.py`).
- 2026-12-27: added per-workspace UI themes — `theme` key in `.receipty/workspace.json` (`baby-blue` default, `green-hunter`, `royal-purple`), resolved by `Workspace.theme` with fallback to the default; `base.html` renders `<body data-theme>` and `app.css` switched the hardcoded header/accent greens to `--theme-header-bg`/`--theme-accent` variables with `body[data-theme]` overrides (royal purple accent `#4b2885`, WCAG AA ≥ 4.5:1 with white text for every theme). `pytest -q` passed all 38 tests (5 new in `test_theme.py`). The running server was restarted and verified live: the workspace configured with `royal-purple` renders `data-theme="royal-purple"` and the API reports it; unconfigured workspaces render the baby-blue default.
- 2026-12-27: theme names resolve against the code's THEMES registry at request time; an unknown or missing `theme` value in a workspace config falls back to the default, so a theme rename must update the registry, the CSS selector, the tests, the docs, and every workspace config in the same change.
- 2026-12-27: added a receipts grid view below the card list on the index page — one tile per receipt showing its first viewable attachment (Photos thumbnail endpoint, else image content endpoint; file-name/`No attachment` placeholder otherwise) with an overlaid info bar (title · date · state · attachment count). Tiles are clickable (link to the receipt detail) and resizable via a bottom-right drag handle (`static/grid-view.js`, pointer events, sizes persisted per receipt in localStorage, double-click resets; resized tiles span whole grid columns). `base.html` gained a `{% block scripts %}` that index.html uses for the new script. `pytest -q` passed all 39 tests (1 new in `test_ui.py`; the sort test now scopes title extraction to the card list since the grid repeats titles). Live-verified over HTTP on a scratch workspace: grid section renders after the cards section, image thumbnail URL returns 200, placeholder and resize handles present, JS served 200. Drag-resize interaction itself not exercised in a real browser.
