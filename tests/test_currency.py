import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from receipty.amounts import format_money, normalize_currency
from receipty.app import create_app
from receipty.database import session_scope
from receipty.models import Receipt


def _create(client: TestClient, fields: dict) -> dict:
    response = client.post("/api/v1/receipts", json={"fields": fields})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("THB", "THB"),
        ("thb", "THB"),
        (" thb ", "THB"),
        ("EUR", "EUR"),
        ("€", "€"),
        ("R$", "R$"),
        ("", ""),
        ("   ", ""),
    ],
)
def test_normalize_currency(value, expected):
    assert normalize_currency(value) == expected


@pytest.mark.parametrize("value", [None, 500, True, 50.5, [1], {"a": 1}])
def test_normalize_currency_rejects(value):
    with pytest.raises(ValueError):
        normalize_currency(value)


def test_format_money():
    assert format_money(500, "THB") == "500 THB"
    assert format_money(500) == "500"
    assert format_money(0, "THB") == "0 THB"
    # Currency shows on its own when the amount is missing or junk.
    assert format_money(None, "THB") == "THB"
    assert format_money("abc", "THB") == "THB"
    # Junk currency never crashes the display paths.
    assert format_money(None, 500) == ""
    assert format_money(500, 500) == "500"
    assert format_money(None) == ""
    assert format_money("abc") == ""


def test_create_and_patch_normalize_currency(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "T", "date": "todo", "amount": "1,000", "currency": " thb "})
        assert receipt["fields"]["currency"] == "THB"
        assert receipt["fields"]["amount"] == 1000

        for bad in (500, True, [1], None):
            response = client.post(
                "/api/v1/receipts", json={"fields": {"title": "T2", "date": "todo", "currency": bad}}
            )
            assert response.status_code == 400, bad

        # Empty or whitespace-only currency removes the field (like an empty tags list).
        receipt = _create(client, {"title": "T3", "date": "todo", "currency": "  "})
        assert "currency" not in receipt["fields"]

        # Patch replaces the whole fields object; currency is normalized on write.
        patched = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo", "currency": "eur"}},
        )
        assert patched.status_code == 200
        assert patched.json()["fields"]["currency"] == "EUR"

        # Omitting currency in a full fields replacement drops it.
        patched = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo"}},
        )
        assert patched.status_code == 200
        assert "currency" not in patched.json()["fields"]


def test_overview_shows_currency_without_amount(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        _create(client, {"title": "A", "date": "todo", "currency": "THB"})
        page = client.get("/").text
        assert "· THB ·" in page  # currency shows on the card even without an amount

        # The show_amount toggle hides currencies too (it gates all money display).
        config = app.state.context.workspace.config
        data = json.loads(config.read_text(encoding="utf-8"))
        data["show_amount"] = False
        config.write_text(json.dumps(data), encoding="utf-8")
        assert "THB" not in client.get("/").text


def test_overview_tolerates_legacy_junk_currency(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        with session_scope(app.state.context.sessions) as session:
            junk = Receipt(
                state="draft", origin="manual",
                fields={"title": "Junk", "date": "todo", "amount": 50, "currency": 500},
            )
            session.add(junk)
            session.flush()
            junk_id = junk.id

        # Legacy junk never crashes the overview or the totals.
        page = client.get("/")
        assert page.status_code == 200
        assert "50" in page.text

        # The editor keeps the junk value visible so it can be corrected.
        detail = client.get(f"/receipts/{junk_id}")
        assert detail.status_code == 200
        assert 'name="currency" value="500"' in detail.text


def test_detail_editor_currency_field(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "Latte", "date": "todo", "amount": 120, "currency": "THB", "vendor": "Lotus"})
        page = client.get(f"/receipts/{receipt['id']}").text
        assert 'name="currency" value="THB"' in page
        textarea = page.split('<textarea name="fields_json" rows="10">', 1)[1].split("</textarea>", 1)[0]
        assert '"currency"' not in textarea  # currency no longer lives in the JSON textarea

        updated = client.post(
            f"/receipts/{receipt['id']}",
            data={
                "title": "Latte",
                "date": "todo",
                "description": "",
                "tags": "",
                "amount": "120",
                "currency": " thb ",
                "fields_json": '{"vendor": "Lotus"}',
                "state": "draft",
            },
            follow_redirects=False,
        )
        assert updated.status_code == 303
        after = client.get(f"/api/v1/receipts/{receipt['id']}").json()
        assert after["fields"]["currency"] == "THB"
        assert after["fields"]["vendor"] == "Lotus"

        # Clearing the currency input removes the field.
        client.post(
            f"/receipts/{receipt['id']}",
            data={
                "title": "Latte",
                "date": "todo",
                "description": "",
                "tags": "",
                "amount": "120",
                "currency": "",
                "fields_json": '{"vendor": "Lotus"}',
                "state": "draft",
            },
            follow_redirects=False,
        )
        after = client.get(f"/api/v1/receipts/{receipt['id']}").json()
        assert "currency" not in after["fields"]


def test_readonly_detail_shows_currency_without_amount(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "Old", "date": "todo", "currency": "THB"})
        client.patch(f"/api/v1/receipts/{receipt['id']}", json={"state": "deleted"})
        page = client.get(f"/receipts/{receipt['id']}").text
        assert "<dt>Currency</dt><dd>THB</dd>" in page