from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from receipty.app import create_app
from receipty.theme import DEFAULT_THEME, THEMES, resolve
from receipty.workspace import Workspace


def test_resolve_falls_back_to_default():
    assert resolve(None) == DEFAULT_THEME
    assert resolve("chartreuse") == DEFAULT_THEME
    for name in THEMES:
        assert resolve(name) == name


def test_workspace_theme_defaults_and_config(tmp_path: Path):
    workspace = Workspace.open(tmp_path / "workspace")
    assert workspace.theme == DEFAULT_THEME
    config = json.loads(workspace.config.read_text(encoding="utf-8"))
    assert config["theme"] == DEFAULT_THEME

    config["theme"] = "royal-purple"
    workspace.config.write_text(json.dumps(config), encoding="utf-8")
    assert workspace.theme == "royal-purple"

    config["theme"] = "chartreuse"
    workspace.config.write_text(json.dumps(config), encoding="utf-8")
    assert workspace.theme == DEFAULT_THEME


def test_workspace_theme_tolerates_broken_config(tmp_path: Path):
    workspace = Workspace.open(tmp_path / "workspace")
    workspace.config.write_text("not json", encoding="utf-8")
    assert workspace.theme == DEFAULT_THEME
    workspace.config.unlink()
    assert workspace.theme == DEFAULT_THEME


def test_css_defines_every_theme():
    css = (Path(__file__).parents[1] / "src" / "receipty" / "static" / "app.css").read_text(encoding="utf-8")
    for name in THEMES:
        if name == DEFAULT_THEME:
            continue  # the default palette lives in the :root rule
        assert f'data-theme="{name}"' in css


def test_ui_and_api_render_configured_theme(tmp_path: Path):
    workspace = tmp_path / "workspace"
    app = create_app(workspace, start_background=False)
    with TestClient(app) as client:
        assert f'data-theme="{DEFAULT_THEME}"' in client.get("/").text
        assert client.get("/api/v1/workspace").json()["theme"] == DEFAULT_THEME

        config_path = workspace / ".receipty" / "workspace.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["theme"] = "royal-purple"
        config_path.write_text(json.dumps(config), encoding="utf-8")

        assert 'data-theme="royal-purple"' in client.get("/").text
        assert client.get("/api/v1/workspace").json()["theme"] == "royal-purple"