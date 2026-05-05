from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _json_loads(value: Any, default_factory: Callable[[], Any]) -> Any:
    if value in {None, ""}:
        return default_factory()
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError, ValueError):
        return default_factory()


class ScanRepository:
    _VALID_TABLE_NAMES = frozenset({
        "file_inventory",
        "pub_sub_mapping",
        "scan_state",
        "metadata",
    })

    def __init__(self, db_path: Path, schema_version: str) -> None:
        self.db_path = Path(db_path)
        self.schema_version = schema_version
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _required_columns() -> dict[str, set[str]]:
        return {
            "file_inventory": {
                "path",
                "fingerprint",
                "module_name",
                "role",
                "group_name",
                "updated_at",
            },
            "pub_sub_mapping": {
                "id",
                "path",
                "topic_name",
                "type",
                "line",
            },
            "scan_state": {"key", "value"},
        }

    def _table_columns(self, conn: sqlite3.Connection, table_name: str) -> set[str]:
        validated = self._validate_table_name(table_name)
        result = conn.execute(f"PRAGMA table_info({validated})").fetchall()
        if not result:
            return set()
        return {row[1] for row in result}

    @classmethod
    def _validate_table_name(cls, table_name: str) -> str:
        normalized = str(table_name or "").strip()
        if normalized not in cls._VALID_TABLE_NAMES:
            raise ValueError(f"Unsupported table name: {normalized}")
        return normalized

    def _schema_needs_rebuild(self, conn: sqlite3.Connection) -> bool:
        for table_name, required in self._required_columns().items():
            existing = self._table_columns(conn, table_name)
            if not required.issubset(existing):
                return True
        return False

    def _create_current_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS file_inventory (
                path TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                module_name TEXT NOT NULL,
                role TEXT,
                group_name TEXT,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pub_sub_mapping (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL,
                topic_name TEXT NOT NULL,
                type TEXT NOT NULL,
                line INTEGER,
                UNIQUE(path, topic_name, type)
            );

            CREATE TABLE IF NOT EXISTS scan_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_file_inventory_module_name
                ON file_inventory(module_name);
            CREATE INDEX IF NOT EXISTS idx_file_inventory_role_group
                ON file_inventory(role, group_name);
            CREATE INDEX IF NOT EXISTS idx_pub_sub_mapping_path
                ON pub_sub_mapping(path);
            CREATE INDEX IF NOT EXISTS idx_pub_sub_mapping_topic
                ON pub_sub_mapping(topic_name);
            """
        )

    def _rebuild_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            DROP TABLE IF EXISTS file_inventory;
            DROP TABLE IF EXISTS pub_sub_mapping;
            DROP TABLE IF EXISTS topic_index_cache;
            DROP TABLE IF EXISTS module_relations_cache;
            DROP TABLE IF EXISTS scan_state;
            """
        )
        self._create_current_schema(conn)

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            self._create_current_schema(conn)
            current = self.get_metadata("schema_version", conn=conn)
            if current not in {None, self.schema_version} or self._schema_needs_rebuild(conn):
                self._rebuild_schema(conn)
            self.set_metadata("schema_version", self.schema_version, conn=conn)
            conn.commit()

    @staticmethod
    def _module_record(
        module_payload: dict[str, Any],
    ) -> dict[str, Any]:
        publishes = list(module_payload.get("publishes") or [])
        subscribes = list(module_payload.get("subscribes") or [])
        return {
            "publishes": publishes,
            "subscribes": subscribes,
        }

    @staticmethod
    def _expand_module_row(
        row: sqlite3.Row,
        publishes: list[str],
        subscribes: list[str],
    ) -> dict[str, Any]:
        return {
            "module": row["module_name"],
            "path": row["path"],
            "role": row["role"],
            "group": row["group_name"],
            "publishes": publishes,
            "subscribes": subscribes,
            "publish_locations": [],
            "subscribe_locations": [],
            "publish_count": len(publishes),
            "subscribe_count": len(subscribes),
        }

    def save_cache_table(self, table_name: str, data: dict[str, Any]) -> None:
        """No-op: topic_index_cache removed in schema v10. Index is rebuilt from pub_sub_mapping."""

    def patch_cache_table(
        self,
        table_name: str,
        upserts: dict[str, Any] | None = None,
        deletes: list[str] | set[str] | None = None,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """No-op: topic_index_cache removed in schema v10. Index is rebuilt from pub_sub_mapping."""

    def save_module_relations(self, relations: list[dict[str, Any]]) -> None:
        """No-op: module_relations_cache was removed in schema v9. Relations are recomputed in memory."""

    def patch_module_relations(
        self,
        upserts: list[dict[str, Any]] | None = None,
        delete_pairs: list[tuple[str, str]] | None = None,
        delete_sources: list[str] | None = None,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """No-op: module_relations_cache was removed in schema v9. Relations are recomputed in memory."""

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
                "pub_sub_mapping",
                "file_inventory",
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
        compact = self._module_record(module_payload)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO file_inventory(
                    path, fingerprint, module_name, role, group_name, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    fingerprint = excluded.fingerprint,
                    module_name = excluded.module_name,
                    role = excluded.role,
                    group_name = excluded.group_name,
                    updated_at = excluded.updated_at
                """,
                (
                    rel_path,
                    fingerprint,
                    module_name,
                    role,
                    group_name,
                    now,
                ),
            )
            # Replace pub_sub_mapping rows for this path.
            conn.execute("DELETE FROM pub_sub_mapping WHERE path = ?", (rel_path,))
            # Aggregate minimum line number per (topic_name, type) from site dicts.
            pub_lines: dict[str, int] = {}
            for site in (publish_sites or []):
                tn = str((site.get("topic_name") or site.get("topic") or site.get("resolved_topic") or "")).strip()
                if not tn:
                    continue
                ln = site.get("line")
                if ln and isinstance(ln, int) and ln > 0:
                    pub_lines[tn] = min(pub_lines.get(tn, ln), ln)
            sub_lines: dict[str, int] = {}
            for site in (subscribe_sites or []):
                tn = str((site.get("topic_name") or site.get("topic") or site.get("resolved_topic") or "")).strip()
                if not tn:
                    continue
                ln = site.get("line")
                if ln and isinstance(ln, int) and ln > 0:
                    sub_lines[tn] = min(sub_lines.get(tn, ln), ln)
            mapping_rows = [
                (rel_path, topic, "publishes", pub_lines.get(topic))
                for topic in compact["publishes"]
                if str(topic).strip()
            ] + [
                (rel_path, topic, "subscribes", sub_lines.get(topic))
                for topic in compact["subscribes"]
                if str(topic).strip()
            ]
            if mapping_rows:
                conn.executemany(
                    """
                    INSERT INTO pub_sub_mapping(path, topic_name, type, line)
                    VALUES(?, ?, ?, ?)
                    ON CONFLICT(path, topic_name, type) DO UPDATE SET line = excluded.line
                    """,
                    mapping_rows,
                )
            conn.commit()

    def delete_paths(self, rel_paths: list[str]) -> None:
        if not rel_paths:
            return
        with self._connect() as conn:
            placeholders = ",".join("?" for _ in rel_paths)
            conn.execute(
                f"DELETE FROM pub_sub_mapping WHERE path IN ({placeholders})",
                tuple(rel_paths),
            )
            conn.execute(
                f"DELETE FROM file_inventory WHERE path IN ({placeholders})",
                tuple(rel_paths),
            )
            conn.commit()

    def load_module_mapping(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT module_name, path, role, group_name
                FROM file_inventory
                ORDER BY module_name
                """
            ).fetchall()
            # Load all pub_sub_mapping rows grouped by path in one query.
            mapping_rows = conn.execute(
                "SELECT path, topic_name, type, line FROM pub_sub_mapping ORDER BY path, type, topic_name"
            ).fetchall()
        path_topics: dict[str, dict[str, Any]] = {}
        for mr in mapping_rows:
            entry = path_topics.setdefault(
                mr["path"],
                {"publishes": [], "subscribes": [], "publish_locations": [], "subscribe_locations": []},
            )
            t = mr["type"]
            line = mr["line"]
            if t == "publishes":
                entry["publishes"].append(mr["topic_name"])
                entry["publish_locations"].append({
                    "topic": mr["topic_name"],
                    "resolved_topic": mr["topic_name"],
                    "path": mr["path"],
                    "line": line,
                })
            elif t == "subscribes":
                entry["subscribes"].append(mr["topic_name"])
                entry["subscribe_locations"].append({
                    "topic": mr["topic_name"],
                    "resolved_topic": mr["topic_name"],
                    "path": mr["path"],
                    "line": line,
                })
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            pt = path_topics.get(
                row["path"],
                {"publishes": [], "subscribes": [], "publish_locations": [], "subscribe_locations": []},
            )
            entry = self._expand_module_row(row, pt["publishes"], pt["subscribes"])
            entry["publish_locations"] = pt["publish_locations"]
            entry["subscribe_locations"] = pt["subscribe_locations"]
            result[row["module_name"]] = entry
        return result

    def write_summary_caches(
        self,
        *,
        topic_index: dict[str, Any],
        resolved_topic_index: dict[str, Any] | None = None,
        module_graph: dict[str, Any],
    ) -> None:
        """Update module role/group in file_inventory.  topic_index_cache removed in v10."""
        with self._connect() as conn:
            modules = module_graph.get("modules") or {}
            for module_name, payload in modules.items():
                conn.execute(
                    "UPDATE file_inventory SET role = ?, group_name = ?, updated_at = ? WHERE module_name = ?",
                    (payload.get("role"), payload.get("group"), int(time.time()), module_name),
                )
            conn.commit()

    def patch_summary_caches(
        self,
        *,
        topic_index_upserts: dict[str, Any] | None = None,
        topic_index_deletes: list[str] | set[str] | None = None,
        resolved_topic_index_upserts: dict[str, Any] | None = None,
        resolved_topic_index_deletes: list[str] | set[str] | None = None,
        module_relations_upserts: list[dict[str, Any]] | None = None,
        module_relation_delete_pairs: list[tuple[str, str]] | None = None,
        module_relation_delete_sources: list[str] | None = None,
        module_role_updates: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        """topic_index_cache removed in v10; only module role/group updates are persisted."""
        with self._connect() as conn:
            for module_name, payload in dict(module_role_updates or {}).items():
                conn.execute(
                    "UPDATE file_inventory SET role = ?, group_name = ?, updated_at = ? WHERE module_name = ?",
                    (
                        payload.get("role"),
                        payload.get("group"),
                        int(time.time()),
                        str(module_name),
                    ),
                )
            conn.commit()

    def load_cache_table(self, table_name: str) -> dict[str, Any]:
        """Build topic index from pub_sub_mapping (topic_index_cache removed in v10).

        Returns ``{topic_name: {"resolved_topics": [], "pub_count": int, "sub_count": int}}``
        keyed by topic name.  The ``resolved_topics`` field is always empty in v10 (deprecated);
        use ``_build_topic_indexes_from_module_mapping`` for full resolved-topic data.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT topic_name,
                       SUM(CASE WHEN type='publishes'  THEN 1 ELSE 0 END) AS pub_count,
                       SUM(CASE WHEN type='subscribes' THEN 1 ELSE 0 END) AS sub_count
                FROM pub_sub_mapping
                GROUP BY topic_name
                ORDER BY topic_name
                """
            ).fetchall()
        return {
            row["topic_name"]: {
                "resolved_topics": [],
                "pub_count": int(row["pub_count"] or 0),
                "sub_count": int(row["sub_count"] or 0),
            }
            for row in rows
        }

    def load_module_relations(self) -> list[dict[str, Any]]:
        """No-op stub kept for API compat. module_relations_cache removed in schema v9."""
        return []

    def save_scan_state(self, state: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM scan_state")
            conn.executemany(
                "INSERT INTO scan_state(key, value) VALUES(?, ?)",
                [(key, _json_dumps(value)) for key, value in state.items()],
            )
            conn.commit()

    def upsert_scan_state(
        self,
        items: dict[str, Any] | None = None,
        delete_keys: list[str] | set[str] | None = None,
    ) -> None:
        with self._connect() as conn:
            keys = [str(k) for k in (delete_keys or []) if str(k)]
            if keys:
                placeholders = ",".join("?" for _ in keys)
                conn.execute(
                    f"DELETE FROM scan_state WHERE key IN ({placeholders})",
                    tuple(keys),
                )
            rows = [
                (str(key), _json_dumps(value))
                for key, value in dict(items or {}).items()
                if str(key)
            ]
            if rows:
                conn.executemany(
                    "INSERT INTO scan_state(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    rows,
                )
            conn.commit()

    def load_scan_state(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM scan_state ORDER BY key").fetchall()
        return {row["key"]: json.loads(row["value"]) for row in rows}

    @staticmethod
    def _replace_topic_value(value: Any, old_topic: str, new_topic: str) -> Any:
        if isinstance(value, str):
            return value.replace(old_topic, new_topic)
        if isinstance(value, list):
            return [ScanRepository._replace_topic_value(v, old_topic, new_topic) for v in value]
        if isinstance(value, dict):
            return {k: ScanRepository._replace_topic_value(v, old_topic, new_topic) for k, v in value.items()}
        return value

    def rename_topic_preview(self, old_topic: str, new_topic: str) -> dict[str, Any]:
        old_topic = str(old_topic or "").strip()
        new_topic = str(new_topic or "").strip()
        if not old_topic or not new_topic:
            return {
                "ok": False,
                "reason": "invalid_topic",
                "old_topic": old_topic,
                "new_topic": new_topic,
            }
        with self._connect() as conn:
            module_count = int(
                conn.execute(
                    "SELECT COUNT(DISTINCT path) FROM pub_sub_mapping WHERE topic_name = ?",
                    (old_topic,),
                ).fetchone()[0]
            )
            topic_exists = bool(
                conn.execute(
                    "SELECT 1 FROM pub_sub_mapping WHERE topic_name = ? LIMIT 1",
                    (new_topic,),
                ).fetchone()
            )
        return {
            "ok": True,
            "old_topic": old_topic,
            "new_topic": new_topic,
            "publish_site_count": 0,
            "subscribe_site_count": 0,
            "module_record_count": module_count,
            "new_topic_exists": topic_exists,
            "requires_merge_confirmation": topic_exists,
        }

    def rename_topic_in_caches(self, old_topic: str, new_topic: str) -> dict[str, int]:
        old_topic = str(old_topic or "").strip()
        new_topic = str(new_topic or "").strip()
        if not old_topic or not new_topic or old_topic == new_topic:
            return {
                "publish_sites": 0,
                "subscribe_sites": 0,
                "module_records": 0,
                "topic_index_cache": 0,
                "resolved_topic_index_cache": 0,
                "module_relations": 0,
            }

        changed = {
            "publish_sites": 0,
            "subscribe_sites": 0,
            "module_records": 0,
            "topic_index_cache": 0,
            "resolved_topic_index_cache": 0,
            "module_relations": 0,
        }

        with self._connect() as conn:
            # Update pub_sub_mapping: rename old_topic to new_topic.
            #
            # Merge scenario: a file may already subscribe/publish new_topic AND old_topic.
            # In that case the UNIQUE(path, topic_name, type) constraint would reject a plain
            # UPDATE.  We detect those conflicts first, delete only the old_topic rows for those
            # (path, type) pairs, then run the bulk UPDATE for all remaining rows.
            # The existing new_topic row for the conflicting (path, type) is deliberately
            # preserved — it is the correct surviving row when two topics are merged by renaming.
            conflict_rows = conn.execute(
                """
                SELECT psm_old.path, psm_old.type
                FROM pub_sub_mapping AS psm_old
                JOIN pub_sub_mapping AS psm_new
                  ON psm_old.path = psm_new.path
                 AND psm_old.type = psm_new.type
                 AND psm_new.topic_name = ?
                WHERE psm_old.topic_name = ?
                """,
                (new_topic, old_topic),
            ).fetchall()
            conflict_keys = {(r["path"], r["type"]) for r in conflict_rows}
            if conflict_keys:
                for path, rtype in conflict_keys:
                    conn.execute(
                        "DELETE FROM pub_sub_mapping WHERE path = ? AND topic_name = ? AND type = ?",
                        (path, old_topic, rtype),
                    )
            cursor = conn.execute(
                "UPDATE pub_sub_mapping SET topic_name = ? WHERE topic_name = ?",
                (new_topic, old_topic),
            )
            changed["module_records"] = cursor.rowcount + len(conflict_keys)

            conn.commit()

        return changed
