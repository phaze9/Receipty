from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from .database import session_scope
from .receipt_log import format_fields, log_action
from .schemas import ReceiptCreate, ReceiptOut, ReceiptPatch


def build_mcp(context):
    mcp = MCPServer(
        "Receipty",
        instructions="Search and manage receipts in the currently opened Receipty workspace.",
    )

    @mcp.tool()
    def workspace_info() -> dict[str, Any]:
        """Return workspace paths, counts, and pending work."""
        with session_scope(context.sessions) as session:
            info = context.service.workspace_info(session)
            info["photos_available"] = context.photos.available()
            return info

    @mcp.tool()
    def rescan_workspace() -> dict[str, int]:
        """Scan receipt-files recursively and register new supported files."""
        result = {"discovered": context.watcher.scan()}
        log_action(context.workspace, "rescan workspace", "receipt-files", channel="MCP")
        return result

    @mcp.tool()
    def search_receipts(
        query: str | None = None, state: str | None = None,
        field_filters: dict[str, Any] | None = None, tags: list[str] | None = None,
        offset: int = 0, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List or full-text search receipts and extracted attachment content.

        Deleted receipts are excluded unless state="deleted" is given.
        tags keeps only receipts carrying all listed tags (case-insensitive)."""
        with session_scope(context.sessions) as session:
            receipts = context.service.list(
                session, query=query, state=state, field_filters=field_filters,
                tags=tags,
                offset=offset, limit=min(limit, 200), exclude_deleted=not state
            )
            return [ReceiptOut.model_validate(receipt).model_dump(mode="json") for receipt in receipts]

    @mcp.tool()
    def list_tags() -> list[dict[str, int]]:
        """List tags with receipt counts, most used first. Deleted receipts are excluded."""
        with session_scope(context.sessions) as session:
            return context.service.tag_counts(session)

    @mcp.tool()
    def get_receipt(receipt_id: str) -> dict[str, Any]:
        """Get one receipt and all attachments."""
        with session_scope(context.sessions) as session:
            return ReceiptOut.model_validate(
                context.service.get(session, receipt_id)
            ).model_dump(mode="json")

    @mcp.tool()
    def create_receipt(fields: dict[str, Any], state: str = "draft") -> dict[str, Any]:
        """Create a receipt with arbitrary JSON fields."""
        with session_scope(context.sessions) as session:
            receipt = context.service.create(session, ReceiptCreate(fields=fields, state=state))
            result = ReceiptOut.model_validate(
                context.service.get(session, receipt.id)
            ).model_dump(mode="json")
            receipt_id = receipt.id
        log_action(context.workspace, "create receipt", f"{receipt_id}: {format_fields(result['fields'])}", channel="MCP",
                  link=f"/receipts/{receipt_id}")
        return result

    @mcp.tool()
    def update_receipt(
        receipt_id: str, fields: dict[str, Any] | None = None, state: str | None = None
    ) -> dict[str, Any]:
        """Replace receipt fields and/or change its state."""
        with session_scope(context.sessions) as session:
            receipt = context.service.patch(
                session, receipt_id, ReceiptPatch(fields=fields, state=state)
            )
            result = ReceiptOut.model_validate(receipt).model_dump(mode="json")
        log_action(context.workspace, "update receipt", f"{receipt_id}: {format_fields(result['fields'])}", channel="MCP",
                  link=f"/receipts/{receipt_id}")
        return result

    @mcp.tool()
    def attach_workspace_file(receipt_id: str, path: str) -> dict[str, Any]:
        """Attach an existing file inside the workspace and enqueue extraction."""
        with session_scope(context.sessions) as session:
            attachment = context.service.attach_file(session, receipt_id, path)
            result = {"id": attachment.id, "path": attachment.path, "status": attachment.status}
        log_action(context.workspace, "attach file", f"receipt {receipt_id}, path {path}", channel="MCP",
                  link=f"/receipts/{receipt_id}")
        return result

    @mcp.tool()
    def merge_receipts(source_ids: list[str], target_id: str | None = None) -> dict[str, Any]:
        """Move attachments into one receipt and archive the source receipts."""
        with session_scope(context.sessions) as session:
            receipt = context.service.merge(session, source_ids, target_id)
            result = ReceiptOut.model_validate(receipt).model_dump(mode="json")
            target_id_used = receipt.id
        log_action(context.workspace, "merge receipts", f"sources {len(source_ids)}, target {target_id_used}", channel="MCP",
                  link=f"/receipts/{target_id_used}")
        return result

    @mcp.tool()
    def archive_receipt(receipt_id: str) -> dict[str, Any]:
        """Archive a receipt without deleting its files."""
        with session_scope(context.sessions) as session:
            receipt = context.service.patch(session, receipt_id, ReceiptPatch(state="archived"))
            result = ReceiptOut.model_validate(receipt).model_dump(mode="json")
        log_action(context.workspace, "archive receipt", receipt_id, channel="MCP", link=f"/receipts/{receipt_id}")
        return result

    @mcp.tool()
    def restore_receipt(receipt_id: str) -> dict[str, Any]:
        """Restore an archived receipt to draft state."""
        with session_scope(context.sessions) as session:
            receipt = context.service.patch(session, receipt_id, ReceiptPatch(state="draft"))
            result = ReceiptOut.model_validate(receipt).model_dump(mode="json")
        log_action(context.workspace, "restore receipt", receipt_id, channel="MCP", link=f"/receipts/{receipt_id}")
        return result

    @mcp.tool()
    def purge_receipt(receipt_id: str) -> dict[str, Any]:
        """Permanently delete a deleted receipt (after the retention period)."""
        with session_scope(context.sessions) as session:
            context.service.purge(session, receipt_id)
        log_action(context.workspace, "purge receipt", receipt_id, channel="MCP", link=f"/receipts/{receipt_id}")
        return {"purged": receipt_id}

    @mcp.tool()
    def retry_extraction(attachment_id: str) -> dict[str, str]:
        """Queue attachment text extraction again."""
        context.worker.retry(attachment_id)
        log_action(context.workspace, "retry extraction", attachment_id, channel="MCP")
        return {"status": "queued"}

    @mcp.tool()
    def list_photos_albums() -> list[dict[str, Any]]:
        """List accessible Apple Photos albums through the macOS helper."""
        return context.photos.albums()

    @mcp.tool()
    def list_photos_assets(album_id: str | None = None) -> list[dict[str, Any]]:
        """List accessible Apple Photos assets, optionally within an album."""
        return context.photos.assets(album_id)

    @mcp.tool()
    def link_photos_asset(
        receipt_id: str, asset_id: str, mode: str = "managed_copy"
    ) -> dict[str, Any]:
        """Link or import an Apple Photos asset into a receipt."""
        attachment = context.photos.link_asset(receipt_id, asset_id, mode)
        log_action(context.workspace, "link photo asset", f"receipt {receipt_id}, asset {asset_id}", channel="MCP",
                  link=f"/receipts/{receipt_id}")
        return {"id": attachment.id, "kind": attachment.kind, "path": attachment.path}

    @mcp.tool()
    def link_photos_album(
        receipt_id: str, album_id: str, mode: str = "dynamic"
    ) -> dict[str, Any]:
        """Attach an Apple Photos album dynamically or as an asset-ID snapshot."""
        attachment = context.photos.link_album(receipt_id, album_id, mode)
        log_action(context.workspace, "link photo album", f"receipt {receipt_id}, album {album_id}", channel="MCP",
                  link=f"/receipts/{receipt_id}")
        return {"id": attachment.id, "kind": attachment.kind, "mode": mode}

    return mcp

