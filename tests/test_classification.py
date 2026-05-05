"""Unit tests for classification.classifier module."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.user_interface_tool.Event_Workflow.settings_widget.classification.classifier import Classifier


def test_classify_entity_returns_dict() -> None:
    result = Classifier.classify_entity("module", title="some_controller.py")
    assert isinstance(result, dict)
    assert "display_type" in result or "role" in result or "detail_css_class" in result


def test_classify_entity_unknown_type() -> None:
    result = Classifier.classify_entity("unknown_xyz", title="anything")
    assert isinstance(result, dict)


def test_classify_role_info_controller() -> None:
    info = Classifier.classify_role_info("controller")
    assert isinstance(info, dict)


def test_classify_role_info_view() -> None:
    info = Classifier.classify_role_info("view")
    assert isinstance(info, dict)


def test_build_mermaid_classdefs_returns_list() -> None:
    result = Classifier.build_mermaid_classdefs()
    assert isinstance(result, list)
    assert all(isinstance(line, str) for line in result)


def test_classify_entity_with_custom_settings(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"classify_script": {}, "classify_info": {}}), encoding="utf-8")
    result = Classifier.classify_entity("module", title="ctrl.py", settings_file=settings_file)
    assert isinstance(result, dict)
