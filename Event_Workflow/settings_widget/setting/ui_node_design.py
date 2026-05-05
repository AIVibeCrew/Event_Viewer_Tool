# tools\user_interface_tool\Event_Workflow\settings_widget\setting\ui_node_design.py
from __future__ import annotations

from .cach_helper import build_default_classify_info, normalize_classify_info


def create_node_design_tab(parent):
    qt = parent.qt

    class NodeDesignTab(qt.QObject):
        classifyInfoChanged = qt.pyqtSignal(dict)
        statusMessage = qt.pyqtSignal(str)

        def __init__(self, parent):
            super().__init__(parent)
            self.parent = parent
            self.ui = getattr(parent, "ui", None)
            self.node_design_widgets = []
            self.widget = qt.QWidget()
            self._build_ui()

        def _build_ui(self) -> None:
            layout = qt.QVBoxLayout(self.widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(6)

            layout.addWidget(qt.QLabel("classify_info 역할 스타일"))
            tables_splitter = qt.QSplitter(qt.Qt.Orientation.Vertical)
            self.role_table = qt.QTableWidget()
            self.role_table.setColumnCount(10)
            self.role_table.setHorizontalHeaderLabels([
                "타입",
                "label",
                "nav_tag",
                "mermaid_class",
                "node_shape",
                "detail_css_class",
                "color",
                "stroke_color",
                "text_color",
                "font_size",
            ])
            self.role_table.setMinimumHeight(350)
            self.role_table.cellDoubleClicked.connect(self._handle_role_color_pick)
            tables_splitter.addWidget(self.role_table)

            self.state_table = qt.QTableWidget()
            self.state_table.setColumnCount(5)
            self.state_table.setHorizontalHeaderLabels([
                "state",
                "color",
                "stroke_color",
                "text_color",
                "font_size",
            ])
            self.state_table.setMinimumHeight(90)
            self.state_table.cellDoubleClicked.connect(self._handle_state_color_pick)
            tables_splitter.addWidget(self.state_table)
            tables_splitter.setSizes([560, 140])
            layout.addWidget(tables_splitter, 1)

            button_row = qt.QHBoxLayout()
            reload_btn = qt.QPushButton("새로고침")
            reload_btn.clicked.connect(self.render_classify_info_from_json)
            save_btn = qt.QPushButton("디자인 저장")
            save_btn.clicked.connect(self.save_classify_info)
            button_row.addWidget(reload_btn)
            button_row.addWidget(save_btn)
            button_row.addStretch()
            layout.addLayout(button_row)

            self.node_design_widgets = [self.role_table, self.state_table, reload_btn, save_btn]

        def showColorDialog(self):
            color = qt.QColorDialog.getColor(parent=self.widget)
            return color if color.isValid() else None

        def _apply_color_to_item(self, item, color_name: str) -> None:
            if item is None:
                return
            item.setText(color_name)
            item.setBackground(qt.QColor(color_name))

        def _handle_role_color_pick(self, row: int, column: int) -> None:
            if column not in (6, 7, 8):
                return
            color = self.showColorDialog()
            if color is None:
                return
            self._apply_color_to_item(self.role_table.item(row, column), color.name())

        def _handle_state_color_pick(self, row: int, column: int) -> None:
            if column not in (1, 2, 3):
                return
            color = self.showColorDialog()
            if color is None:
                return
            self._apply_color_to_item(self.state_table.item(row, column), color.name())

        def _make_item(self, value: str, *, editable: bool = True):
            item = qt.QTableWidgetItem(str(value or ""))
            if not editable:
                item.setFlags(item.flags() & ~qt.Qt.ItemFlag.ItemIsEditable)
            if str(value or "").startswith("#"):
                item.setBackground(qt.QColor(str(value)))
            return item

        def render_classify_info_from_json(self) -> None:
            classify_info = dict(self.parent.classify_info_json or build_default_classify_info())
            role_entries = [(role, info) for role, info in classify_info.items() if role != "state"]
            role_entries.sort(key=lambda item: item[0].lower())
            self.role_table.setRowCount(len(role_entries))
            for row, (role, info) in enumerate(role_entries):
                self.role_table.setItem(row, 0, self._make_item(role, editable=False))
                self.role_table.setItem(row, 1, self._make_item(info.get("label", "")))
                self.role_table.setItem(row, 2, self._make_item(info.get("nav_tag", "")))
                self.role_table.setItem(row, 3, self._make_item(info.get("mermaid_class", "")))
                self.role_table.setItem(row, 4, self._make_item(info.get("node_shape", "")))
                self.role_table.setItem(row, 5, self._make_item(info.get("detail_css_class", "")))
                self.role_table.setItem(row, 6, self._make_item(info.get("color", "")))
                self.role_table.setItem(row, 7, self._make_item(info.get("stroke_color", "")))
                self.role_table.setItem(row, 8, self._make_item(info.get("text_color", "")))
                self.role_table.setItem(row, 9, self._make_item(info.get("font_size", "")))

            state_entries = dict(classify_info.get("state") or {})
            ordered_states = ["issue", "plugin", "selected"]
            self.state_table.setRowCount(len(ordered_states))
            for row, state_name in enumerate(ordered_states):
                info = dict(state_entries.get(state_name) or {})
                self.state_table.setItem(row, 0, self._make_item(state_name, editable=False))
                self.state_table.setItem(row, 1, self._make_item(info.get("color", "")))
                self.state_table.setItem(row, 2, self._make_item(info.get("stroke_color", "")))
                self.state_table.setItem(row, 3, self._make_item(info.get("text_color", "")))
                self.state_table.setItem(row, 4, self._make_item(info.get("font_size", "")))

            self.role_table.resizeColumnsToContents()
            self.state_table.resizeColumnsToContents()

        def build_classify_info_from_table(self) -> dict:
            payload = {"state": {}}
            for row in range(self.role_table.rowCount()):
                role_item = self.role_table.item(row, 0)
                role = role_item.text().strip() if role_item else ""
                if not role:
                    continue
                payload[role] = {
                    "label": self.role_table.item(row, 1).text().strip() if self.role_table.item(row, 1) else "",
                    "nav_tag": self.role_table.item(row, 2).text().strip() if self.role_table.item(row, 2) else "",
                    "mermaid_class": self.role_table.item(row, 3).text().strip() if self.role_table.item(row, 3) else "",
                    "node_shape": self.role_table.item(row, 4).text().strip() if self.role_table.item(row, 4) else "",
                    "detail_css_class": self.role_table.item(row, 5).text().strip() if self.role_table.item(row, 5) else "",
                    "color": self.role_table.item(row, 6).text().strip() if self.role_table.item(row, 6) else "",
                    "stroke_color": self.role_table.item(row, 7).text().strip() if self.role_table.item(row, 7) else "",
                    "text_color": self.role_table.item(row, 8).text().strip() if self.role_table.item(row, 8) else "",
                    "font_size": self.role_table.item(row, 9).text().strip() if self.role_table.item(row, 9) else "",
                }

            for row in range(self.state_table.rowCount()):
                state_item = self.state_table.item(row, 0)
                state_name = state_item.text().strip() if state_item else ""
                if not state_name:
                    continue
                payload["state"][state_name] = {
                    "color": self.state_table.item(row, 1).text().strip() if self.state_table.item(row, 1) else "",
                    "stroke_color": self.state_table.item(row, 2).text().strip() if self.state_table.item(row, 2) else "",
                    "text_color": self.state_table.item(row, 3).text().strip() if self.state_table.item(row, 3) else "",
                    "font_size": self.state_table.item(row, 4).text().strip() if self.state_table.item(row, 4) else "",
                }
            return normalize_classify_info(payload)

        def save_classify_info(self) -> None:
            try:
                classify_info = self.build_classify_info_from_table()
                self.parent.classify_info_json = classify_info
                self.classifyInfoChanged.emit(dict(classify_info))
                self.statusMessage.emit("노드 디자인 저장 완료")
            except Exception as exc:
                self.statusMessage.emit(f"노드 디자인 저장 오류: {exc}")

    return NodeDesignTab(parent)