import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from receipty.amounts import (
    DEFAULT_SHOW_AMOUNT,
    amount_summary,
    format_amount,
    normalize_amount,
    parse_amount,
    resolve_show_amount,
)
from receipty.app import create_app
from receipty.database import session_scope
from receipty.models import Receipt
from receipty.workspace import Workspace


def _create(client: TestClient, fields: dict) -> dict:
    response = client.post("/api/v1/receipts", json={"fields": fields})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (500, 500),
        (500.0, 500),  # whole floats become ints
        (500.5, 500.5),
        (-20, -20),
        (0, 0),
        ("500", 500),
        (" 42 ", 42),
        ("1,000", 1000),
        ("1,000,000.50", 1000000.5),
        ("87.50", 87.5),
        ("+7", 7),
    ],
)
def test_normalize_amount(value, expected):
    result = normalize_amount(value)
    assert result == expected
    assert type(result) is type(expected)


@pytest.mark.parametrize(
    "value",
    [None, "", "   ", "abc", "THB 500", "500 THB", "1,00", True, False, [500], {"a": 1}, float("nan"), float("inf")],
)
def test_normalize_amount_rejects(value):
    with pytest.raises(ValueError):
        normalize_amount(value)


def test_parse_amount_tolerates_junk():
    assert parse_amount(500) == 500
    assert parse_amount("1,000") == 1000
    assert parse_amount("abc") is None
    assert parse_amount(None) is None
    assert parse_amount(True) is None
    assert parse_amount({}) is None


def test_format_amount():
    assert format_amount(500) == "500"
    assert format_amount(1234) == "1,234"
    assert format_amount(1234.5) == "1,234.5"
    assert format_amount(0.5) == "0.5"
    assert format_amount(500, "THB") == "500 THB"
    assert format_amount(500, " thb ") == "500 thb"
    assert format_amount(500, "") == "500"
    assert format_amount(None) == ""
    assert format_amount("abc", "THB") == ""  # junk never crashes or clutters the UI


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, True),
        (False, False),
        (None, DEFAULT_SHOW_AMOUNT),
        ("false", DEFAULT_SHOW_AMOUNT),
        (0, DEFAULT_SHOW_AMOUNT),
    ],
)
def test_resolve_show_amount(value, expected):
    assert resolve_show_amount(value) is expected


class _Receipt:
    """Minimal receipt stand-in for summary tests."""

    def __init__(self, fields):
        self.fields = fields


def test_amount_summary_groups_by_currency():
    receipts = [
        _Receipt({"amount": 500, "currency": "THB"}),
        _Receipt({"amount": 25, "currency": "THB"}),
        _Receipt({"amount": 10, "currency": "EUR"}),
        _Receipt({"amount": "7", "currency": "THB"}),
        _Receipt({"title": "no amount"}),
        _Receipt({"amount": "junk"}),
    ]
    assert amount_summary(receipts) == "532 THB · 10 EUR (4 receipts)"


def test_amount_summary_without_usable_amounts():
    assert amount_summary([_Receipt({"title": "x"}), _Receipt({"amount": "junk"})]) is None
    assert amount_summary([]) is None


def test_amount_summary_singular():
    assert amount_summary([_Receipt({"amount": 1})]) == "1 (1 receipt)"


def test_workspace_show_amount_config(tmp_path: Path):
    workspace = Workspace.open(tmp_path / "workspace")
    assert workspace.show_amount is True
    data = json.loads(workspace.config.read_text(encoding="utf-8"))
    assert data["show_amount"] is True

    data["show_amount"] = False
    workspace.config.write_text(json.dumps(data), encoding="utf-8")
    assert workspace.show_amount is False

    data["show_amount"] = "no"  # invalid values fall back to the default
    workspace.config.write_text(json.dumps(data), encoding="utf-8")
    assert workspace.show_amount is True


def test_create_and_patch_normalize_amount(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "T", "date": "todo", "amount": "1,000"})
        assert receipt["fields"]["amount"] == 1000

        receipt = _create(client, {"title": "T2", "date": "todo", "amount": 99.0})
        assert receipt["fields"]["amount"] == 99

        receipt = _create(client, {"title": "T3", "date": "todo", "amount": 12.25})
        assert receipt["fields"]["amount"] == 12.25

        for bad in ("abc", "THB 500", "", None, True, [1]):
            response = client.post(
                "/api/v1/receipts", json={"fields": {"title": "T4", "date": "todo", "amount": bad}}
            )
            assert response.status_code == 400, bad

        # Patch replaces the whole fields object; amount is normalized on write.
        patched = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo", "amount": "2,50"}},
        )
        assert patched.status_code == 400  # malformed grouping is rejected

        patched = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo", "amount": "25.50"}},
        )
        assert patched.status_code == 200
        assert patched.json()["fields"]["amount"] == 25.5

        # Omitting amount in a full fields replacement drops it.
        patched = client.patch(
            f"/api/v1/receipts/{receipt['id']}",
            json={"fields": {"title": "T3", "date": "todo"}},
        )
        assert patched.status_code == 200
        assert "amount" not in patched.json()["fields"]


def test_overview_amount_and_total(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        _create(client, {"title": "A", "date": "todo", "amount": 500, "currency": "THB"})
        _create(client, {"title": "B", "date": "todo", "amount": 250, "currency": "THB"})
        _create(client, {"title": "C", "date": "todo", "tags": ["travel"]})

        page = client.get("/").text
        assert "500 THB" in page and "250 THB" in page  # amounts on cards
        assert "Total:" in page and "750 THB (2 receipts)" in page

        # The total covers exactly the visible receipts.
        filtered = client.get("/", params={"tag": "travel"}).text
        assert "Total:" not in filtered  # the only visible receipt has no amount
        state_page = client.get("/", params={"state": "draft"}).text
        assert "Total:" in state_page and "750 THB (2 receipts)" in state_page

        # Config disables amounts and the total line without a restart.
        config = app.state.context.workspace.config
        data = json.loads(config.read_text(encoding="utf-8"))
        data["show_amount"] = False
        config.write_text(json.dumps(data), encoding="utf-8")
        off = client.get("/").text
        assert "Total:" not in off
        assert "500 THB" not in off and "250 THB" not in off  # card amounts hidden too

        # Invalid config values fall back to the default (enabled).
        data["show_amount"] = "false"
        config.write_text(json.dumps(data), encoding="utf-8")
        restored = client.get("/").text
        assert "Total:" in restored and "750 THB (2 receipts)" in restored


def test_overview_tolerates_legacy_junk_amounts(tmp_path: Path):
    """Read paths must not break on legacy junk amounts written before normalization."""
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        with session_scope(app.state.context.sessions) as session:
            junk = Receipt(
                state="draft", origin="manual",
                fields={"title": "Junk", "date": "todo", "amount": "abc", "currency": "THB"},
            )
            good = Receipt(
                state="draft", origin="manual",
                fields={"title": "Good", "date": "todo", "amount": 50, "currency": "THB"},
            )
            session.add_all([junk, good])
            session.flush()
            junk_id = junk.id

        page = client.get("/")
        assert page.status_code == 200
        # junk skipped, never crashes
        assert "Total:" in page.text and "50 THB (1 receipt)" in page.text

        detail = client.get(f"/receipts/{junk_id}")
        assert detail.status_code == 200
        assert 'name="amount" value="abc"' in detail.text  # junk stays visible for correction


def test_detail_editor_amount_field(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "Latte", "date": "todo", "amount": 120, "currency": "THB", "vendor": "Lotus"})
        page = client.get(f"/receipts/{receipt['id']}").text
        assert 'name="amount" value="120"' in page
        textarea = page.split('<textarea name="fields_json" rows="10">', 1)[1].split("</textarea>", 1)[0]
        assert '"amount"' not in textarea  # amount no longer lives in the JSON textarea

        updated = client.post(
            f"/receipts/{receipt['id']}",
            data={
                "title": "Latte",
                "date": "todo",
                "description": "",
                "tags": "",
                "amount": "1,250.50",
                "fields_json": '{"vendor": "Lotus"}',
                "state": "draft",
            },
            follow_redirects=False,
        )
        assert updated.status_code == 303
        after = client.get(f"/api/v1/receipts/{receipt['id']}").json()
        assert after["fields"]["amount"] == 1250.5
        assert after["fields"]["vendor"] == "Lotus"  # unrelated fields preserved

        bad = client.post(
            f"/receipts/{receipt['id']}",
            data={
                "title": "Latte",
                "date": "todo",
                "description": "",
                "tags": "",
                "amount": "abc",
                "fields_json": '{"vendor": "Lotus"}',
                "state": "draft",
            },
            follow_redirects=False,
        )
        assert bad.status_code == 400

        # Clearing the amount input removes the field.
        client.post(
            f"/receipts/{receipt['id']}",
            data={
                "title": "Latte",
                "date": "todo",
                "description": "",
                "tags": "",
                "amount": "",
                "fields_json": '{"vendor": "Lotus"}',
                "state": "draft",
            },
            follow_redirects=False,
        )
        after = client.get(f"/api/v1/receipts/{receipt['id']}").json()
        assert "amount" not in after["fields"]


def test_readonly_detail_shows_amount(tmp_path: Path):
    app = create_app(tmp_path / "workspace", start_background=False)
    with TestClient(app) as client:
        receipt = _create(client, {"title": "Old", "date": "todo", "amount": 120, "currency": "THB"})
        deleted = client.patch(f"/api/v1/receipts/{receipt['id']}", json={"state": "deleted"})
        assert deleted.status_code == 200
        page = client.get(f"/receipts/{receipt['id']}").text
        assert "<dt>Amount</dt><dd>120 THB</dd>" in page