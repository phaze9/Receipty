import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from receipty.app import create_app


def test_ui_create_and_list_show_date(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        response = client.post(
            "/receipts",
            data={"title": "Cafe", "date": "todo", "description": ""},
            follow_redirects=False,
        )
        assert response.status_code == 303
        list_page = client.get("/")
        assert list_page.status_code == 200
        assert "todo" in list_page.text
        assert "Workspace: workspace" in list_page.text
        detail_page = client.get(response.headers["location"])
        assert detail_page.status_code == 200
        assert 'name="date" value="todo"' in detail_page.text

        missing_date = client.post(
            "/receipts",
            data={"title": "No date", "date": "", "description": ""},
            follow_redirects=False,
        )
        assert missing_date.status_code == 400


def test_ui_sort_by_date_and_title(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        for title, date in [("Bravo", "2026-11-20"), ("Alpha", "2026-11-25"), ("Charlie", "todo")]:
            response = client.post(
                "/receipts",
                data={"title": title, "date": date, "description": ""},
                follow_redirects=False,
            )
            assert response.status_code == 303

        def card_titles(page_text):
            # Only the card list; the grid view repeats titles in overlays.
            cards = page_text.split('<section class="grid-view">')[0]
            return [line.split("</strong>")[0].split("<strong>")[1] for line in cards.splitlines() if "<strong>" in line]

        page = client.get("/", params={"state": "", "sort": "date", "direction": "desc"})
        assert card_titles(page.text) == ["Alpha", "Bravo", "Charlie"]

        page = client.get("/", params={"state": "", "sort": "title", "direction": "asc"})
        assert card_titles(page.text) == ["Alpha", "Bravo", "Charlie"]

        page = client.get("/", params={"state": "", "sort": "title", "direction": "desc"})
        assert card_titles(page.text) == ["Charlie", "Bravo", "Alpha"]

        # REST endpoint supports the same sort params.
        data = client.get("/api/v1/receipts", params={"state": "", "sort": "date", "direction": "asc"}).json()
        assert [item["fields"]["title"] for item in data] == ["Bravo", "Alpha", "Charlie"]
        bad = client.get("/api/v1/receipts", params={"sort": "bogus"})
        assert bad.status_code == 400


def test_state_select_submits_form_immediately(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        page = client.get("/", params={"sort": "date", "direction": "desc"})
        assert 'name="state" onchange="this.form.submit()"' in page.text
        assert 'type="hidden" name="sort" value="date"' in page.text
        assert 'type="hidden" name="direction" value="desc"' in page.text

        page = client.get("/", params={"state": "active"})
        assert 'name="state" onchange="this.form.submit()"' in page.text
        assert 'name="sort"' not in page.text


def test_ui_list_shows_description(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        response = client.post(
            "/receipts",
            data={"title": "Cafe", "date": "todo", "description": "Morning latte"},
            follow_redirects=False,
        )
        assert response.status_code == 303
        page = client.get("/")
        assert "Morning latte" in page.text


def test_all_view_hides_deleted_receipts(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/receipts",
            json={"fields": {"title": "Deleted One", "date": "2026-11-27"}},
        )
        receipt_id = created.json()["id"]
        assert client.patch(f"/api/v1/receipts/{receipt_id}", json={"state": "deleted"}).status_code == 200
        client.post("/api/v1/receipts", json={"fields": {"title": "Visible One", "date": "2026-11-27"}})

        page = client.get("/", params={"state": ""})
        assert "Deleted One" not in page.text
        assert "Visible One" in page.text

        page = client.get("/", params={"state": "deleted"})
        assert "Deleted One" in page.text
        assert "Visible One" not in page.text


def test_ui_grid_view_pdf_attachment_gets_thumbnail(tmp_path: Path):
    fitz = pytest.importorskip("fitz", reason="requires the documents extra (pymupdf)")
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/receipts", json={"fields": {"title": "Grid PDF", "date": "2026-12-27"}}
        )
        receipt_id = created.json()["id"]
        pdf_file = workspace / "receipt-files" / "receipt.pdf"
        pdf_file.parent.mkdir(parents=True, exist_ok=True)
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "Total THB 425")
        document.save(pdf_file)
        document.close()
        attached = client.post(
            f"/api/v1/receipts/{receipt_id}/attachments", json={"path": "receipt-files/receipt.pdf"}
        )
        assert attached.status_code == 200
        attachment_id = attached.json()["id"]
        assert app.state.context.worker.process_one()

        # The worker stored a thumbnail and the attachment is ready.
        receipt = client.get(f"/api/v1/receipts/{receipt_id}").json()
        attachment = receipt["attachments"][0]
        assert attachment["status"] == "ready"
        assert attachment["provider_metadata"].get("thumbnail", "").endswith(".jpg")

        # The thumbnail endpoint serves the rendered first page.
        thumbnail = client.get(f"/api/v1/attachments/{attachment_id}/thumbnail")
        assert thumbnail.status_code == 200
        assert thumbnail.headers["content-type"] == "image/jpeg"
        assert thumbnail.content[:2] == b"\xff\xd8"

        # The grid view uses the thumbnail endpoint instead of a placeholder.
        page_html = client.get("/", params={"state": ""})
        assert f"/api/v1/attachments/{attachment_id}/thumbnail" in page_html.text


def test_ui_grid_view_renders_tiles_alongside_list(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        # Receipt with an image attachment -> thumbnail via the content endpoint.
        created = client.post(
            "/api/v1/receipts", json={"fields": {"title": "Grid Image", "date": "2026-12-27"}}
        )
        image_id = created.json()["id"]
        image_file = workspace / "receipt-files" / "scan.png"
        image_file.parent.mkdir(parents=True, exist_ok=True)
        image_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        attached = client.post(
            f"/api/v1/receipts/{image_id}/attachments", json={"path": "receipt-files/scan.png"}
        )
        assert attached.status_code == 200
        attachment_id = attached.json()["id"]

        # Receipt with a non-image attachment -> placeholder with the file name.
        text_created = client.post(
            "/api/v1/receipts", json={"fields": {"title": "Grid Text", "date": "todo"}}
        )
        text_id = text_created.json()["id"]
        (workspace / "receipt-files" / "note.txt").write_text("hello")
        assert client.post(
            f"/api/v1/receipts/{text_id}/attachments", json={"path": "receipt-files/note.txt"}
        ).status_code == 200

        # Receipt without attachments -> "No attachment" placeholder.
        client.post("/api/v1/receipts", json={"fields": {"title": "Grid Empty", "date": "todo"}})

        page = client.get("/", params={"state": ""})
        assert page.status_code == 200
        # The grid section follows the card list in the DOM; CSS places it
        # beside the list on wide viewports and below it on narrow ones.
        assert page.text.index('<section class="cards">') < page.text.index('<section class="grid-view">')
        assert 'class="grid-tile" data-receipt="' + image_id in page.text
        assert f"/api/v1/attachments/{attachment_id}/content" in page.text
        assert "Grid Image" in page.text
        assert "2026-12-27" in page.text
        assert "note.txt" in page.text
        assert "No attachment" in page.text
        # Resize handle and persisted-size script are present.
        assert "grid-resize" in page.text
        assert "/static/grid-view.js" in page.text
        js = client.get("/static/grid-view.js")
        assert js.status_code == 200


def test_ui_static_cache_header_follows_workspace_setting(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        # Default: static assets are marked no-cache so edits show up on reload.
        response = client.get("/static/grid-view.js")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"
        # Non-static responses are untouched.
        assert "cache-control" not in client.get("/").headers

        # "static_cache": true re-enables caching; the setting is read per
        # request, so the toggle takes effect without a server restart.
        config = workspace / ".receipty" / "workspace.json"
        data = json.loads(config.read_text(encoding="utf-8"))
        data["static_cache"] = True
        config.write_text(json.dumps(data), encoding="utf-8")
        response = client.get("/static/grid-view.js")
        assert response.status_code == 200
        assert "cache-control" not in response.headers
