# tools\user_interface_tool\Event_Workflow\settings_widget\setting\ui_paths_tab.py
from __future__ import annotations

import fnmatch
from pathlib import Path


def create_paths_tab(parent):
    qt = parent.qt

    class PathsTab(qt.QObject):
        pathsChanged = qt.pyqtSignal(list)
        pathRulesChanged = qt.pyqtSignal(str)
        statusMessage = qt.pyqtSignal(str)

        def __init__(self, parent):
            super().__init__(parent)
            self.parent = parent
            self.ui = getattr(parent, "ui", None)
            self.path_widgets = []
            self.widget = qt.QWidget()
            self._build_ui()

        def _build_ui(self) -> None:
            main_layout = qt.QHBoxLayout(self.widget)
            main_layout.setContentsMargins(0, 0, 0, 0)
            main_layout.setSpacing(8)

            path_rules_panel = qt.QWidget()
            panel_layout = qt.QVBoxLayout(path_rules_panel)
            panel_layout.setContentsMargins(0, 0, 0, 0)
            panel_layout.setSpacing(4)

            panel_layout.addWidget(qt.QLabel("제외경로 및 파일"))

            self.path_rules_script = qt.QPlainTextEdit()
            self.path_rules_script.setPlaceholderText("경로 지정 룰을 작성하세요. 예:\n# 예시\n*.log\nbuild/\ntemp/")
            self.path_rules_script.setMinimumSize(900, 120)
            self.path_rules_script.setMaximumHeight(120)
            self.path_rules_script.setPlainText(str(self.parent.path_rules_text or ""))
            self.path_rules_script.textChanged.connect(self.auto_save_path_rules)

            button_row = qt.QHBoxLayout()
            button_row.setSpacing(2)
            button_row.setContentsMargins(0, 0, 0, 0)
            add_folder_btn = qt.QPushButton("폴더 추가")
            add_folder_btn.clicked.connect(self.add_scan_folder)
            add_files_btn = qt.QPushButton("파일 추가(복수)")
            add_files_btn.clicked.connect(self.add_scan_files)
            remove_path_btn = qt.QPushButton("선택 제거")
            remove_path_btn.clicked.connect(self.remove_selected_path)
            reset_path_btn = qt.QPushButton("기본 경로")
            reset_path_btn.clicked.connect(self.reset_paths)
            button_row.addWidget(add_folder_btn)
            button_row.addWidget(add_files_btn)
            button_row.addWidget(remove_path_btn)
            button_row.addWidget(reset_path_btn)
            button_row.addStretch()
            panel_layout.addLayout(button_row)
            panel_layout.addWidget(self.path_rules_script)

            self.module_list_widget = qt.QListWidget()
            self.module_list_widget.setMinimumSize(900, 350)
            self.module_list_widget.currentItemChanged.connect(self._sync_registered_modules)

            module_list_panel = qt.QWidget()
            right_layout = qt.QVBoxLayout(module_list_panel)
            right_layout.setContentsMargins(0, 0, 0, 0)
            right_layout.setSpacing(6)
            right_layout.addWidget(qt.QLabel("등록 모듈 리스트"))
            self.registered_modules_list_widget = qt.QListWidget()
            self.registered_modules_list_widget.setMinimumSize(300, 720)
            right_layout.addWidget(self.registered_modules_list_widget, 1)
            panel_layout.addWidget(self.module_list_widget, 1)

            main_layout.addWidget(path_rules_panel, 5)
            main_layout.addWidget(module_list_panel, 2)

            self.path_widgets = [
                self.path_rules_script,
                self.module_list_widget,
                self.registered_modules_list_widget,
                add_folder_btn,
                add_files_btn,
                remove_path_btn,
                reset_path_btn,
            ]

        def auto_save_path_rules(self) -> None:
            new_rules = self.path_rules_script.toPlainText()
            self.parent.path_rules_text = str(new_rules or "")
            self.parent.settings_repo.save_bundle(
                scan_paths=self.parent.current_scan_roots,
                module_role_overrides=self.parent.module_role_overrides,
                classify_script=self.parent.classify_script_json,
                classify_info=self.parent.classify_info_json,
                path_rules=self.parent.path_rules_text,
            )
            self.pathRulesChanged.emit(new_rules)

        def _normalized_rules(self) -> list[str]:
            return [
                line.strip()
                for line in self.path_rules_script.toPlainText().splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]

        def _is_rule_match(self, rule: str, relative_path: str) -> bool:
            normalized = relative_path.replace("\\", "/")
            if rule.endswith("/"):
                return normalized.startswith(rule.rstrip("/"))
            if any(token in rule for token in "*?[]"):
                return fnmatch.fnmatch(normalized, rule)
            return rule in normalized

        def _matches_path_rules(self, relative_path: str) -> bool:
            rules = self._normalized_rules()
            if not rules:
                return True
            return not any(self._is_rule_match(rule, relative_path) for rule in rules)

        def _path_module_map(self) -> dict[str, list[str]]:
            modules = ((self.parent.current_scan_data.get("module_graph") or {}).get("modules") or {})
            repo_root = self.parent.repo_root.resolve()
            mapping: dict[str, list[str]] = {}
            for scan_root in self.parent.current_scan_roots:
                root_path = Path(scan_root).resolve()
                matched: list[str] = []
                for module_name, info in sorted(modules.items()):
                    raw_path = str(info.get("path") or "").strip()
                    if not raw_path:
                        continue
                    module_path = Path(raw_path)
                    if not module_path.is_absolute():
                        module_path = repo_root / module_path
                    try:
                        resolved_module_path = module_path.resolve()
                    except Exception:
                        continue
                    relative_path = resolved_module_path.relative_to(repo_root).as_posix()
                    if not self._matches_path_rules(relative_path):
                        continue
                    if root_path.is_file():
                        if resolved_module_path == root_path:
                            matched.append(module_name)
                        continue
                    try:
                        resolved_module_path.relative_to(root_path)
                        matched.append(module_name)
                    except ValueError:
                        continue
                mapping[str(scan_root)] = matched
            return mapping

        def _render_module_lists(self) -> None:
            path_module_map = self._path_module_map()
            current_key = None
            current_item = self.module_list_widget.currentItem()
            if current_item is not None:
                current_key = current_item.data(qt.Qt.ItemDataRole.UserRole)
            self.module_list_widget.clear()
            for scan_root in self.parent.current_scan_roots:
                root_text = str(scan_root)
                matched = path_module_map.get(root_text, [])
                item = qt.QListWidgetItem(f"{Path(root_text).name} ({len(matched)})")
                item.setData(qt.Qt.ItemDataRole.UserRole, root_text)
                item.setToolTip(root_text)
                self.module_list_widget.addItem(item)
            if current_key:
                for row in range(self.module_list_widget.count()):
                    item = self.module_list_widget.item(row)
                    if item and item.data(qt.Qt.ItemDataRole.UserRole) == current_key:
                        self.module_list_widget.setCurrentRow(row)
                        break
            if self.module_list_widget.count() and self.module_list_widget.currentRow() < 0:
                self.module_list_widget.setCurrentRow(0)
            self._sync_registered_modules()

        def _sync_registered_modules(self, *_args) -> None:
            self.registered_modules_list_widget.clear()
            path_module_map = self._path_module_map()
            current_item = self.module_list_widget.currentItem()
            selected_key = current_item.data(qt.Qt.ItemDataRole.UserRole) if current_item else None
            modules = path_module_map.get(str(selected_key), []) if selected_key else []
            if not modules:
                modules = sorted(
                    module_name
                    for module_name, info in ((self.parent.current_scan_data.get("module_graph") or {}).get("modules") or {}).items()
                    if self._matches_path_rules(str(info.get("path") or ""))
                )
            for module_name in modules:
                self.registered_modules_list_widget.addItem(str(module_name))

        def load_path_panel(self) -> None:
            path_names = " | ".join(Path(str(path)).name for path in self.parent.current_scan_roots)
            self.parent.paths_label.setText(f"Scan Paths: {path_names}")
            self.parent.db_label.setText(f"DB: {self.parent.cache_mgr.db_file.name}")
            self.parent.cache_label.setText(f"Summary: {self.parent.cache_mgr.db_file.name}")
            self.parent.version_label.setText(f"Schema v{self.parent.cache_mgr.schema_version}")
            self._render_module_lists()

        def _commit_paths(self, paths: list[Path]) -> None:
            self.parent.current_scan_roots = [Path(str(path)) for path in paths]
            self.parent.settings_repo.save_bundle(
                scan_paths=self.parent.current_scan_roots,
                module_role_overrides=self.parent.module_role_overrides,
                classify_script=self.parent.classify_script_json,
                classify_info=self.parent.classify_info_json,
                path_rules=self.parent.path_rules_text,
            )
            self.load_path_panel()
            self.pathsChanged.emit([str(path) for path in self.parent.current_scan_roots])

        def add_scan_folder(self) -> None:
            folder = qt.QFileDialog.getExistingDirectory(
                self.parent,
                "스캔할 폴더 선택",
                str(self.parent.repo_root),
            )
            if not folder:
                return
            path = Path(folder)
            if path in self.parent.current_scan_roots:
                self.statusMessage.emit("이미 등록된 경로입니다")
                return
            paths = list(self.parent.current_scan_roots)
            paths.append(path)
            self._commit_paths(paths)
            self.statusMessage.emit("스캔 경로를 추가했습니다")

        def add_scan_files(self) -> None:
            files, _ = qt.QFileDialog.getOpenFileNames(
                self.parent,
                "스캔할 Python 파일 선택",
                str(self.parent.repo_root),
                "Python Files (*.py)",
            )
            if not files:
                return
            paths = list(self.parent.current_scan_roots)
            changed = False
            for raw in files:
                path = Path(raw)
                if path not in paths:
                    paths.append(path)
                    changed = True
            if not changed:
                self.statusMessage.emit("추가할 새 파일이 없습니다")
                return
            self._commit_paths(paths)
            self.statusMessage.emit("스캔 파일을 추가했습니다")

        def remove_selected_path(self) -> None:
            item = self.module_list_widget.currentItem()
            if item is None:
                self.statusMessage.emit("제거할 경로를 선택하세요")
                return
            path = Path(str(item.data(qt.Qt.ItemDataRole.UserRole) or ""))
            paths = [candidate for candidate in self.parent.current_scan_roots if candidate != path]
            self._commit_paths(paths)
            self.statusMessage.emit("선택 경로를 제거했습니다")

        def reset_paths(self) -> None:
            self._commit_paths([
                self.parent.repo_root / "client",
                self.parent.repo_root / "extended_features",
            ])
            self.statusMessage.emit("기본 경로로 재설정했습니다")

    return PathsTab(parent)


