from __future__ import annotations

import mimetypes
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import String, case, cast, func, or_, select, text
from sqlalchemy.orm import Session, selectinload, sessionmaker

from .amounts import normalize_amount, normalize_currency
from .extraction import file_identity
from .models import Attachment, Job, Receipt
from .schemas import ReceiptCreate, ReceiptPatch
from .workspace import Workspace

DELETE_RETENTION_DAYS = 30


class NotFoundError(LookupError):
    pass


def require_title(fields: dict) -> None:
    title = fields.get("title") if isinstance(fields, dict) else None
    if not isinstance(title, str) or not title.strip():
        raise ValueError("title is required and must be a non-empty string")


def require_date(fields: dict) -> None:
    date = fields.get("date") if isinstance(fields, dict) else None
    if not isinstance(date, str) or not date.strip():
        raise ValueError("date is required and must be a non-empty string (use \"todo\" if unknown)")


def normalize_tag_list(value: object) -> list[str]:
    """Validate a tags value and return trimmed, lowercased, deduplicated tags."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError("tags must be a list of strings")
    tags: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError("tags must be a list of strings")
        tag = item.strip().lower()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def coerce_tag_list(*values: object) -> list[str]:
    """Leniently normalize tag values, ignoring entries that are not strings."""
    tags: list[str] = []
    for value in values:
        if isinstance(value, str):
            value = [value]
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    tag = item.strip().lower()
                    if tag and tag not in tags:
                        tags.append(tag)
    return tags


def with_normalized_fields(fields: dict) -> dict:
    """Return a copy of fields with tags, amount and currency validated and normalized."""
    fields = dict(fields)
    if "tags" in fields:
        tags = normalize_tag_list(fields.pop("tags"))
        if tags:
            fields["tags"] = tags
    if "amount" in fields:
        fields["amount"] = normalize_amount(fields.pop("amount"))
    if "currency" in fields:
        currency = normalize_currency(fields.pop("currency"))
        if currency:
            fields["currency"] = currency
    return fields


class ReceiptService:
    def __init__(self, workspace: Workspace, sessions: sessionmaker[Session]):
        self.workspace = workspace
        self.sessions = sessions

    @staticmethod
    def _receipt_query():
        return select(Receipt).options(selectinload(Receipt.attachments))

    def get(self, session: Session, receipt_id: str) -> Receipt:
        receipt = session.scalar(self._receipt_query().where(Receipt.id == receipt_id))
        if not receipt:
            raise NotFoundError(f"Receipt not found: {receipt_id}")
        return receipt

    def create(self, session: Session, body: ReceiptCreate, *, origin: str = "manual") -> Receipt:
        require_title(body.fields)
        require_date(body.fields)
        receipt = Receipt(state=body.state, origin=origin, fields=with_normalized_fields(body.fields))
        session.add(receipt)
        session.flush()
        return receipt

    def patch(self, session: Session, receipt_id: str, body: ReceiptPatch) -> Receipt:
        receipt = self.get(session, receipt_id)
        if receipt.state == "deleted":
            raise ValueError("Deleted receipts are read-only; purge them to remove permanently")
        if body.fields is not None:
            require_title(body.fields)
            require_date(body.fields)
            receipt.fields = with_normalized_fields(body.fields)
        if body.state is not None:
            if body.state == "deleted" and receipt.state != "deleted":
                receipt.deleted_at = datetime.now(timezone.utc)
            elif body.state != "deleted":
                receipt.deleted_at = None
            receipt.state = body.state
        session.flush()
        return receipt

    def add_tag(self, session: Session, receipt_id: str, tag: str) -> tuple[Receipt, bool]:
        """Add one tag to a receipt, preserving all other fields.

        Returns (receipt, added); added is False when the receipt already
        carried the tag (case-insensitive), in which case nothing is written.
        """
        receipt = self.get(session, receipt_id)
        current = coerce_tag_list(receipt.fields.get("tags"))
        normalized = normalize_tag_list(tag)
        if not normalized:
            raise ValueError("tag must be a non-empty string")
        if normalized[0] in current:
            return receipt, False
        fields = {**dict(receipt.fields), "tags": current + normalized}
        return self.patch(session, receipt_id, ReceiptPatch(fields=fields)), True

    def purge(self, session: Session, receipt_id: str) -> None:
        receipt = self.get(session, receipt_id)
        if receipt.state != "deleted":
            raise ValueError("Only deleted receipts can be purged")
        if receipt.deleted_at is not None:
            deleted_at = receipt.deleted_at
            if deleted_at.tzinfo is None:
                deleted_at = deleted_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - deleted_at < timedelta(days=DELETE_RETENTION_DAYS):
                raise ValueError(
                    f"Receipt must stay in deleted state for {DELETE_RETENTION_DAYS} days before purging"
                )
        attachment_ids = [a.id for a in receipt.attachments]
        for attachment_id in attachment_ids:
            for job in session.scalars(select(Job).where(Job.attachment_id == attachment_id)):
                session.delete(job)
        session.delete(receipt)
        session.flush()

    def purgeable(self, receipt: Receipt) -> bool:
        if receipt.state != "deleted":
            return False
        if receipt.deleted_at is None:
            return True
        deleted_at = receipt.deleted_at
        if deleted_at.tzinfo is None:
            deleted_at = deleted_at.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - deleted_at >= timedelta(days=DELETE_RETENTION_DAYS)

    def list(
        self, session: Session, *, query: str | None = None, state: str | None = None,
        field_filters: dict[str, Any] | None = None, tags: list[str] | None = None,
        offset: int = 0, limit: int = 50,
        sort: str | None = None, direction: str = "asc", exclude_deleted: bool = False,
    ) -> list[Receipt]:
        if sort is not None and sort not in ("date", "title"):
            raise ValueError("sort must be 'date' or 'title'")
        if direction not in ("asc", "desc"):
            raise ValueError("direction must be 'asc' or 'desc'")
        statement = self._receipt_query()
        if sort:
            key = Receipt.fields[sort].as_string()
            if sort == "date":
                # Pin "todo" dates last regardless of direction.
                statement = statement.order_by(
                    case((key == "todo", 1), else_=0),
                    key.asc() if direction == "asc" else key.desc(),
                )
            else:
                statement = statement.order_by(
                    key.asc() if direction == "asc" else key.desc()
                )
        else:
            statement = statement.order_by(Receipt.updated_at.desc())
        if state:
            statement = statement.where(Receipt.state == state)
        elif exclude_deleted:
            statement = statement.where(Receipt.state != "deleted")
        for key, value in (field_filters or {}).items():
            statement = statement.where(Receipt.fields[key].as_string() == str(value))
        for index, raw_tag in enumerate(tags or []):
            tag = raw_tag.strip().lower()
            if not tag:
                continue
            tag_rows = func.json_each(
                cast(Receipt.fields, String), "$.tags"
            ).table_valued("value", name=f"tag_filter_{index}")
            statement = statement.where(
                select(tag_rows.c.value)
                .where(func.lower(tag_rows.c.value) == tag)
                .exists()
            )
        if query:
            pattern = f"%{query}%"
            statement = statement.where(
                or_(
                    cast(Receipt.fields, String).ilike(pattern),
                    Receipt.attachments.any(Attachment.name.ilike(pattern)),
                    Receipt.attachments.any(Attachment.extracted_text.ilike(pattern)),
                )
            )
        statement = statement.offset(offset).limit(limit)
        return list(session.scalars(statement))

    def tag_counts(self, session: Session) -> list[dict[str, int]]:
        """Count non-deleted receipts per tag, most used first."""
        statement = text(
            "SELECT lower(je.value) AS tag, count(*) AS count "
            "FROM receipts, json_each(receipts.fields, '$.tags') AS je "
            "WHERE receipts.state != 'deleted' "
            "GROUP BY lower(je.value) "
            "ORDER BY count(*) DESC, lower(je.value)"
        )
        return [
            {"tag": row.tag, "count": row.count}
            for row in session.execute(statement)
            if isinstance(row.tag, str) and row.tag
        ]

    def attach_file(self, session: Session, receipt_id: str, path: str | Path) -> Attachment:
        receipt = self.get(session, receipt_id)
        relative = self.workspace.relative_path(path)
        absolute = self.workspace.absolute_path(relative)
        if not absolute.is_file():
            raise FileNotFoundError(absolute)
        existing = session.scalar(select(Attachment).where(Attachment.path == relative))
        if existing:
            if existing.receipt_id != receipt.id:
                raise ValueError("File is already attached to another receipt")
            return existing
        attachment = Attachment(
            receipt_id=receipt.id,
            kind="file",
            path=relative,
            name=absolute.name,
            media_type=mimetypes.guess_type(absolute.name)[0],
            size=absolute.stat().st_size,
            file_identity=file_identity(absolute),
            status="pending",
        )
        session.add(attachment)
        session.flush()
        session.add(Job(attachment_id=attachment.id))
        return attachment

    def discover_file(self, session: Session, path: Path) -> Receipt | None:
        relative = self.workspace.relative_path(path)
        if session.scalar(select(Attachment.id).where(Attachment.path == relative)):
            return None
        identity = file_identity(path)
        missing = session.scalar(
            select(Attachment).where(
                Attachment.file_identity == identity, Attachment.status == "missing"
            )
        )
        if missing:
            missing.path = relative
            missing.name = path.name
            missing.status = "pending"
            missing.error = None
            session.add(Job(attachment_id=missing.id))
            return self.get(session, missing.receipt_id)
        receipt = self.create(
            session,
            ReceiptCreate(fields={"title": path.stem, "date": "todo"}, state="draft"),
            origin="watcher",
        )
        self.attach_file(session, receipt.id, path)
        return receipt

    def merge(self, session: Session, source_ids: list[str], target_id: str | None = None) -> Receipt:
        unique = list(dict.fromkeys(source_ids))
        if target_id and target_id not in unique:
            unique.insert(0, target_id)
        if len(unique) < 2:
            raise ValueError("At least two receipts are required")
        target = self.get(session, target_id or unique[0])
        for source_id in unique:
            if source_id == target.id:
                continue
            source = self.get(session, source_id)
            for attachment in list(source.attachments):
                attachment.receipt_id = target.id
            merged = dict(source.fields)
            merged.update(target.fields)
            # Tags union across merged receipts instead of target-wins replacement.
            tags = coerce_tag_list(target.fields.get("tags"), source.fields.get("tags"))
            if tags:
                merged["tags"] = tags
            target.fields = merged
            source.state = "archived"
        require_title(target.fields)
        require_date(target.fields)
        session.flush()
        return self.get(session, target.id)

    def reconcile(self, session: Session) -> None:
        for attachment in session.scalars(
            select(Attachment).where(Attachment.kind == "file", Attachment.path.is_not(None))
        ):
            path = self.workspace.absolute_path(attachment.path)
            if not path.is_file() and attachment.status != "missing":
                attachment.status = "missing"
                attachment.error = "File is missing"

    def backfill_required_fields(self, session: Session) -> int:
        changed = 0
        for receipt in session.scalars(self._receipt_query()):
            fields = dict(receipt.fields or {})
            title = fields.get("title")
            description = fields.get("description")
            was_changed = False
            if not (isinstance(title, str) and title.strip()):
                fields["title"] = (
                    description if isinstance(description, str) and description.strip() else None
                ) or (receipt.attachments[0].name if receipt.attachments else None) or "Untitled receipt"
                title = fields["title"]
                was_changed = True
            if (
                isinstance(description, str)
                and description.strip()
                and description.strip().lower() == title.strip().lower()
            ):
                del fields["description"]
                was_changed = True
            date = fields.get("date")
            if not (isinstance(date, str) and date.strip()):
                fields["date"] = "todo"
                was_changed = True
            if was_changed:
                receipt.fields = fields
                changed += 1
        if changed:
            session.flush()
        return changed

    def workspace_info(self, session: Session) -> dict[str, Any]:
        return {
            "root": str(self.workspace.root),
            "database": str(self.workspace.database),
            "receipt_files": str(self.workspace.receipt_files),
            "receipts": len(list(session.scalars(select(Receipt.id)))),
            "pending_jobs": len(list(session.scalars(select(Job.id).where(Job.state == "queued")))),
        }

