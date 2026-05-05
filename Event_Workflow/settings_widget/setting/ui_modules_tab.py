# tools\user_interface_tool\Event_Workflow\settings_widget\setting\ui_modules_tab.py
from __future__ import annotations

from pathlib import Path

from .cach_helper import Classifier
from .scan_controller import create_scan_controller


def create_modules_tab(parent):
    qt = parent.qt
    ScanController = create_scan_controller(qt)

    class ModulesTab(qt.QObject):
        classifyScriptChanged = qt.pyqtSignal(dict)
        scanCompleted = qt.pyqtSignal(dict)
        statusMessage = qt.pyqtSignal(str)

        def __init__(self, parent):
            super().__init__(parent)
            self.parent = parent
            self.ui = getattr(parent, "ui", None)
            self.module_widgets = []
            self._suspend_autosave = False
            self._scan_controller = ScanController(self)
            self.widget = qt.QWidget()
            self._build_ui()
            self._scan_controller.scanFinished.connect(self._on_scan_finished)
            self._scan_controller.scanFailed.connect(self._on_scan_failed)
            self._scan_controller.scanStateChanged.connect(self._on_scan_state_changed)

        def _build_ui(self) -> None:
            layout = qt.QVBoxLayout(self.widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(6)

            editor_row = qt.QHBoxLayout()
            editor_row.setContentsMargins(0, 0, 0, 0)
            editor_row.setSpacing(8)

            type_layer = qt.QWidget()
            type_layer.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Expanding)
            type_layout = qt.QVBoxLayout(type_layer)
            type_layout.setContentsMargins(6, 6, 6, 6)
            type_layout.setSpacing(4)
            type_layout.addWidget(qt.QLabel("타입 관리 스크립트 레이어"))
            self.type_script_editor = qt.QPlainTextEdit()
            self.type_script_editor.setPlaceholderText("[View]\n[Controller]\n[Service]")
            self.type_script_editor.textChanged.connect(self.auto_save_script)
            type_layout.addWidget(self.type_script_editor, 1)
            editor_row.addWidget(type_layer, 1)

            classify_layer = qt.QWidget()
            classify_layer.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Expanding)
            classify_layout = qt.QVBoxLayout(classify_layer)
            classify_layout.setContentsMargins(0, 0, 0, 0)
            classify_layout.setSpacing(6)

            classify_body = qt.QHBoxLayout()
            classify_body.setContentsMargins(0, 0, 0, 0)
            classify_body.setSpacing(8)

            classify_script_layout = qt.QWidget()
            classify_script_layout.setMinimumSize(500, 350)
            classify_script_layout.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Expanding)
            classify_script_box = qt.QVBoxLayout(classify_script_layout)
            classify_script_box.setContentsMargins(1, 1, 1, 1)
            classify_script_box.setSpacing(2)
            classify_script_box.addWidget(qt.QLabel("classify 스크립트 레이어 (직접경로 / 키워드 / 경로패턴)"))
            self.classify_main_editor = qt.QPlainTextEdit()
            self.classify_main_editor.setPlaceholderText(
                '"C:\\Users\\user\\Documents\\github\\turbo-system\\client\\ui\\main_window.py" = [View]\n'
                'key "show" = [View]\n'
                'key "__init__.py" = exclude\n'
                '"extended_features/**/event/*" = [event(plugin)]'
            )
            self.classify_main_editor.textChanged.connect(self.auto_save_script)
            classify_script_box.addWidget(self.classify_main_editor, 1)
            classify_body.addWidget(classify_script_layout, 3)

            classify_defaults = qt.QWidget()
            classify_defaults.setMinimumWidth(200)
            classify_defaults.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Expanding)
            classify_defaults_layout = qt.QVBoxLayout(classify_defaults)
            classify_defaults_layout.setContentsMargins(1, 1, 1, 1)
            classify_defaults_layout.setSpacing(2)
            classify_defaults_layout.addWidget(qt.QLabel("기본 셋팅 스크립트 레이어"))
            self.classify_defaults_editor = qt.QPlainTextEdit()
            self.classify_defaults_editor.setPlaceholderText('"_dialog" = [View]\n"_controller" = [Controller]')
            self.classify_defaults_editor.textChanged.connect(self.auto_save_script)
            classify_defaults_layout.addWidget(self.classify_defaults_editor, 1)
            classify_body.addWidget(classify_defaults, 1)

            classify_layout.addLayout(classify_body, 1)

            builder_row = qt.QHBoxLayout()
            builder_row.setContentsMargins(0, 0, 0, 0)
            builder_row.setSpacing(10)
            builder_row.setSizeConstraint(qt.QLayout.SizeConstraint.SetFixedSize)
            self.rule_lhs_input = qt.QLineEdit()
            self.rule_lhs_input.setPlaceholderText("규칙 왼쪽 값: 경로/키워드")
            self.rule_role_input = qt.QLineEdit()
            self.rule_role_input.setPlaceholderText("역할 입력")
            direct_btn = qt.QPushButton("직접경로")
            direct_btn.clicked.connect(lambda: self.append_rule_line("direct"))
            keyword_btn = qt.QPushButton("키워드")
            keyword_btn.clicked.connect(lambda: self.append_rule_line("keyword"))
            pattern_btn = qt.QPushButton("경로패턴")
            pattern_btn.clicked.connect(lambda: self.append_rule_line("pattern"))
            builder_row.addWidget(self.rule_lhs_input, 1)
            builder_row.addWidget(self.rule_role_input, 1)
            builder_row.addWidget(direct_btn)
            builder_row.addWidget(keyword_btn)
            builder_row.addWidget(pattern_btn)
            classify_layout.addLayout(builder_row)
            editor_row.addWidget(classify_layer, 3)
            layout.addLayout(editor_row, 1)

            self.modules_table = qt.QTableWidget()
            self.modules_table.setColumnCount(6)
            self.modules_table.setHorizontalHeaderLabels(["모듈명", "경로", "타입", "Pub", "Sub", "그룹"])
            self.modules_table.setSelectionBehavior(qt.QAbstractItemView.SelectionBehavior.SelectItems)
            self.modules_table.setSelectionMode(qt.QAbstractItemView.SelectionMode.ExtendedSelection)
            self.modules_table.setSortingEnabled(False)
            self.modules_table.setMinimumHeight(350)
            self.modules_table.horizontalHeader().sectionClicked.connect(self.sort_modules_by_column)
            layout.addWidget(self.modules_table, 1)

            copy_shortcut = qt.QShortcut(qt.QKeySequence.StandardKey.Copy, self.modules_table)
            copy_shortcut.activated.connect(self.copy_selected_module_names)
            paste_shortcut = qt.QShortcut(qt.QKeySequence.StandardKey.Paste, self.modules_table)
            paste_shortcut.activated.connect(self.paste_column_values)

            self.module_widgets = [
                self.type_script_editor,
                self.classify_main_editor,
                self.classify_defaults_editor,
                self.modules_table,
                self.rule_lhs_input,
                self.rule_role_input,
            ]

        def auto_save_script(self) -> None:
            if self._suspend_autosave:
                return
            self.save_classify_scripts(show_status=False)

        def render_scripts_from_json(self) -> None:
            self._suspend_autosave = True
            lines: list[str] = []
            for path_rule, role in self.parent.classify_script_json.get("direct_paths", {}).items():
                lines.append(f'"{path_rule}" = [{role}]')
            for keyword, role in self.parent.classify_script_json.get("name_keywords", {}).items():
                lines.append(f'key "{keyword}" = [{role}]')
            for pattern, role in self.parent.classify_script_json.get("path_patterns", {}).items():
                lines.append(f'"{pattern}" = [{role}]')
            self.classify_main_editor.setPlainText("\n".join(lines))

            default_lines = []
            for suffix, role in self.parent.classify_script_json.get("defaults", {}).items():
                default_lines.append(f'"{suffix}" = [{role}]')
            self.classify_defaults_editor.setPlainText("\n".join(default_lines))

            type_lines = [f'[{role}]' for role in self.parent.classify_script_json.get("types", [])]
            self.type_script_editor.setPlainText("\n".join(type_lines))
            self._suspend_autosave = False
            self.refresh_role_completer()

        def copy_selected_module_names(self) -> None:
            indexes = self.modules_table.selectionModel().selectedIndexes()
            if not indexes:
                self.statusMessage.emit("복사할 모듈을 선택하세요")
                return
            rows = sorted({idx.row() for idx in indexes})
            names: list[str] = []
            for row in rows:
                item = self.modules_table.item(row, 0)
                if item and item.text().strip():
                    names.append(item.text().strip())
            if not names:
                self.statusMessage.emit("복사할 모듈명이 없습니다")
                return
            qt.QApplication.clipboard().setText("\n".join(names))
            self.statusMessage.emit(f"모듈명 {len(names)}개 복사 완료")

        def paste_column_values(self) -> None:
            current = self.modules_table.currentIndex()
            if not current.isValid():
                self.statusMessage.emit("붙여넣기 시작 셀을 선택하세요")
                return
            col = current.column()
            if col > 2:
                self.statusMessage.emit("붙여넣기는 모듈명/경로/타입 컬럼만 지원합니다")
                return
            text = qt.QApplication.clipboard().text()
            if not text.strip():
                self.statusMessage.emit("클립보드가 비어 있습니다")
                return
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            if not lines:
                return
            row = current.row()
            max_row = self.modules_table.rowCount() - 1
            applied = 0
            for value in lines:
                if row > max_row:
                    break
                item = self.modules_table.item(row, col)
                if item is None:
                    item = qt.QTableWidgetItem("")
                    self.modules_table.setItem(row, col, item)
                item.setText(value)
                applied += 1
                row += 1
            self.statusMessage.emit(f"컬럼 값 {applied}개 붙여넣기 완료")

        def sort_modules_by_column(self, section: int) -> None:
            if section not in (0, 1, 2):
                self.statusMessage.emit("정렬은 모듈명/경로/타입 컬럼만 지원합니다")
                return
            self.modules_table.sortItems(section, qt.Qt.SortOrder.AscendingOrder)

        def collect_type_list(self) -> list[str]:
            values = set()
            for raw in self.type_script_editor.toPlainText().splitlines():
                line = raw.strip()
                if not line:
                    continue
                if line.startswith("[") and line.endswith("]") and len(line) > 2:
                    line = line[1:-1].strip()
                visible = Classifier.visible_type_name(line)
                if visible:
                    values.add(visible)
            if not values:
                values.update(
                    str(role).strip()
                    for role in self.parent.classify_script_json.get("defaults", {}).values()
                    if Classifier.visible_type_name(role)
                )
            for role in self.parent.classify_info_json.keys():
                visible = Classifier.visible_type_name(role)
                if visible:
                    values.add(visible)
            values.add("Other")
            return sorted(values)

        def refresh_role_completer(self) -> None:
            types = self.collect_type_list()
            completer = qt.QCompleter(types, self.parent)
            completer.setCaseSensitivity(qt.Qt.CaseSensitivity.CaseInsensitive)
            self.rule_role_input.setCompleter(completer)

        def append_type_line(self) -> None:
            role = Classifier.visible_type_name(self.rule_role_input.text().strip())
            if not role:
                self.statusMessage.emit("표시 가능한 타입만 추가할 수 있습니다")
                return
            current = self.type_script_editor.toPlainText().rstrip()
            line = f"[{role}]"
            self.type_script_editor.setPlainText(current + "\n" + line if current else line)
            self.refresh_role_completer()

        def append_rule_line(self, rule_mode: str) -> None:
            lhs = self.rule_lhs_input.text().strip()
            role = self.rule_role_input.text().strip()
            if not lhs or not role:
                self.statusMessage.emit("규칙 값과 역할을 모두 입력하세요")
                return
            line = f'key "{lhs}" = [{role}]' if rule_mode == "keyword" else f'"{lhs}" = [{role}]'
            current = self.classify_main_editor.toPlainText().rstrip()
            self.classify_main_editor.setPlainText(current + "\n" + line if current else line)

        def build_script_json_from_editor(self) -> dict:
            parsed = Classifier.parse_script_texts(
                self.classify_main_editor.toPlainText(),
                self.classify_defaults_editor.toPlainText(),
            )
            parsed["types"] = self.collect_type_list()
            return parsed

        def save_classify_scripts(self, show_status: bool = True) -> bool:
            try:
                script_json = self.build_script_json_from_editor()
                normalized_script = self.parent.pipeline.script_manager.normalize_script_json(script_json)
                self.parent.classify_script_json = normalized_script
                self.parent.pipeline.update_classify_script(normalized_script)
                self.classifyScriptChanged.emit(dict(normalized_script))
                if show_status:
                    self.statusMessage.emit("분류 스크립트 저장 완료")
                return True
            except Exception as exc:
                if show_status:
                    self.statusMessage.emit(f"스크립트 저장 오류: {exc}")
                return False

        def populate_modules_table(self) -> None:
            self.modules_table.setRowCount(0)
            module_graph = self.parent.current_scan_data.get("module_graph", {})
            modules = module_graph.get("modules", {}) if isinstance(module_graph, dict) else {}
            sorted_items = sorted(modules.items(), key=lambda kv: kv[0])

            for row, (module_name, info) in enumerate(sorted_items):
                self.modules_table.insertRow(row)

                file_name = Path(str(info.get("path") or module_name)).name
                name_item = qt.QTableWidgetItem(file_name)
                name_item.setFlags(name_item.flags() & ~qt.Qt.ItemFlag.ItemIsEditable)
                self.modules_table.setItem(row, 0, name_item)

                path_item = qt.QTableWidgetItem(str(info.get("path") or ""))
                path_item.setFlags(path_item.flags() & ~qt.Qt.ItemFlag.ItemIsEditable)
                self.modules_table.setItem(row, 1, path_item)

                display_type = Classifier.classify_entity("module", title=module_name, meta=info).get(
                    "display_type",
                    str(info.get("role") or "Other"),
                )
                role_item = qt.QTableWidgetItem(str(display_type))
                role_item.setFlags(role_item.flags() & ~qt.Qt.ItemFlag.ItemIsEditable)
                self.modules_table.setItem(row, 2, role_item)

                pub_item = qt.QTableWidgetItem(str(info.get("publish_count") or 0))
                pub_item.setFlags(pub_item.flags() & ~qt.Qt.ItemFlag.ItemIsEditable)
                self.modules_table.setItem(row, 3, pub_item)

                sub_item = qt.QTableWidgetItem(str(info.get("subscribe_count") or 0))
                sub_item.setFlags(sub_item.flags() & ~qt.Qt.ItemFlag.ItemIsEditable)
                self.modules_table.setItem(row, 4, sub_item)

                group_item = qt.QTableWidgetItem(str(info.get("group") or ""))
                group_item.setFlags(group_item.flags() & ~qt.Qt.ItemFlag.ItemIsEditable)
                self.modules_table.setItem(row, 5, group_item)

            self.modules_table.resizeColumnsToContents()

        def request_scan(self, force_full_rebuild: bool = False) -> None:
            if self._scan_controller.is_running():
                self.statusMessage.emit("이미 스캔이 실행 중입니다")
                return

            self.statusMessage.emit("스캔 중...")
            try:
                if not self.save_classify_scripts(show_status=False):
                    return
                started = self._scan_controller.start_scan(
                    pipeline=self.parent.pipeline,
                    scan_roots=self.parent.current_scan_roots,
                    force_full_rebuild=force_full_rebuild,
                )
                if not started:
                    self.statusMessage.emit("이미 스캔이 실행 중입니다")
            except Exception as exc:
                self.statusMessage.emit(f"스캔 시작 오류: {exc}")

        @qt.qt_slot(dict)
        def _on_scan_finished(self, data: dict) -> None:
            self.parent.current_scan_data = dict(data or {})
            self.populate_modules_table()
            self.scanCompleted.emit(dict(data or {}))
            module_count = len(((data or {}).get("module_graph") or {}).get("modules") or {})
            mode = ((data or {}).get("scan_state") or {}).get("mode") or "unknown"
            self.statusMessage.emit(f"스캔 완료: {module_count}개 모듈 ({mode})")

        @qt.qt_slot(str)
        def _on_scan_failed(self, error_message: str) -> None:
            self.statusMessage.emit(f"스캔 오류: {error_message}")

        @qt.qt_slot(bool)
        def _on_scan_state_changed(self, running: bool) -> None:
            self.parent.scan_btn.setEnabled(not running)
            self.parent.full_rebuild_btn.setEnabled(not running)

    return ModulesTab(parent)
