# AGENTS.md — Receipty

Local-first receipt workspace: browser UI, REST API, and Streamable HTTP MCP
server over a SQLite database. See README.md for setup and usage.

## Documentation conventions

- `MEMORY.md` and `README.md` hold abstract, default-level information only:
  project layout, commands, conventions, and verification history.
- They must NOT contain workspace-specific details: absolute workspace paths,
  live receipt contents, identifiers, or inventories. Those live in the agent's
  own setup notes, not in this repo.
- Keep documentation general so it stays portable across machines and
  workspaces.

## Key conventions

- Receipts are arbitrary JSON fields; use `title` (required) and `date`
  (required; `"todo"` when unknown). `description` is optional and removed when
  identical to the title. Organize with `tags` (list of lowercase English
  strings, normalized on write: trimmed, lowercased, deduplicated), never a
  `category` field. Filter via the repeatable REST `tag` param or MCP
  `search_receipts(tags=[...])` (AND semantics); `GET /api/v1/tags` /
  `list_tags` return tag counts.
- The optional `amount` is a number, normalized on write (numeric strings like
  `"1,000"` accepted; anything else is a 400). The optional `currency` is a
  string, normalized on write (trimmed, uppercased; empty or whitespace-only
  removes the field; non-strings are a 400). The overview shows per-receipt
  amounts (with their currency, or the currency alone) and totals the visible
  receipts, grouped by currency; disable with
  `"show_amount": false` in `.receipty/workspace.json` (hides the per-receipt
  amounts, currencies and the total).
- REST and MCP field updates REPLACE the entire fields object — fetch first,
  merge, preserve unrelated fields.
- Tests: `PYTHONPATH=src pytest`.
