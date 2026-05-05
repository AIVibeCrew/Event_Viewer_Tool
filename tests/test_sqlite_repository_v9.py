"""Unit tests for sqlite_repository schema v9 (slim topic_index_cache, no module_relations_cache)."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from tools.user_interface_tool.Event_Workflow.settings_widget.setting.sqlite_repository import (
    ScanRepository,
)


@pytest.fixture
def repo(tmp_path: Path) -> ScanRepository:
    return ScanRepository(tmp_path / "test_scan.sqlite3", "9.0.0")


def _upsert(repo: ScanRepository, path: str, publishes: list[str], subscribes: list[str]) -> None:
    # publish_sites and subscribe_sites are accepted by the API for compat with scan_pipeline.py
    # but are no longer stored in SQLite (schema v8+).  Pass empty lists here.
    repo.upsert_file_scan(
        rel_path=path,
        fingerprint="abc123",
        module_name=path.replace("/", ".").replace(".py", ""),
        module_payload={"publishes": publishes, "subscribes": subscribes},
        publish_sites=[],
        subscribe_sites=[],
        role="controller",
        group_name="client",
    )


def test_schema_creates_pub_sub_mapping(repo: ScanRepository) -> None:
    """pub_sub_mapping table must exist after repo initialisation."""
    import sqlite3
    with sqlite3.connect(str(repo.db_path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert "pub_sub_mapping" in tables


def test_schema_has_no_module_relations_cache(repo: ScanRepository) -> None:
    """module_relations_cache table must NOT exist in schema v9."""
    import sqlite3
    with sqlite3.connect(str(repo.db_path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert "module_relations_cache" not in tables


def test_file_inventory_has_no_json_columns(repo: ScanRepository) -> None:
    """file_inventory must NOT have the old JSON blob columns."""
    import sqlite3
    with sqlite3.connect(str(repo.db_path)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(file_inventory)").fetchall()}
    for removed in ("publishes_json", "subscribes_json", "publish_sites_json", "subscribe_sites_json"):
        assert removed not in columns, f"Removed column still present: {removed}"


def test_topic_index_cache_has_no_publisher_subscriber_json_columns(repo: ScanRepository) -> None:
    """topic_index_cache must NOT have publishers_json/subscribers_json in schema v9."""
    import sqlite3
    with sqlite3.connect(str(repo.db_path)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(topic_index_cache)").fetchall()}
    assert "publishers_json" not in columns, "publishers_json must be removed in schema v9"
    assert "subscribers_json" not in columns, "subscribers_json must be removed in schema v9"
    # required slim columns are still present
    for required in ("topic_name", "resolved_topics_json", "pub_count", "sub_count"):
        assert required in columns, f"Required column missing: {required}"


def test_upsert_and_load_module_mapping(repo: ScanRepository) -> None:
    _upsert(repo, "client/foo.py", ["Topics.Foo.A", "Topics.Foo.B"], ["Topics.Bar.X"])
    mapping = repo.load_module_mapping()
    assert "client.foo" in mapping
    entry = mapping["client.foo"]
    assert sorted(entry["publishes"]) == ["Topics.Foo.A", "Topics.Foo.B"]
    assert entry["subscribes"] == ["Topics.Bar.X"]
    assert entry["publish_count"] == 2
    assert entry["subscribe_count"] == 1
    # Location data is NOT stored in SQLite (v8+)
    assert entry["publish_locations"] == []
    assert entry["subscribe_locations"] == []


def test_upsert_overwrites_previous_topics(repo: ScanRepository) -> None:
    _upsert(repo, "client/foo.py", ["Topics.Old.A"], ["Topics.Old.B"])
    _upsert(repo, "client/foo.py", ["Topics.New.A"], [])
    mapping = repo.load_module_mapping()
    assert mapping["client.foo"]["publishes"] == ["Topics.New.A"]
    assert mapping["client.foo"]["subscribes"] == []


def test_delete_paths_removes_pub_sub_rows(repo: ScanRepository) -> None:
    _upsert(repo, "client/foo.py", ["Topics.X"], [])
    _upsert(repo, "client/bar.py", ["Topics.Y"], [])
    repo.delete_paths(["client/foo.py"])
    mapping = repo.load_module_mapping()
    assert "client.foo" not in mapping
    assert "client.bar" in mapping


def test_rename_topic_updates_pub_sub_mapping(repo: ScanRepository) -> None:
    _upsert(repo, "client/foo.py", ["Topics.Old.DONE"], ["Topics.Old.START"])
    result = repo.rename_topic_in_caches("Topics.Old.DONE", "Topics.New.DONE")
    assert result["module_records"] >= 1
    mapping = repo.load_module_mapping()
    entry = mapping["client.foo"]
    assert "Topics.New.DONE" in entry["publishes"]
    assert "Topics.Old.DONE" not in entry["publishes"]


def test_rename_topic_preview_counts_affected_paths(repo: ScanRepository) -> None:
    _upsert(repo, "client/foo.py", ["Topics.Old.X"], [])
    _upsert(repo, "client/bar.py", [], ["Topics.Old.X"])
    preview = repo.rename_topic_preview("Topics.Old.X", "Topics.New.X")
    assert preview["ok"] is True
    assert preview["module_record_count"] == 2


def test_reset_clears_pub_sub_mapping(repo: ScanRepository) -> None:
    _upsert(repo, "client/foo.py", ["Topics.X"], [])
    repo.reset()
    mapping = repo.load_module_mapping()
    assert mapping == {}


def test_multiple_modules_load_correctly(repo: ScanRepository) -> None:
    _upsert(repo, "client/a.py", ["Topics.A"], [])
    _upsert(repo, "client/b.py", [], ["Topics.A"])
    mapping = repo.load_module_mapping()
    assert len(mapping) == 2
    assert "Topics.A" in mapping["client.a"]["publishes"]
    assert "Topics.A" in mapping["client.b"]["subscribes"]


def test_topic_index_cache_write_and_load(repo: ScanRepository) -> None:
    """write_summary_caches + load_cache_table must work with slim schema."""
    topic_index = {
        "Topics.Foo.A": {
            "publishers": [{"module": "client.a", "path": "client/a.py"}],
            "subscribers": [],
            "resolved_topics": [],
        },
        "Topics.Bar.X": {
            "publishers": [],
            "subscribers": [{"module": "client.b", "path": "client/b.py"}],
            "resolved_topics": [],
        },
    }
    repo.write_summary_caches(topic_index=topic_index, module_graph={"modules": {}, "relations": []})
    loaded = repo.load_cache_table("topic_index_cache")
    assert set(loaded.keys()) == {"Topics.Foo.A", "Topics.Bar.X"}
    assert loaded["Topics.Foo.A"]["pub_count"] == 1
    assert loaded["Topics.Foo.A"]["sub_count"] == 0
    assert loaded["Topics.Bar.X"]["pub_count"] == 0
    assert loaded["Topics.Bar.X"]["sub_count"] == 1


def test_load_module_relations_returns_empty_list(repo: ScanRepository) -> None:
    """load_module_relations() is a no-op stub; must return []."""
    assert repo.load_module_relations() == []
