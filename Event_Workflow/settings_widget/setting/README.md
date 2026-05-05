### Component Responsibilities

| Module | Responsibility |
|---|---|
| **cach_helper.py** | Cache/storage façade for the scan store. Coordinates `CacheManager`, schema versioning, scan summary persistence, and classifier-facing cache helpers. Does not own `settings.json` writes. |
| **settings_repository.py** | Configuration storage façade for `settings.json`. Owns load/save bundling for scan paths, classify script/info, and path rules; the only module that calls persistence helpers directly. |
| **scan_controller.py** | Scan execution controller for the settings screen. Owns background scan thread lifecycle, emits scan completion/failure state. Execution control lives outside the UI widget layer. |
| **scan_pipeline.py** | Unified scan orchestrator. Integrates `InternalTopicScanner` and `ModuleScanner`, builds topic/module outputs, and coordinates repository-backed incremental scans. |
| **sqlite_repository.py** | SQLite persistence for scan results (schema v8). Owns schema integrity and CRUD for `file_inventory`, `pub_sub_mapping`, `topic_index_cache`, `module_relations_cache`, and `scan_state`. |
| **ui_modules_tab.py** | UI-only module/classification tab. Edits classify scripts, renders module tables, and delegates scan execution to `scan_controller.py`. |
| **ui_node_design.py** | UI-only node styling tab. Edits classify-info visual attributes and emits normalised style payloads back to the dialog. |
| **ui_paths_tab.py** | UI-only path/rule tab. Edits scan roots and path rules, then delegates persistence to `settings_repository.py`. |

### Schema v8 — pub_sub_mapping

`publishes_json`, `subscribes_json`, `publish_sites_json`, and `subscribe_sites_json` columns have been removed from `file_inventory`.
Topic-to-file associations are now stored in the normalised `pub_sub_mapping` table:

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | Auto-increment surrogate key |
| `path` | TEXT | Relative file path (FK to `file_inventory.path`) |
| `topic_name` | TEXT | Full `Topics.*` constant string |
| `type` | TEXT | `'publishes'` or `'subscribes'` |

`publish_sites_json` and `subscribe_sites_json` (call-site location objects) are **not stored in SQLite** — they cause significant write delays during scan. When location detail is needed, read from `tools/ai_interface_tool/topic_mapping_context.json`.

### Responsibility Clarification After Refactor

- Settings persistence is exclusively owned by `settings_repository.py`.
- Scan execution thread responsibility is separated into `scan_controller.py`; `ui_modules_tab.py` only consumes execution state.
- `cach_helper.py` retains its cache/SQLite responsibilities, separate from settings storage.
- `CacheManager.save_settings()` has been fully removed. All callers use `SettingsRepository` directly.
- `setting_Interact/` has been split: `classification/classifier.py` owns the unified Classifier class; `settings_schema/workflow_settings.py` owns schema/storage helpers. `setting_Interact/__init__.py` is kept as a backward-compatible re-export surface.
- `HtmlAdapter` lives in `Event_Workflow/rendering/html_adapter.py`; `html_renderers.py` re-exports it.