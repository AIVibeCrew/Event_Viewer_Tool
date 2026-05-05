"""rename_repository.py – SQLite persistence layer for Topic Rename rules and history.

Stores rename rules and execution history in the shared ``eda_scan_store.sqlite3``
managed by :class:`ScanRepository`.  The two new tables are created lazily on
first use so that the rest of the Event Workflow is unaffected when this feature
is not used.

Public API
----------
``RenameRepository(db_path)``
    Thin wrapper around the raw SQLite path.  Does *not* depend on
    ``ScanRepository`` to avoid circular imports but reuses the same DB file.

Tables
------
``topic_rename_rules``
    Persists the active set of rename rules (old_expr → new_expr).

``topic_rename_history``
    Append-only log of every Preview / Apply run with the full JSON report.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..settings_widget.settings_schema.workflow_settings import resolve_scan_store_path


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class RenameRepository:
    """Thin SQLite repository for Topic Rename rules and execution history."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    @classmethod
    def from_event_workflow_dir(cls, ew_dir: Path) -> "RenameRepository":
        return cls(resolve_scan_store_path(ew_dir))

    # ------------------------------------------------------------------
    # Connection helper
    # ------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # ------------------------------------------------------------------
    # Schema bootstrap (idempotent)
    # ------------------------------------------------------------------

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS topic_rename_rules (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    old_expr   TEXT NOT NULL,
                    new_expr   TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    UNIQUE (old_expr, new_expr)
                );

                CREATE TABLE IF NOT EXISTS topic_rename_history (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    rules_json  TEXT NOT NULL,
                    mode        TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    executed_at INTEGER NOT NULL
                );
                """
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Rules CRUD
    # ------------------------------------------------------------------

    def save_rules(self, rules: list[dict[str, str]]) -> None:
        """Replace all stored rules with *rules* (old/new keys)."""
        now = int(time.time())
        with self._connect() as conn:
            conn.execute("DELETE FROM topic_rename_rules")
            rows = [
                (str(r.get("old") or ""), str(r.get("new") or ""), now)
                for r in rules
                if r.get("old") and r.get("new") and r.get("old") != r.get("new")
            ]
            conn.executemany(
                "INSERT OR IGNORE INTO topic_rename_rules(old_expr, new_expr, created_at) VALUES(?,?,?)",
                rows,
            )
            conn.commit()

    def load_rules(self) -> list[dict[str, str]]:
        """Return stored rules as a list of {old, new} dicts."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT old_expr, new_expr FROM topic_rename_rules ORDER BY id"
            ).fetchall()
        return [{"old": row["old_expr"], "new": row["new_expr"]} for row in rows]

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    def append_history(
        self,
        rules: list[dict[str, str]],
        mode: str,
        report: dict[str, Any],
    ) -> None:
        """Append one execution record to the history log."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO topic_rename_history(rules_json, mode, report_json, executed_at) VALUES(?,?,?,?)",
                (
                    _json_dumps(rules),
                    str(mode or "preview"),
                    _json_dumps(report),
                    int(time.time()),
                ),
            )
            conn.commit()

    def load_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return the most recent *limit* history entries (newest first)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, mode, rules_json, report_json, executed_at "
                "FROM topic_rename_history ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            try:
                rules = json.loads(row["rules_json"])
            except Exception:
                rules = []
            try:
                report = json.loads(row["report_json"])
            except Exception:
                report = {}
            result.append(
                {
                    "id": row["id"],
                    "mode": row["mode"],
                    "rules": rules,
                    "report": report,
                    "executed_at": row["executed_at"],
                }
            )
        return result

    def clear_history(self) -> None:
        """Delete all history records."""
        with self._connect() as conn:
            conn.execute("DELETE FROM topic_rename_history")
            conn.commit()
