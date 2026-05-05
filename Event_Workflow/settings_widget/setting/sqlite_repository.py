from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class ScanRepository:
    def __init__(self, db_path: Path, schema_version: str) -> None:
        self.db_path = Path(db_path)
        self.schema_version = schema_version
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS file_inventory (
                    path TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    module_name TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS module_records (
                    module_name TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    role TEXT,
                    group_name TEXT,
                    payload_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS publish_sites (
                    path TEXT NOT NULL,
                    module_name TEXT NOT NULL,
                    topic TEXT,
                    topic_expr TEXT,
                    resolved_topic TEXT,
                    line INTEGER NOT NULL,
                    text TEXT,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (path, line, topic_expr, resolved_topic, text)
                );

                CREATE TABLE IF NOT EXISTS subscribe_sites (
                    path TEXT NOT NULL,
                    module_name TEXT NOT NULL,
                    topic TEXT,
                    topic_expr TEXT,
                    resolved_topic TEXT,
                    line INTEGER NOT NULL,
                    handler TEXT,
                    wildcard INTEGER NOT NULL,
                    has_filter INTEGER NOT NULL,
                    text TEXT,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (path, line, topic_expr, resolved_topic, handler, text)
                );

                CREATE TABLE IF NOT EXISTS topic_index_cache (
                    topic_name TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS resolved_topic_index_cache (
                    topic_name TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS module_relations_cache (
                    source TEXT,
                    target TEXT,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (source, target)
                );

                CREATE TABLE IF NOT EXISTS scan_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            current = self.get_metadata("schema_version", conn=conn)
            if current not in {None, self.schema_version}:
                self.reset(conn=conn)
            self.set_metadata("schema_version", self.schema_version, conn=conn)
            conn.commit()
    
    def save_cache_table(self, table_name: str, data: dict[str, Any]) -> None:
        """JSON 데이터를 SQLite 테이블에 저장 (기존 데이터 삭제 후 삽입)"""
        with self._connect() as conn:
            conn.execute(f"DELETE FROM {table_name}")
            conn.executemany(
                f"INSERT INTO {table_name}(topic_name, payload_json) VALUES(?, ?)",
                [(k, _json_dumps(v)) for k, v in data.items()],
            )
            conn.commit()
    def save_module_relations(self, relations: list[dict[str, Any]]) -> None:
        """모듈 간의 관계 정보를 저장"""
        with self._connect() as conn:
            conn.execute("DELETE FROM module_relations_cache")
            conn.executemany(
                "INSERT INTO module_relations_cache(source, target, payload_json) VALUES(?, ?, ?)",
                [(r.get("source"), r.get("target"), _json_dumps(r)) for r in relations],
            )
            conn.commit()

    def get_metadata(self, key: str, default: str | None = None, *, conn: sqlite3.Connection | None = None) -> str | None:
        owns_conn = conn is None
        if conn is None:
            conn = self._connect()
        try:
            row = conn.execute("SELECT value FROM metadata WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default
        finally:
            if owns_conn:
                conn.close()

    def set_metadata(self, key: str, value: str, *, conn: sqlite3.Connection | None = None) -> None:
        owns_conn = conn is None
        if conn is None:
            conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO metadata(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            if owns_conn:
                conn.commit()
        finally:
            if owns_conn:
                conn.close()

    def reset(self, *, conn: sqlite3.Connection | None = None) -> None:
        owns_conn = conn is None
        if conn is None:
            conn = self._connect()
        try:
            for table in (
                "file_inventory",
                "module_records",
                "publish_sites",
                "subscribe_sites",
                "topic_index_cache",
                "resolved_topic_index_cache",
                "module_relations_cache",
                "scan_state",
            ):
                conn.execute(f"DELETE FROM {table}")
            if owns_conn:
                conn.commit()
        finally:
            if owns_conn:
                conn.close()

    def load_inventory(self) -> dict[str, dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT path, fingerprint, module_name FROM file_inventory ORDER BY path"
            ).fetchall()
        return {
            row["path"]: {
                "fingerprint": row["fingerprint"],
                "module_name": row["module_name"],
            }
            for row in rows
        }

    def upsert_file_scan(
        self,
        *,
        rel_path: str,
        fingerprint: str,
        module_name: str,
        module_payload: dict[str, Any],
        publish_sites: list[dict[str, Any]],
        subscribe_sites: list[dict[str, Any]],
        role: str | None = None,
        group_name: str | None = None,
    ) -> None:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO file_inventory(path, fingerprint, module_name, updated_at) VALUES(?, ?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET fingerprint = excluded.fingerprint, module_name = excluded.module_name, updated_at = excluded.updated_at",
                (rel_path, fingerprint, module_name, now),
            )
            conn.execute(
                "INSERT INTO module_records(module_name, path, role, group_name, payload_json, updated_at) VALUES(?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(module_name) DO UPDATE SET path = excluded.path, role = excluded.role, group_name = excluded.group_name, payload_json = excluded.payload_json, updated_at = excluded.updated_at",
                (module_name, rel_path, role, group_name, _json_dumps(module_payload), now),
            )
            conn.execute("DELETE FROM publish_sites WHERE path = ?", (rel_path,))
            conn.execute("DELETE FROM subscribe_sites WHERE path = ?", (rel_path,))
            conn.executemany(
                "INSERT INTO publish_sites(path, module_name, topic, topic_expr, resolved_topic, line, text, payload_json) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        rel_path,
                        module_name,
                        site.get("topic"),
                        site.get("topic_expr"),
                        site.get("resolved_topic"),
                        int(site.get("line") or 0),
                        site.get("text"),
                        _json_dumps(site),
                    )
                    for site in publish_sites
                ],
            )
            conn.executemany(
                "INSERT INTO subscribe_sites(path, module_name, topic, topic_expr, resolved_topic, line, handler, wildcard, has_filter, text, payload_json) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        rel_path,
                        module_name,
                        site.get("topic"),
                        site.get("topic_expr"),
                        site.get("resolved_topic"),
                        int(site.get("line") or 0),
                        site.get("handler"),
                        1 if site.get("wildcard") else 0,
                        1 if site.get("has_filter") else 0,
                        site.get("text"),
                        _json_dumps(site),
                    )
                    for site in subscribe_sites
                ],
            )
            conn.commit()

    def delete_paths(self, rel_paths: list[str]) -> None:
        if not rel_paths:
            return
        with self._connect() as conn:
            module_rows = conn.execute(
                f"SELECT module_name FROM file_inventory WHERE path IN ({','.join('?' for _ in rel_paths)})",
                tuple(rel_paths),
            ).fetchall()
            module_names = [row["module_name"] for row in module_rows]
            conn.execute(
                f"DELETE FROM publish_sites WHERE path IN ({','.join('?' for _ in rel_paths)})",
                tuple(rel_paths),
            )
            conn.execute(
                f"DELETE FROM subscribe_sites WHERE path IN ({','.join('?' for _ in rel_paths)})",
                tuple(rel_paths),
            )
            conn.execute(
                f"DELETE FROM file_inventory WHERE path IN ({','.join('?' for _ in rel_paths)})",
                tuple(rel_paths),
            )
            if module_names:
                conn.execute(
                    f"DELETE FROM module_records WHERE module_name IN ({','.join('?' for _ in module_names)})",
                    tuple(module_names),
                )
            conn.commit()

    def load_module_mapping(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT module_name, payload_json FROM module_records ORDER BY module_name"
            ).fetchall()
        return {row["module_name"]: json.loads(row["payload_json"]) for row in rows}

    def write_summary_caches(
        self,
        *,
        topic_index: dict[str, Any],
        resolved_topic_index: dict[str, Any],
        module_graph: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM topic_index_cache")
            conn.execute("DELETE FROM resolved_topic_index_cache")
            conn.execute("DELETE FROM module_relations_cache")
            conn.executemany(
                "INSERT INTO topic_index_cache(topic_name, payload_json) VALUES(?, ?)",
                [(name, _json_dumps(payload)) for name, payload in sorted(topic_index.items())],
            )
            conn.executemany(
                "INSERT INTO resolved_topic_index_cache(topic_name, payload_json) VALUES(?, ?)",
                [(name, _json_dumps(payload)) for name, payload in sorted(resolved_topic_index.items())],
            )
            conn.executemany(
                "INSERT INTO module_relations_cache(source, target, payload_json) VALUES(?, ?, ?)",
                [
                    (edge.get("source", ""), edge.get("target", ""), _json_dumps(edge))
                    for edge in module_graph.get("relations") or []
                ],
            )
            modules = module_graph.get("modules") or {}
            for module_name, payload in modules.items():
                conn.execute(
                    "UPDATE module_records SET role = ?, group_name = ? WHERE module_name = ?",
                    (payload.get("role"), payload.get("group"), module_name),
                )
            conn.commit()

    def load_cache_table(self, table_name: str) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT topic_name, payload_json FROM {table_name} ORDER BY topic_name").fetchall()
        return {row["topic_name"]: json.loads(row["payload_json"]) for row in rows}

    def load_module_relations(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM module_relations_cache ORDER BY source, target"
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def save_scan_state(self, state: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM scan_state")
            conn.executemany(
                "INSERT INTO scan_state(key, value) VALUES(?, ?)",
                [(key, _json_dumps(value)) for key, value in state.items()],
            )
            conn.commit()

    def load_scan_state(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM scan_state ORDER BY key").fetchall()
        return {row["key"]: json.loads(row["value"]) for row in rows}
