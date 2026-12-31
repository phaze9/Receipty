import json
from pathlib import Path

import pytest

from receipty.extraction import DEFAULT_OCR_LANGUAGES, resolve_ocr_languages
from receipty.workspace import Workspace, WorkspaceLock


def test_workspace_initializes_without_touching_unrelated_files(tmp_path: Path):
    unrelated = tmp_path / "family-notes.txt"
    unrelated.write_text("keep me")
    workspace = Workspace.open(tmp_path)
    assert workspace.database.parent == tmp_path / ".receipty"
    assert workspace.receipt_files.is_dir()
    assert unrelated.read_text() == "keep me"


def test_workspace_ocr_languages_defaults_and_config(tmp_path: Path):
    workspace = Workspace.open(tmp_path / "workspace")
    assert workspace.ocr_languages == DEFAULT_OCR_LANGUAGES
    config = workspace.config  # written with the default on initialize
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["ocr_languages"] == DEFAULT_OCR_LANGUAGES

    data["ocr_languages"] = "eng+tha"
    config.write_text(json.dumps(data), encoding="utf-8")
    assert workspace.ocr_languages == "eng+tha"

    data["ocr_languages"] = "not a language spec"
    config.write_text(json.dumps(data), encoding="utf-8")
    assert workspace.ocr_languages == DEFAULT_OCR_LANGUAGES


def test_workspace_ocr_languages_tolerates_broken_config(tmp_path: Path):
    workspace = Workspace.open(tmp_path / "workspace")
    workspace.config.write_text("not json", encoding="utf-8")
    assert workspace.ocr_languages == DEFAULT_OCR_LANGUAGES
    workspace.config.unlink()
    assert workspace.ocr_languages == DEFAULT_OCR_LANGUAGES


def test_workspace_static_cache_defaults_and_config(tmp_path: Path):
    workspace = Workspace.open(tmp_path / "workspace")
    assert workspace.static_cache is False
    config = workspace.config  # written with the default on initialize
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["static_cache"] is False

    data["static_cache"] = True
    config.write_text(json.dumps(data), encoding="utf-8")
    assert workspace.static_cache is True

    data["static_cache"] = "yes"  # invalid values fall back to the default
    config.write_text(json.dumps(data), encoding="utf-8")
    assert workspace.static_cache is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("eng", "eng"),
        ("eng+tha", "eng+tha"),
        ("deu+eng", "deu+eng"),
        (None, DEFAULT_OCR_LANGUAGES),
        ("", DEFAULT_OCR_LANGUAGES),
        ("eng tha", DEFAULT_OCR_LANGUAGES),
        ("eng;rm", DEFAULT_OCR_LANGUAGES),
        (["eng"], DEFAULT_OCR_LANGUAGES),
        (42, DEFAULT_OCR_LANGUAGES),
    ],
)
def test_resolve_ocr_languages(value, expected):
    assert resolve_ocr_languages(value) == expected


def test_workspace_rejects_external_and_escaping_paths(tmp_path: Path):
    workspace = Workspace.open(tmp_path / "workspace")
    with pytest.raises(ValueError):
        workspace.relative_path(tmp_path / "outside.pdf")
    with pytest.raises(ValueError):
        workspace.relative_path("../outside.pdf")


def test_workspace_lock_prevents_two_servers(tmp_path: Path):
    workspace = Workspace.open(tmp_path)
    first = WorkspaceLock(workspace.lock)
    second = WorkspaceLock(workspace.lock)
    first.acquire()
    try:
        with pytest.raises(RuntimeError):
            second.acquire()
    finally:
        first.release()

