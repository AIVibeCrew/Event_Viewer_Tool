# tools/user_interface_tool/Event_Workflow/settings_widget/settings_dialog.py
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .setting.cach_helper import CacheManager
from .setting.scan_pipeline import ScanPipeline
from .setting.settings_repository import SettingsRepository
from .setting.ui_modules_tab import create_modules_tab
from .setting.ui_node_design import create_node_design_tab
from .setting.ui_paths_tab import create_paths_tab

def create_settings_dialog(qt: "SimpleNamespace", repo_root: Path):

    class SettingsDialog((qt.QDialog)):
        scanFinished = qt.pyqtSignal(dict)
        PathsTab = staticmethod(create_paths_tab)
        ModulesTab = staticmethod(create_modules_tab)
        NodeDesignTab = staticmethod(create_node_design_tab)

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self.qt = qt
            self.ew_dir = Path(__file__).resolve().parent.parent
            self.cache_mgr = CacheManager(self.ew_dir, repo_root)
            self.repo_root = repo_root
            self.settings_repo = SettingsRepository(self.repo_root, self.cache_mgr.settings_file)

            saved_bundle = self.settings_repo.load_bundle()
            self.current_scan_roots = list(saved_bundle.scan_paths)
            self.module_role_overrides = dict(saved_bundle.module_role_overrides)
            self.classify_script_json = dict(saved_bundle.classify_script)
            self.classify_info_json = dict(saved_bundle.classify_info)
            self.path_rules_text = saved_bundle.path_rules
            self.current_scan_data: dict[str, Any] = {}

            self.pipeline = ScanPipeline(repo_root, self.cache_mgr, self.classify_script_json)

            self.setWindowTitle("Event Workflow - Scanner Settings")
            self.resize(1200, 780)
            self._build_shell_ui()
            self._connect_tab_signals()
            self.paths_tab.load_path_panel()
            self.modules_tab.render_scripts_from_json()
            self.node_design_tab.render_classify_info_from_json()
            self._refresh_scan_status(self.pipeline.repository.load_scan_state())

        def _refresh_scan_status(
            self,
            scan_state: dict[str, Any] | None = None,
            topic_health: dict[str, Any] | None = None,
        ) -> None:
            state = scan_state or {}
            self.last_scan_label.setText(
                f"Last Incremental: {state.get('last_incremental_scan_at') or '-'}"
            )
            self.changed_files_label.setText(
                f"Changed: {state.get('changed_file_count', 0)} / Deleted: {state.get('deleted_file_count', 0)}"
            )
            counts = ((topic_health or {}).get("summary") or {}).get("counts") or {}
            self.health_label.setText(
                "Topic Health: "
                f"incomplete={counts.get('incomplete_flow', 0)} "
                f"(pub_only={counts.get('publisher_only', 0)}, sub_only={counts.get('subscriber_only', 0)})"
            )

        def _save_settings(self) -> None:
            self.settings_repo.save_bundle(
                scan_paths=self.current_scan_roots,
                module_role_overrides=self.module_role_overrides,
                classify_script=self.classify_script_json,
                classify_info=self.classify_info_json,
                path_rules=self.path_rules_text,
            )

        def _set_status(self, message: str) -> None:
            self.status_label.setText(str(message))

        def _connect_tab_signals(self) -> None:
            self.paths_tab.pathsChanged.connect(self._save_settings)
            self.paths_tab.pathRulesChanged.connect(self._on_path_rules_changed)
            self.paths_tab.statusMessage.connect(self._set_status)
            self.modules_tab.classifyScriptChanged.connect(self._save_settings)
            self.modules_tab.scanCompleted.connect(self._on_scan_completed)
            self.modules_tab.statusMessage.connect(self._set_status)
            self.node_design_tab.classifyInfoChanged.connect(self._save_settings)
            self.node_design_tab.statusMessage.connect(self._set_status)

        def _on_path_rules_changed(self, value: str) -> None:
            self.path_rules_text = str(value or "")
            self._save_settings()

        def _on_scan_completed(self, data: dict[str, Any]) -> None:
            self.current_scan_data = dict(data or {})
            self._refresh_scan_status(
                (data or {}).get("scan_state"),
                (data or {}).get("topic_health"),
            )
            self.paths_tab.load_path_panel()
            self.scanFinished.emit(dict(data or {}))

        def _build_shell_ui(self) -> None:
            layout = qt.QVBoxLayout(self)
            layout.setContentsMargins(10, 10, 10, 10)
            layout.setSpacing(8)

            header = qt.QLabel("Event Workflow - Scanner Settings")
            header.setStyleSheet("font-weight: bold; font-size: 14px;")
            layout.addWidget(header)

            info_layout = qt.QHBoxLayout()
            self.paths_label = qt.QLabel("Scan Paths: ...")
            self.db_label = qt.QLabel("DB: ...")
            self.cache_label = qt.QLabel("Summary: ...")
            self.version_label = qt.QLabel("Schema: ...")
            self.last_scan_label = qt.QLabel("Last Incremental: -")
            self.changed_files_label = qt.QLabel("Changed: 0 / Deleted: 0")
            self.health_label = qt.QLabel("Topic Health: incomplete=0 (pub_only=0, sub_only=0)")
            info_layout.addWidget(self.paths_label)
            info_layout.addWidget(self.db_label)
            info_layout.addWidget(self.cache_label)
            info_layout.addWidget(self.version_label)
            info_layout.addWidget(self.last_scan_label)
            info_layout.addWidget(self.changed_files_label)
            info_layout.addWidget(self.health_label)
            info_layout.addStretch()
            layout.addLayout(info_layout)

            tabs = qt.QTabWidget()

            self.paths_tab = self.PathsTab(self)
            self.modules_tab = self.ModulesTab(self)
            self.node_design_tab = self.NodeDesignTab(self)

            tabs.addTab(self.paths_tab.widget, "스캔 경로")
            tabs.addTab(self.modules_tab.widget, "모듈/분류")
            tabs.addTab(self.node_design_tab.widget, "노드 디자인")
            layout.addWidget(tabs, 1)

            status_row = qt.QHBoxLayout()
            self.status_label = qt.QLabel("준비 완료")
            status_row.addWidget(self.status_label)
            status_row.addStretch()
            self.scan_btn = qt.QPushButton("스캔 실행")
            self.scan_btn.clicked.connect(self.modules_tab.request_scan)
            self.full_rebuild_btn = qt.QPushButton("전체 재구축")
            self.full_rebuild_btn.clicked.connect(lambda: self.modules_tab.request_scan(force_full_rebuild=True))
            close_btn = qt.QPushButton("닫기")
            close_btn.clicked.connect(self.hide)
            status_row.addWidget(self.scan_btn)
            status_row.addWidget(self.full_rebuild_btn)
            status_row.addWidget(close_btn)
            layout.addLayout(status_row)

    return SettingsDialog
