# tools/user_interface_tool/Event_Workflow/settings_widget/setting/cach_helper.py
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Mapping, Optional

from ..classification.classifier import (
    Classifier,
    SETTINGS_FILE)
from ..settings_schema.workflow_settings import (
    normalize_classify_info_payload,
    normalize_classify_script_payload,
)
from .sqlite_repository import ScanRepository

# ---------------------------------------------------------------------------
# Constants (backward-compat re-exports)
# ---------------------------------------------------------------------------

# Schema version for the SQLite scan cache.  Bump this string whenever the DB
# schema changes (new columns, renamed tables, etc.) or when a full cache rebuild
# is needed to clear stale data.  Version 11.0.0 adds a `line` column to
# pub_sub_mapping so that publish/subscribe locations carry line numbers for
# editorlink navigation.
VER = "11.0.0"


# ---------------------------------------------------------------------------
# Free-function wrappers (public API, delegates to Classifier)
# ---------------------------------------------------------------------------

def build_default_classify_script() -> dict[str, Any]:
    return Classifier.build_default_classify_script()

def build_default_classify_info() -> dict[str, Any]:
    return Classifier.build_default_classify_info()

def normalize_classify_script(raw_script: dict[str, Any] | None) -> dict[str, Any]:
    return normalize_classify_script_payload(raw_script, Classifier.build_default_classify_script())

def normalize_classify_info(raw_info: Mapping[str, Any] | None) -> dict[str, Any]:
    return Classifier.normalize_classify_info(normalize_classify_info_payload(raw_info))

def visible_type_name(role: Any) -> str | None:
    return Classifier.visible_type_name(role)

def build_mermaid_classdefs(classify_info: Mapping[str, Any] | None = None, *, settings_file: Path | None = None) -> list[str]:
    return Classifier.build_mermaid_classdefs(classify_info, settings_file=settings_file)

def resolve_mermaid_node_class(
    classify_info: Mapping[str, Any],
    *,
    state_name: str | None = None,
) -> str:
    return Classifier.resolve_mermaid_node_class(classify_info, state_name=state_name)

def classify_module(module_name: str, defaults: dict[str, str] | None = None) -> str:
    return Classifier.classify_module(module_name, defaults)

def display_label(module_name: str, role: str, *, path: str | None = None) -> str:
    return Classifier.display_label(module_name, role, path=path)

def render_module_node(
    module_id: str,
    content: str,
    module_name: str,
    *,
    role: str | None = None,
    path: str | None = None,
) -> str:
    return Classifier.render_module_node(module_id, content, module_name, role=role, path=path)


# ---------------------------------------------------------------------------
# CacheManager
# ---------------------------------------------------------------------------
class CacheManager:
    def __init__(self, ew_dir: Path, repo_root: Path,
        schema_version: str = VER, settings_file: Path = SETTINGS_FILE):
        self.ew_dir = Path(ew_dir)
        self.repo_root = Path(repo_root)
        self.schema_version = schema_version
        self.settings_file = settings_file
        self.db_file = self.ew_dir / "eda_scan_store.sqlite3"
        self.repository = ScanRepository(self.db_file, self.schema_version)

    def _default_scan_paths(self) -> list[Path]:
        return [self.repo_root / "client", self.repo_root / "extended_features"]

    def load_scan_data(self, repository: Optional["ScanRepository"] = None) -> dict[str, Any] | None:
        repository = repository or self.repository
        state = repository.load_scan_state()
        if not state or state.get("cache_schema_version") != self.schema_version:
            return None
        module_mapping = repository.load_module_mapping()
        # topic_index_cache was removed in v10.  load_cache_table() now computes topic
        # counts on-the-fly from pub_sub_mapping via a single GROUP BY query.
        topic_index = repository.load_cache_table("topic_index_cache")
        return {
            "module_graph": {
                "modules": module_mapping,
                "relations": [],
            },
            "topic_index": topic_index,
            "resolved_topic_index": dict(topic_index),
            "summary": state.get("summary") or {},
        }

    def save_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def hash_scan_inputs(self, custom_roots: list[Path] = None) -> str:
        digest = hashlib.sha256()
        scan_roots = custom_roots or self._default_scan_paths()
        for root in scan_roots:
            if not root.exists():
                continue
            if root.is_file() and root.suffix == ".py":
                try:
                    stat = root.stat()
                    digest.update(f"{root.as_posix()}:{stat.st_size}:{stat.st_mtime_ns}".encode())
                except Exception:
                    pass
                continue
            for path in sorted(root.rglob("*.py")):
                try:
                    stat = path.stat()
                    digest.update(f"{path.as_posix()}:{stat.st_size}:{stat.st_mtime_ns}".encode())
                except Exception:
                    pass
        return digest.hexdigest()

    def save_scan_summary(
        self,
        scan_state: dict[str, Any],
        scan_data: dict[str, Any] = None,
        *,
        persist_caches: bool = False,
    ) -> None:
        module_graph = dict((scan_data or {}).get("module_graph") or {})
        topic_index = dict((scan_data or {}).get("topic_index") or {})

        if scan_data and persist_caches:
            self.repository.write_summary_caches(
                topic_index=topic_index,
                module_graph=module_graph,
            )

        enriched_state = scan_state.copy()
        enriched_state.update({
            "cache_schema_version": self.schema_version,
            "generated_at": int(time.time()),
            "summary": {
                "module_count": len(module_graph.get("modules") or {}),
                "relation_count": len(module_graph.get("relations") or []),
                "topic_count": len(topic_index),
            }
        })
        self.repository.save_scan_state(enriched_state)
        self.repository.set_metadata("last_generated_at", str(int(time.time())))
