from pathlib import Path

from fastapi.testclient import TestClient

from receipty.app import create_app
from receipty.database import session_scope
from receipty.models import Receipt


def _create(client: TestClient, fields: dict) -> dict:
    response = client.post("/api/v1/receipts", json={"fields": fields})
    assert response.status_code == 201, response.text
    return response.json()


def _ids(client: TestClient):
    def ids(params):
        return [item["id"] for item in client.get("/api/v1/receipts", params=params).json()]
    return ids


def test_create_and_patch_normalize_tags(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "T", "date": "todo", "tags": [" Food ", "FOOD", "travel"]})
        assert receipt["fields"]["tags"] == ["food", "travel"]

        receipt = _create(client, {"title": "T2", "date": "todo", "tags": "food"})
        assert receipt["fields"]["tags"] == ["food"]

        receipt = _create(client, {"title": "T3", "date": "todo", "tags": []})
        assert "tags" not in receipt["fields"]
        receipt = _create(client, {"title": "T4", "date": "todo", "tags": ["", "  "]})
        assert "tags" not in receipt["fields"]

        for bad in (5, ["ok", 3], {"a": 1}):
            response = client.post("/api/v1/receipts", json={"fields": {"title": "T5", "date": "todo", "tags": bad}})
            assert response.status_code == 400, bad

        # Patch replaces the whole fields object; tags are normalized on write.
        patched = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo", "tags": ["New", " new "]}},
        )
        assert patched.status_code == 200
        assert patched.json()["fields"]["tags"] == ["new"]

        # Omitting tags in a full fields replacement drops them.
        patched = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo"}},
        )
        assert patched.status_code == 200
        assert "tags" not in patched.json()["fields"]

        bad = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo", "tags": [None]}},
        )
        assert bad.status_code == 400


def test_rest_tag_filter_and_tag_counts(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        a = _create(client, {"title": "A", "date": "todo", "tags": ["food", "travel"]})
        b = _create(client, {"title": "B", "date": "todo", "tags": ["food"]})
        _create(client, {"title": "C", "date": "todo"})
        deleted = _create(client, {"title": "D", "date": "todo", "tags": ["food"]})
        assert client.patch(f"/api/v1/receipts/{deleted['id']}", json={"state": "deleted"}).status_code == 200

        ids = _ids(client)
        # Unsorted listing has no guaranteed order; compare as sets.
        assert set(ids({"tag": "food"})) == {a["id"], b["id"]}
        assert ids({"tag": ["food", "travel"]}) == [a["id"]]  # AND semantics
        assert set(ids({"tag": "FOOD"})) == {a["id"], b["id"]}  # case-insensitive
        assert ids({"tag": "nonexistent"}) == []
        assert ids({"state": "deleted", "tag": "food"}) == [deleted["id"]]

        counts = client.get("/api/v1/tags").json()
        # Deleted receipts are excluded; most used first, then alphabetical.
        assert counts == [{"tag": "food", "count": 2}, {"tag": "travel", "count": 1}]


def test_ui_tag_bar_quick_create_and_filter(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        created = client.post(
            "/receipts",
            data={"title": "Groceries", "date": "todo", "tags": "Food, Travel"},
            follow_redirects=False,
        )
        assert created.status_code == 303
        _create(client, {"title": "Flight", "date": "todo", "tags": ["travel"]})

        page = client.get("/").text
        assert "tag-bar" in page
        assert "food (1)" in page and "travel (2)" in page  # sorted by count desc
        assert "tag-chip" in page  # chips rendered on cards
        assert 'name="tags"' in page  # quick-create tags input

        # "all" chip leads the bar and is selected by default.
        all_line = next(line for line in page.splitlines() if ">all (" in line)
        assert 'class="active"' in all_line
        food_line = next(line for line in page.splitlines() if ">food (" in line)
        assert page.index(all_line) < page.index(food_line)
        assert page.index("all (") < page.index("food (")  # "all" renders before any tag

        filtered = client.get("/", params={"tag": "food"}).text
        assert "Groceries" in filtered
        assert "Flight" not in filtered
        assert '<input type="hidden" name="tag" value="food">' in filtered
        assert 'class="active" href=' in filtered  # active tag chip

        # The bar offers a text field to create a new tag.
        assert 'class="tag-create"' in page
        assert 'placeholder="new tag"' in page
        assert "/static/tag-create.js" in page

        # Selecting a tag deselects "all"; its href clears the tag filter.
        filtered_all_line = next(line for line in filtered.splitlines() if ">all (" in line)
        assert 'class="active"' not in filtered_all_line
        assert "tag=" not in filtered_all_line
        # "all" counts unfiltered receipts (Groceries + Flight), not the tagged ones.
        assert "all (2)" in filtered

        # Tag survives a state switch through the search form.
        switched = client.get("/", params={"tag": "food", "state": "active"}).text
        assert '<input type="hidden" name="tag" value="food">' in switched
        switched_all_line = next(line for line in switched.splitlines() if ">all (" in line)
        assert "tag=" not in switched_all_line
        assert "state=active" in switched_all_line  # other filters preserved

        # Clicking the active chip clears the filter.
        page_with_tag = client.get("/", params={"tag": "food"}).text
        active_line = next(
            line for line in page_with_tag.splitlines() if 'class="active"' in line and ">food" in line
        )
        active_href = active_line.split('href="', 1)[1].split('"', 1)[0]
        assert "tag=" not in active_href  # scoped to the href: data-tag aside, it clears the filter


def test_ui_card_tags_render_right_aligned_beside_text_or_attachment(tmp_path: Path):
    # Tag chips render right-aligned on a .card-line row: on the description
    # line when there is one, else beside the first attachment, else alone.
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        _create(
            client,
            {"title": "Described", "date": "todo", "description": "Hotel stay", "tags": ["stay"]},
        )
        attached = _create(client, {"title": "Attached", "date": "todo", "tags": ["scan"]})
        files = tmp_path / "workspace" / "receipt-files"
        files.mkdir(parents=True, exist_ok=True)
        (files / "scan.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        attachment = client.post(
            f"/api/v1/receipts/{attached['id']}/attachments", json={"path": "receipt-files/scan.png"}
        ).json()
        _create(client, {"title": "Bare", "date": "todo", "tags": ["bare"]})
        _create(client, {"title": "No Tags", "date": "todo", "description": "Plain text"})

        page = client.get("/", params={"state": ""}).text
        assert (
            '<div class="card-line"><small class="card-desc">Hotel stay</small>'
            '<small class="card-tags"><span class="tag-chip">stay</span></small></div>' in page
        )
        assert (
            f'<div class="card-line"><small>{attachment["name"]} — {attachment["status"]}</small>'
            '<small class="card-tags"><span class="tag-chip">scan</span></small></div>' in page
        )
        assert (
            '<div class="card-line"><small class="card-tags"><span class="tag-chip">bare</span></small></div>'
            in page
        )
        # A description without tags renders as a plain line, no chip row.
        assert '<div class="card-line"><small class="card-desc">Plain text</small></div>' in page


def test_ui_tag_bar_renders_without_tags(tmp_path: Path):
    # A fresh workspace has no tags and no receipts, but the bar (and its
    # create field) must still render so the first tag can be created.
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        page = client.get("/").text
        assert "tag-bar" in page
        assert 'class="tag-create"' in page
        assert ">all (" not in page  # nothing to count yet


def test_ui_editor_tags_field(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "Latte", "date": "todo", "tags": ["food"], "vendor": "Lotus"})
        page = client.get(f"/receipts/{receipt['id']}").text
        assert 'name="tags" value="food"' in page
        textarea = page.split('<textarea name="fields_json" rows="10">', 1)[1].split("</textarea>", 1)[0]
        assert '"tags"' not in textarea  # tags no longer live in the JSON textarea

        updated = client.post(
            f"/receipts/{receipt['id']}",
            data={
                "title": "Latte",
                "date": "todo",
                "description": "",
                "tags": "Drinks, Cafe",
                "fields_json": '{"vendor": "Lotus"}',
                "state": "draft",
            },
            follow_redirects=False,
        )
        assert updated.status_code == 303
        after = client.get(f"/api/v1/receipts/{receipt['id']}").json()
        assert after["fields"]["tags"] == ["drinks", "cafe"]
        assert after["fields"]["vendor"] == "Lotus"  # unrelated fields preserved

        # Clearing the tags input removes tags; empty input does not break save.
        client.post(
            f"/receipts/{receipt['id']}",
            data={
                "title": "Latte",
                "date": "todo",
                "description": "",
                "tags": "",
                "fields_json": '{"vendor": "Lotus"}',
                "state": "draft",
            },
            follow_redirects=False,
        )
        after = client.get(f"/api/v1/receipts/{receipt['id']}").json()
        assert "tags" not in after["fields"]


def test_ui_editor_tag_bar(tmp_path: Path):
    """The detail editor replaces the comma-separated field with the tag bar."""
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "Latte", "date": "todo", "tags": ["food"]})
        _create(client, {"title": "Flight", "date": "todo", "tags": ["travel"]})
        page = client.get(f"/receipts/{receipt['id']}").text
        assert "Tags (comma-separated)" not in page
        assert "tag-editor-bar" in page
        # Every workspace tag is a chip with its count; the tags the receipt
        # carries render selected.
        food_line = next(line for line in page.splitlines() if 'data-tag="food"' in line)
        travel_line = next(line for line in page.splitlines() if 'data-tag="travel"' in line)
        assert 'class="tag-toggle active"' in food_line
        assert 'class="tag-toggle"' in travel_line
        assert "food (1)" in page and "travel (1)" in page
        # The selection lives in a hidden input under the name the server
        # already parses; the editor script is served.
        assert '<input type="hidden" name="tags" value="food">' in page
        assert "/static/tag-editor.js" in page
        assert client.get("/static/tag-editor.js").status_code == 200
        # The field at the bar's end adds tags that exist nowhere yet.
        assert 'class="tag-editor-new"' in page

        # A receipt without tags: nothing selected, empty selection.
        plain = _create(client, {"title": "Plain", "date": "todo"})
        plain_page = client.get(f"/receipts/{plain['id']}").text
        assert '<input type="hidden" name="tags" value="">' in plain_page
        assert 'class="tag-toggle active"' not in plain_page


def test_legacy_tag_shapes_tolerated(tmp_path: Path):
    """Read paths must not break on legacy junk tags written before normalization."""
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        with session_scope(app.state.context.sessions) as session:
            legacy = Receipt(state="draft", origin="manual", fields={"title": "Legacy", "date": "todo", "tags": "Food"})
            junk = Receipt(state="draft", origin="manual", fields={"title": "Junk", "date": "todo", "tags": 5})
            session.add_all([legacy, junk])
            session.flush()
            legacy_id, junk_id = legacy.id, junk.id

        ids = [item["id"] for item in client.get("/api/v1/receipts", params={"tag": "food"}).json()]
        assert ids == [legacy_id]  # legacy string tag matches case-insensitively

        counts = {item["tag"]: item["count"] for item in client.get("/api/v1/tags").json()}
        assert counts.get("food") == 1
        assert "5" not in counts or counts["5"] == 1  # junk coerced to text, never crashes

        assert client.get(f"/receipts/{legacy_id}").status_code == 200
        assert client.get(f"/receipts/{junk_id}").status_code == 200
        assert client.get("/").status_code == 200  # card list renders tag chips safely


def test_add_tag_endpoint(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "Latte", "date": "todo", "tags": ["food"], "vendor": "Lotus"})
        rid = receipt["id"]

        # Adds and normalizes the tag, preserves unrelated fields.
        result = client.post(f"/api/v1/receipts/{rid}/tags", json={"tag": " TRAVEL "})
        assert result.status_code == 200
        fields = result.json()["fields"]
        assert fields["tags"] == ["food", "travel"]
        assert fields["vendor"] == "Lotus"

        # Idempotent: re-adding an existing tag changes nothing.
        again = client.post(f"/api/v1/receipts/{rid}/tags", json={"tag": "FOOD"})
        assert again.status_code == 200
        assert again.json()["fields"]["tags"] == ["food", "travel"]

        # A receipt without tags grows the field.
        plain = _create(client, {"title": "Plain", "date": "todo"})
        added = client.post(f"/api/v1/receipts/{plain['id']}/tags", json={"tag": "new"})
        assert added.status_code == 200
        assert added.json()["fields"]["tags"] == ["new"]

        # Blank tags are rejected; unknown receipts 404; non-string tags fail validation.
        assert client.post(f"/api/v1/receipts/{rid}/tags", json={"tag": "  "}).status_code == 400
        assert client.post("/api/v1/receipts/missing/tags", json={"tag": "x"}).status_code == 404
        assert client.post(f"/api/v1/receipts/{rid}/tags", json={"tag": 5}).status_code == 422

        # Deleted receipts stay read-only.
        deleted = _create(client, {"title": "Gone", "date": "todo"})
        assert client.patch(f"/api/v1/receipts/{deleted['id']}", json={"state": "deleted"}).status_code == 200
        assert client.post(f"/api/v1/receipts/{deleted['id']}/tags", json={"tag": "x"}).status_code == 400

        # The new tag shows up in the counts.
        counts = {item["tag"]: item["count"] for item in client.get("/api/v1/tags").json()}
        assert counts["travel"] == 1 and counts["new"] == 1


def test_ui_tag_drag_sources_and_targets(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        tagged = _create(client, {"title": "Groceries", "date": "todo", "tags": ["food"]})
        untagged = _create(client, {"title": "Flight", "date": "todo"})

        page = client.get("/").text
        # Tag bar chips are drag sources carrying their tag; "all" is not draggable.
        assert 'draggable="true" data-tag="food"' in page
        all_line = next(line for line in page.splitlines() if ">all (" in line)
        assert "draggable" not in all_line
        # Cards and grid tiles are drop targets with receipt id and current tags.
        assert f'data-receipt="{tagged["id"]}" data-tags="food"' in page
        assert f'data-receipt="{untagged["id"]}" data-tags=""' in page
        # The drag script is loaded and served.
        assert "/static/tag-drag.js" in page
        assert client.get("/static/tag-drag.js").status_code == 200


def test_merge_unions_tags(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        target = _create(client, {"title": "Target", "date": "todo", "tags": ["food"]})
        source = _create(client, {"title": "Source", "date": "todo", "tags": ["TRAVEL", "food"]})
        merged = client.post(
            "/api/v1/receipts/merge",
            json={"source_ids": [target["id"], source["id"]], "target_id": target["id"]},
        )
        assert merged.status_code == 200
        assert merged.json()["fields"]["tags"] == ["food", "travel"]