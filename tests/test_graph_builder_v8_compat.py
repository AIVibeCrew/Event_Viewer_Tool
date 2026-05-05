"""Regression tests for v8 schema compatibility in topic/module graph builders.

After schema v8, load_module_mapping() returns entries with 'publishes'/'subscribes'
but empty 'publish_locations'/'subscribe_locations'. The graph builders must still
build topic nodes and module→topic edges using the fallback 'publishes'/'subscribes'
lists.
"""
from __future__ import annotations

import pytest
from typing import Any


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _v8_module_entry(
    module_name: str,
    path: str,
    publishes: list[str],
    subscribes: list[str],
) -> dict[str, Any]:
    """Simulate what load_module_mapping() returns in schema v8."""
    return {
        "module": module_name,
        "path": path,
        "role": "controller",
        "group": "client",
        "publishes": publishes,
        "subscribes": subscribes,
        # v8: no location detail in SQLite
        "publish_locations": [],
        "subscribe_locations": [],
        "publish_count": len(publishes),
        "subscribe_count": len(subscribes),
    }


def _in_memory_module_entry(
    module_name: str,
    path: str,
    publishes_resolved: list[str],
    subscribes_resolved: list[str],
) -> dict[str, Any]:
    """Simulate what a fresh scan in-memory module_payload looks like (has _resolved)."""
    pub_locs = [
        {"topic": t, "resolved_topic": t, "module": module_name, "path": path, "line": 1}
        for t in publishes_resolved
    ]
    sub_locs = [
        {"topic": t, "resolved_topic": t, "module": module_name, "path": path, "line": 2}
        for t in subscribes_resolved
    ]
    return {
        "publishes": publishes_resolved,
        "publishes_resolved": publishes_resolved,
        "subscribes": subscribes_resolved,
        "subscribes_resolved": subscribes_resolved,
        "publish_locations": pub_locs,
        "subscribe_locations": sub_locs,
    }


# ---------------------------------------------------------------------------
# TopicGraphBuilder tests
# ---------------------------------------------------------------------------

class TestTopicGraphBuilderV8:
    """TopicGraphBuilder must produce topic nodes from v8-format module_mapping."""

    @pytest.fixture
    def builder(self):
        from tools.user_interface_tool.Event_Workflow.topics_graph.graph_builder import TopicGraphBuilder
        return TopicGraphBuilder()

    def test_topics_populated_from_v8_publishes(self, builder):
        mm = {
            "client.publisher": _v8_module_entry(
                "client.publisher", "client/publisher.py",
                publishes=["Topics.Foo.BAR"], subscribes=[]
            )
        }
        result = builder.build(module_mapping=mm, topic_index={}, resolved_topic_index={})
        assert "Topics.Foo.BAR" in result["topics"], "Topic node must be created from v8 publishes list"

    def test_topics_populated_from_v8_subscribes(self, builder):
        mm = {
            "client.sub": _v8_module_entry(
                "client.sub", "client/sub.py",
                publishes=[], subscribes=["Topics.Bar.BLA"]
            )
        }
        result = builder.build(module_mapping=mm, topic_index={}, resolved_topic_index={})
        assert "Topics.Bar.BLA" in result["topics"]

    def test_publisher_subscriber_wired_correctly_v8(self, builder):
        mm = {
            "client.pub": _v8_module_entry(
                "client.pub", "client/pub.py",
                publishes=["Topics.X.DONE"], subscribes=[]
            ),
            "client.sub": _v8_module_entry(
                "client.sub", "client/sub.py",
                publishes=[], subscribes=["Topics.X.DONE"]
            ),
        }
        result = builder.build(module_mapping=mm, topic_index={}, resolved_topic_index={})
        topic_entry = result["topics"]["Topics.X.DONE"]
        assert "client.pub" in topic_entry["publishers"]
        assert "client.sub" in topic_entry["subscribers"]

    def test_in_memory_format_still_works(self, builder):
        """Ensure full-scan in-memory format (with locations) still builds correctly."""
        mm = {
            "client.pub": _in_memory_module_entry(
                "client.pub", "client/pub.py",
                publishes_resolved=["Topics.Y.ACT"], subscribes_resolved=[]
            )
        }
        result = builder.build(module_mapping=mm, topic_index={}, resolved_topic_index={})
        assert "Topics.Y.ACT" in result["topics"]
        assert "client.pub" in result["topics"]["Topics.Y.ACT"]["publishers"]

    def test_empty_module_mapping_returns_empty_graph(self, builder):
        result = builder.build(module_mapping={}, topic_index={}, resolved_topic_index={})
        assert result["topics"] == {}
        assert result["modules"] == {}


# ---------------------------------------------------------------------------
# ModuleGraphBuilder tests
# ---------------------------------------------------------------------------

class TestModuleGraphBuilderV8:
    """ModuleGraphBuilder must produce module→topic edges from v8-format module_mapping."""

    @pytest.fixture
    def builder(self):
        from tools.user_interface_tool.Event_Workflow.module_graph.graph_builder import ModuleGraphBuilder
        return ModuleGraphBuilder()

    def test_module_publishes_from_v8(self, builder):
        mm = {
            "client.pub": _v8_module_entry(
                "client.pub", "client/pub.py",
                publishes=["Topics.A.B"], subscribes=[]
            )
        }
        result = builder.build(module_mapping=mm, module_graph=None)
        mod = result["modules"].get("client.pub")
        assert mod is not None, "Module must appear in graph"
        assert "Topics.A.B" in mod["publishes"]

    def test_module_subscribes_from_v8(self, builder):
        mm = {
            "client.sub": _v8_module_entry(
                "client.sub", "client/sub.py",
                publishes=[], subscribes=["Topics.C.D"]
            )
        }
        result = builder.build(module_mapping=mm, module_graph=None)
        mod = result["modules"].get("client.sub")
        assert mod is not None
        assert "Topics.C.D" in mod["subscribes"]


# ---------------------------------------------------------------------------
# _build_topic_indexes_from_module_mapping tests
# ---------------------------------------------------------------------------

class TestBuildTopicIndexesFromModuleMapping:
    def _call(self, module_mapping):
        from tools.user_interface_tool.Event_Workflow.settings_widget.setting.scan_pipeline import (
            _build_topic_indexes_from_module_mapping,
        )
        return _build_topic_indexes_from_module_mapping(module_mapping)

    def test_v8_format_builds_nonempty_index(self):
        mm = {
            "client.pub": _v8_module_entry(
                "client.pub", "client/pub.py",
                publishes=["Topics.P.Q"], subscribes=[]
            ),
            "client.sub": _v8_module_entry(
                "client.sub", "client/sub.py",
                publishes=[], subscribes=["Topics.P.Q"]
            ),
        }
        topic_index, _ = self._call(mm)
        assert "Topics.P.Q" in topic_index
        entry = topic_index["Topics.P.Q"]
        pub_modules = [s.get("module") for s in entry["publishers"]]
        sub_modules = [s.get("module") for s in entry["subscribers"]]
        assert "client.pub" in pub_modules
        assert "client.sub" in sub_modules

    def test_in_memory_format_still_builds_correctly(self):
        mm = {
            "client.pub": _in_memory_module_entry(
                "client.pub", "client/pub.py",
                publishes_resolved=["Topics.R.S"], subscribes_resolved=[]
            )
        }
        topic_index, _ = self._call(mm)
        assert "Topics.R.S" in topic_index

    def test_empty_mapping_returns_empty_indexes(self):
        ti, ri = self._call({})
        assert ti == {}
        assert ri == {}
