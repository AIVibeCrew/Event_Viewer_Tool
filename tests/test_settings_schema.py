"""Unit tests for settings_schema.workflow_settings module."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.user_interface_tool.Event_Workflow.settings_widget.settings_schema.workflow_settings import (
    SETTINGS_JSON_PATH,
    load_settings_document,
    save_settings_document,
    classify_module_role,
    classify_script_available_types,
    normalize_classify_script_payload,
    visible_type_name,
    build_default_classify_script,
    serialize_scan_paths,
)


def test_settings_json_path_points_to_event_workflow(tmp_path: Path) -> None:
    """SETTINGS_JSON_PATH should resolve inside the Event_Workflow directory."""
    assert SETTINGS_JSON_PATH.name == "settings.json"
    assert "Event_Workflow" in str(SETTINGS_JSON_PATH)


def test_load_settings_document_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "nonexistent.json"
    result = load_settings_document(missing)
    assert result == {}


def test_load_settings_document_valid(tmp_path: Path) -> None:
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"key": "value"}), encoding="utf-8")
    assert load_settings_document(f) == {"key": "value"}


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    f = tmp_path / "settings.json"
    payload = {"scan_paths": ["client"], "classify_script": {}}
    save_settings_document(payload, f)
    loaded = load_settings_document(f)
    assert loaded["scan_paths"] == ["client"]


def test_classify_module_role_returns_string(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({}), encoding="utf-8")
    role = classify_module_role("main_controller", module_path="client/ui/controllers/main_controller.py")
    assert isinstance(role, str)


def test_visible_type_name_known_types() -> None:
    assert visible_type_name("controller") == "Controller"
    assert visible_type_name("view") == "View"


def test_normalize_classify_script_payload_empty() -> None:
    result = normalize_classify_script_payload({})
    assert isinstance(result, dict)


def test_build_default_classify_script() -> None:
    script = build_default_classify_script()
    assert isinstance(script, dict)


def test_serialize_scan_paths_relative(tmp_path: Path) -> None:
    sub = tmp_path / "client"
    sub.mkdir()
    paths = serialize_scan_paths([sub.as_posix()], tmp_path)
    assert any("client" in p for p in paths)


def test_classify_script_available_types_returns_sequence() -> None:
    result = classify_script_available_types({})
    assert hasattr(result, "__iter__")
    assert all(isinstance(t, str) for t in result)
