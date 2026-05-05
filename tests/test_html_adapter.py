"""Unit tests for rendering.html_adapter module."""
from __future__ import annotations

import pytest

from tools.user_interface_tool.Event_Workflow.rendering.html_adapter import (
    HtmlAdapter,
    COMPACT_SPACING,
    TOPIC_GRAPH,
    MODULE_GRAPH,
)


def test_escape_special_chars() -> None:
    a = HtmlAdapter()
    assert a.escape("<b>") == "&lt;b&gt;"
    assert a.escape('"') == "&quot;"
    assert a.escape("&") == "&amp;"


def test_plain_text_to_html_inline() -> None:
    a = HtmlAdapter()
    assert a.plain_text_to_html("hello", inline=True) == "hello"
    assert a.plain_text_to_html("a\nb", inline=True) == "a<br/>b"


def test_plain_text_to_html_block() -> None:
    a = HtmlAdapter()
    assert a.plain_text_to_html("hello") == "<p>hello</p>"


def test_extract_entity_name_topic() -> None:
    data = {"entity_type": "topic", "topic_name": "my.topic", "entity_key": "k"}
    assert HtmlAdapter.extract_entity_name(data) == "k"


def test_extract_entity_name_edge() -> None:
    data = {"entity_type": "edge", "relation_text": "publish"}
    assert HtmlAdapter.extract_entity_name(data) == "publish"


def test_extract_entity_name_fallback_string() -> None:
    assert HtmlAdapter.extract_entity_name("raw") == "raw"


def test_strip_inline_paragraphs() -> None:
    assert HtmlAdapter.strip_inline_paragraphs("<p>hello</p>") == "hello"
    assert HtmlAdapter.strip_inline_paragraphs("hello") == "hello"


def test_render_locations_empty() -> None:
    a = HtmlAdapter()
    html = a.render_locations("Publishers", [], "None.")
    assert "Publishers" in html
    assert "None." in html


def test_render_locations_with_entry() -> None:
    a = HtmlAdapter()
    html = a.render_locations("Publishers", [{"path": "client/x.py", "line": 10}])
    assert "client/x.py" in html or "x.py" in html


def test_render_metadata_html_view_entity() -> None:
    a = HtmlAdapter()
    html = a.render_metadata_html({"entity_type": "view", "path": "client/view.py", "label": "MyView"}, None)
    assert "MyView" in html


def test_render_metadata_html_edge_entity() -> None:
    a = HtmlAdapter()
    html = a.render_metadata_html({
        "entity_type": "edge",
        "relation_text": "publish",
        "source_key": "mod_a",
        "target_key": "mod_b",
    }, None)
    assert "publish" in html


def test_default_diagram_family_is_topics_graph() -> None:
    a = HtmlAdapter()
    assert a._diagram_family == TOPIC_GRAPH


def test_module_diagram_family() -> None:
    a = HtmlAdapter(diagram_family=MODULE_GRAPH)
    assert a._diagram_family == MODULE_GRAPH


def test_invalid_diagram_family_raises() -> None:
    with pytest.raises(ValueError):
        HtmlAdapter(diagram_family="invalid_family")


def test_compact_spacing_defaults() -> None:
    a = HtmlAdapter()
    assert a._spacing == COMPACT_SPACING


def test_custom_spacing() -> None:
    custom = {"flow_node_spacing": 30, "flow_rank_spacing": 40}
    a = HtmlAdapter(compact_spacing=custom)
    assert a._spacing["flow_node_spacing"] == 30
