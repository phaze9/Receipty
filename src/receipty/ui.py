from __future__ import annotations

import json
from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .service import DELETE_RETENTION_DAYS, coerce_tag_list
from .amounts import amount_summary, format_amount, format_money, normalize_amount, normalize_currency, parse_amount
from .database import session_scope
from .receipt_log import format_fields, log_action
from .photos import PhotosUnavailable
from .schemas import ReceiptCreate, ReceiptPatch


templates = Jinja2Templates(directory=str(__import__("pathlib").Path(__file__).parent / "templates"))
templates.env.filters["amount"] = format_amount
templates.env.filters["money"] = format_money
templates.env.filters["tag_list"] = coerce_tag_list


def router() -> APIRouter:
    ui = APIRouter()

    @ui.get("/", response_class=HTMLResponse)
    def index(
        request: Request,
        query: str | None = None,
        state: str = "",
        sort: str | None = None,
        direction: str | None = None,
        tag: str | None = None,
    ):
        ctx = request.app.state.context
        if sort not in ("date", "title"):
            sort, direction = None, None
        if sort and direction not in ("asc", "desc"):
            direction = "desc" if sort == "date" else "asc"
        if sort and not direction:
            direction = "desc" if sort == "date" else "asc"
        tag = tag.strip().lower() if tag and tag.strip() else None
        with session_scope(ctx.sessions) as session:
            list_args = dict(
                query=query, state=state or None, sort=sort,
                direction=direction or "asc", exclude_deleted=not state,
            )
            receipts = ctx.service.list(session, tags=[tag] if tag else None, **list_args)
            counts = ctx.service.tag_counts(session)
            params = {"state": state}
            if query:
                params["query"] = query
            if tag:
                params["tag"] = tag
            def href(field, dir):
                return "/?" + urlencode({**params, "sort": field, "direction": dir})
            def tag_href(item_tag):
                merged = {**params, "tag": None if tag == item_tag else item_tag}
                return "/?" + urlencode({k: v for k, v in merged.items() if v is not None})
            tag_items = [
                {"tag": item["tag"], "count": item["count"], "href": tag_href(item["tag"])}
                for item in counts
            ]
            # "all" chip: receipts visible without any tag filter; clicking clears the tag.
            all_count = len(receipts) if not tag else len(ctx.service.list(session, tags=None, **list_args))
            all_href = "/?" + urlencode({k: v for k, v in params.items() if v is not None and k != "tag"})
            amount_total = amount_summary(receipts) if ctx.workspace.show_amount else None
            return templates.TemplateResponse(
                request,
                "index.html",
                {
                    "receipts": receipts, "query": query or "", "state": state,
                    "sort": sort, "direction": direction, "tag": tag,
                    "tag_items": tag_items,
                    "all_count": all_count, "all_href": all_href,
                    "show_amount": ctx.workspace.show_amount,
                    "amount_total": amount_total,
                    "workspace_name": ctx.workspace.name,
                    "theme": ctx.workspace.theme,
                    "href_date": href("date", "asc" if sort == "date" and direction == "desc" else "desc"),
                    "href_title": href("title", "desc" if sort == "title" and direction == "asc" else "asc"),
                },
            )

    @ui.post("/receipts")
    def create(request: Request, title: str = Form(""), date: str = Form(""), description: str = Form(""), tags: str = Form("")):
        ctx = request.app.state.context
        fields = {}
        if title:
            fields["title"] = title
        if date:
            fields["date"] = date
        if description:
            fields["description"] = description
        if tags:
            fields["tags"] = tags.split(",")
        try:
            with session_scope(ctx.sessions) as session:
                receipt = ctx.service.create(session, ReceiptCreate(fields=fields))
                receipt_id = receipt.id
                stored_fields = dict(receipt.fields)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        log_action(
            ctx.workspace, "create receipt", f"{receipt_id}: {format_fields(stored_fields)}",
            link=f"{str(request.base_url).rstrip('/')}/receipts/{receipt_id}",
        )
        return RedirectResponse(f"/receipts/{receipt_id}", status_code=303)

    @ui.get("/receipts/{receipt_id}", response_class=HTMLResponse)
    def detail(request: Request, receipt_id: str):
        ctx = request.app.state.context
        with session_scope(ctx.sessions) as session:
            receipt = ctx.service.get(session, receipt_id)
            extras = {k: v for k, v in receipt.fields.items() if k not in ("title", "date", "description", "tags", "amount", "currency")}
            current_tags = coerce_tag_list(receipt.fields.get("tags"))
            tags_label = ", ".join(current_tags)
            # The detail tag editor reuses the overview tag bar: every
            # workspace tag with its count, plus tags this receipt carries
            # that the counts miss (legacy shapes), so no tag is lost on save.
            tag_items = ctx.service.tag_counts(session)
            listed = {item["tag"] for item in tag_items}
            tag_items += [{"tag": tag, "count": 0} for tag in current_tags if tag not in listed]
            raw_amount = receipt.fields.get("amount")
            parsed_amount = parse_amount(raw_amount)
            if parsed_amount is not None:
                amount_value = str(parsed_amount)
                amount_label = format_amount(parsed_amount, receipt.fields.get("currency"))
            elif raw_amount is None:
                amount_value = amount_label = ""
            else:
                # Legacy junk stays visible verbatim so it can be corrected or cleared.
                amount_value = amount_label = str(raw_amount)
            raw_currency = receipt.fields.get("currency")
            if raw_currency is None:
                currency_value = ""
            else:
                try:
                    currency_value = normalize_currency(raw_currency)
                except ValueError:
                    # Legacy junk stays visible verbatim so it can be corrected or cleared.
                    currency_value = str(raw_currency)
            return templates.TemplateResponse(
                request,
                "detail.html",
                {
                    "receipt": receipt,
                    "title": receipt.fields.get("title", ""),
                    "date": receipt.fields.get("date", ""),
                    "description": receipt.fields.get("description", ""),
                    "tags_label": tags_label,
                    "tag_items": tag_items,
                    "current_tags": current_tags,
                    "amount_value": amount_value,
                    "amount_label": amount_label,
                    "currency_value": currency_value,
                    "fields_json": json.dumps(extras, indent=2),
                    "purgeable": ctx.service.purgeable(receipt),
                    "retention_days": DELETE_RETENTION_DAYS,
                    "workspace_name": ctx.workspace.name,
                    "theme": ctx.workspace.theme,
                },
            )

    @ui.post("/receipts/{receipt_id}")
    def update(
        request: Request,
        receipt_id: str,
        title: str = Form(""),
        date: str = Form(""),
        description: str = Form(""),
        tags: str = Form(""),
        amount: str = Form(""),
        currency: str = Form(""),
        fields_json: str = Form(...),
        state: str = Form(...),
    ):
        try:
            extras = json.loads(fields_json)
            if not isinstance(extras, dict):
                raise ValueError("Fields must be a JSON object")
            amount_value = normalize_amount(amount) if amount.strip() else None
            currency_value = normalize_currency(currency) if currency.strip() else None
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        extras.pop("title", None)
        extras.pop("date", None)
        extras.pop("description", None)
        extras.pop("tags", None)
        extras.pop("amount", None)
        extras.pop("currency", None)
        fields = {**extras, "title": title, "date": date}
        if description:
            fields["description"] = description
        if tags:
            fields["tags"] = tags.split(",")
        if amount_value is not None:
            fields["amount"] = amount_value
        if currency_value is not None:
            fields["currency"] = currency_value
        ctx = request.app.state.context
        try:
            with session_scope(ctx.sessions) as session:
                patched = ctx.service.patch(session, receipt_id, ReceiptPatch(fields=fields, state=state))
                stored_fields = dict(patched.fields)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        log_action(
            ctx.workspace, "update receipt", f"{receipt_id}: {format_fields(stored_fields)}",
            link=f"{str(request.base_url).rstrip('/')}/receipts/{receipt_id}",
        )
        return RedirectResponse(f"/receipts/{receipt_id}", status_code=303)

    @ui.post("/receipts/{receipt_id}/purge")
    def purge(request: Request, receipt_id: str):
        ctx = request.app.state.context
        try:
            with session_scope(ctx.sessions) as session:
                ctx.service.purge(session, receipt_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        log_action(
            ctx.workspace, "purge receipt", receipt_id,
            link=f"{str(request.base_url).rstrip('/')}/receipts/{receipt_id}",
        )
        return RedirectResponse("/", status_code=303)

    @ui.get("/photos", response_class=HTMLResponse)
    def photos(request: Request, receipt_id: str | None = None, album_id: str | None = None):
        return render_photos(request, receipt_id, album_id)

    def render_photos(request: Request, receipt_id=None, album_id=None, error=None):
        ctx = request.app.state.context
        authorization = None
        albums = []
        assets = []
        try:
            authorization = ctx.photos.authorization()
            if authorization.get("status") in {"authorized", "limited"}:
                albums = ctx.photos.albums()
                if album_id:
                    assets = ctx.photos.assets(album_id)
        except PhotosUnavailable as exc:
            error = str(exc)
        return templates.TemplateResponse(
            request, "photos.html",
            {"authorization": authorization, "albums": albums, "assets": assets,
             "receipt_id": receipt_id, "error": error,
             "workspace_name": ctx.workspace.name, "theme": ctx.workspace.theme},
        )

    @ui.post("/photos/authorize")
    def authorize_photos(request: Request, receipt_id: str = Form("")):
        try:
            request.app.state.context.photos.request_authorization()
        except PhotosUnavailable as exc:
            return render_photos(request, receipt_id or None, error=str(exc))
        log_action(request.app.state.context.workspace, "authorize photos", receipt_id)
        target = "/photos"
        if receipt_id:
            target += "?" + urlencode({"receipt_id": receipt_id})
        return RedirectResponse(target, status_code=303)

    @ui.post("/receipts/{receipt_id}/photos/assets")
    def attach_photo_asset(
        request: Request, receipt_id: str, asset_id: str = Form(...), mode: str = Form("managed_copy")
    ):
        request.app.state.context.photos.link_asset(receipt_id, asset_id, mode)
        log_action(
            request.app.state.context.workspace, "attach photo asset", f"receipt {receipt_id}, asset {asset_id}",
            link=f"{str(request.base_url).rstrip('/')}/receipts/{receipt_id}",
        )
        return RedirectResponse(f"/receipts/{receipt_id}", status_code=303)

    @ui.post("/receipts/{receipt_id}/photos/albums")
    def attach_photo_album(
        request: Request, receipt_id: str, album_id: str = Form(...), mode: str = Form("dynamic")
    ):
        request.app.state.context.photos.link_album(receipt_id, album_id, mode)
        log_action(
            request.app.state.context.workspace, "attach photo album", f"receipt {receipt_id}, album {album_id}",
            link=f"{str(request.base_url).rstrip('/')}/receipts/{receipt_id}",
        )
        return RedirectResponse(f"/receipts/{receipt_id}", status_code=303)

    return ui

