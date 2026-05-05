"""ui_inline_rename_panel.py – Inline Topic Rename Panel for Event Workflow Viewer.

QDialog를 생성하지 않고 detail_panel의 1/2 분할 영역에 임베드되는 인라인 rename 패널.

Factory
-------
``create_inline_rename_panel(qt, repo_root, ew_dir)`` → ``TopicRenamePanel`` class

Features
--------
* 선택된 TOPIC의 Publishers / Subscribers 실시간 표시.
* QComboBox로 네임스페이스 선택, QLineEdit + QCompleter로 상수명 자동완성 입력.
* Preview(Dry-Run) / Apply 버튼으로 일괄 변경.
* 중복 TOPIC 이름 → 통합 여부 확인 메시지.
* 미등록 네임스페이스 입력 → 생성 여부 확인 메시지.
* renameApplied(dict) 시그널로 상위에 결과 전달.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def create_inline_rename_panel(qt, repo_root: Path, ew_dir: Path):
    """Return the ``TopicRenamePanel`` widget class bound to *qt* and *repo_root*."""

    if __package__ in {None, ""}:
        from Event_Workflow.topic_refactor.batch_topic_rename import execute_topic_rename_direct
        from Event_Workflow.settings_widget.settings_schema.workflow_settings import (
            build_ui_scan_roots,
            load_settings_document,
        )
    else:
        from .batch_topic_rename import execute_topic_rename_direct
        from ..settings_widget.settings_schema.workflow_settings import (
            build_ui_scan_roots,
            load_settings_document,
        )

    try:
        _default_scan_roots: list[str] = (
            build_ui_scan_roots(repo_root=repo_root, payload=load_settings_document())
            or ["client", "extended_features"]
        )
    except Exception:
        _default_scan_roots = ["client", "extended_features"]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _normalize(value: str) -> str:
        text = str(value or "").strip().replace(" ", "")
        text = re.sub(r"\.+", ".", text).strip(".")
        if text and not text.startswith("Topics."):
            text = f"Topics.{text}"
        return text

    def _extract_namespaces(graph_index: dict) -> list[str]:
        """Return sorted list of unique namespace paths from all known topics."""
        namespaces: set[str] = set()
        for topic_name in (graph_index.get("topics") or {}):
            parts = topic_name.split(".")
            if len(parts) >= 2:
                namespaces.add(".".join(parts[:-1]))
        return sorted(namespaces)

    # ------------------------------------------------------------------
    # Widget class
    # ------------------------------------------------------------------

    class TopicRenamePanel(qt.QWidget):
        """Inline topic rename panel – embeds in detail_panel 1/2 split area."""

        renameApplied = qt.pyqtSignal(dict)

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._current_topic: str | None = None
            self._graph_index: dict = {}
            self._scan_roots: list[str] = list(_default_scan_roots)
            self._build_ui()

        # -------------------------------------------------------------------
        # UI construction
        # -------------------------------------------------------------------

        def _build_ui(self) -> None:
            lyt = qt.QVBoxLayout(self)
            lyt.setContentsMargins(8, 6, 8, 6)
            lyt.setSpacing(4)
            self.setStyleSheet(
                "background-color:#1e1e1e;color:#d4d4d4;"
                "font-family:'Malgun Gothic',Consolas,monospace;"
            )

            # Header
            self._title_label = qt.QLabel("📝 Topic Rename")
            self._title_label.setStyleSheet(
                "font-weight:bold;font-size:13px;color:#9cdcfe;padding-bottom:2px;"
            )
            lyt.addWidget(self._title_label)

            # Current topic
            cur_row = qt.QHBoxLayout()
            cur_row.addWidget(qt.QLabel("Current:"))
            self._current_label = qt.QLabel("")
            self._current_label.setStyleSheet(
                "color:#ce9178;font-family:monospace;font-size:12px;"
            )
            self._current_label.setTextInteractionFlags(
                qt.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            cur_row.addWidget(self._current_label)
            cur_row.addStretch()
            lyt.addLayout(cur_row)

            # Namespace combo
            ns_row = qt.QHBoxLayout()
            ns_row.addWidget(qt.QLabel("Namespace:"))
            self._ns_combo = qt.QComboBox()
            self._ns_combo.setEditable(True)
            self._ns_combo.setStyleSheet(
                "QComboBox{background:#2d2d2d;color:#9cdcfe;border:1px solid #444;padding:2px 4px;}"
                "QComboBox QAbstractItemView{background:#2d2d2d;color:#d4d4d4;}"
            )
            self._ns_combo.setSizePolicy(
                qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Fixed
            )
            ns_row.addWidget(self._ns_combo)
            lyt.addLayout(ns_row)

            # New constant name + completer
            name_row = qt.QHBoxLayout()
            name_row.addWidget(qt.QLabel("New name:"))
            self._name_edit = qt.QLineEdit()
            self._name_edit.setPlaceholderText("Constant name (e.g. RENAME_DONE)")
            self._name_edit.setStyleSheet(
                "background:#2d2d2d;color:#ce9178;border:1px solid #444;padding:2px 4px;"
            )
            self._completer = qt.QCompleter([])
            self._completer.setCaseSensitivity(qt.Qt.CaseSensitivity.CaseInsensitive)
            self._name_edit.setCompleter(self._completer)
            name_row.addWidget(self._name_edit)
            lyt.addLayout(name_row)

            # Full preview label
            self._preview_label = qt.QLabel("")
            self._preview_label.setStyleSheet(
                "color:#b5cea8;font-family:monospace;font-size:11px;"
                "background:#252526;padding:2px 4px;border-radius:2px;"
            )
            lyt.addWidget(self._preview_label)

            # Publishers list
            lyt.addWidget(qt.QLabel("Publishers:"))
            self._pub_list = qt.QListWidget()
            self._pub_list.setFixedHeight(64)
            self._pub_list.setStyleSheet(
                "background:#252526;color:#4ec9b0;border:none;font-size:11px;"
            )
            self._pub_list.setEditTriggers(
                qt.QAbstractItemView.EditTrigger.NoEditTriggers
            )
            lyt.addWidget(self._pub_list)

            # Subscribers list
            self._sub_label = qt.QLabel("Subscribers:")
            lyt.addWidget(self._sub_label)
            self._sub_list = qt.QListWidget()
            self._sub_list.setFixedHeight(64)
            self._sub_list.setStyleSheet(
                "background:#252526;color:#dcdcaa;border:none;font-size:11px;"
            )
            self._sub_list.setEditTriggers(
                qt.QAbstractItemView.EditTrigger.NoEditTriggers
            )
            self._sub_list.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
            self._sub_list.customContextMenuRequested.connect(self._on_sub_context_menu)
            lyt.addWidget(self._sub_list)

            # Status
            self._status_label = qt.QLabel("")
            self._status_label.setStyleSheet("color:#888;font-size:11px;")
            self._status_label.setWordWrap(True)
            lyt.addWidget(self._status_label)

            # Buttons
            btn_row = qt.QHBoxLayout()
            self._btn_preview = qt.QPushButton("🔍 Preview")
            self._btn_apply = qt.QPushButton("⚡ Apply")
            self._btn_preview.setFixedHeight(26)
            self._btn_apply.setFixedHeight(26)
            self._btn_preview.setStyleSheet(
                "background:#2d6a9f;color:#fff;border-radius:3px;font-weight:bold;"
            )
            self._btn_apply.setStyleSheet(
                "background:#c0392b;color:#fff;border-radius:3px;font-weight:bold;"
            )
            btn_row.addWidget(self._btn_preview)
            btn_row.addWidget(self._btn_apply)
            lyt.addLayout(btn_row)

            lyt.addStretch()

            # Connections
            self._ns_combo.currentTextChanged.connect(self._update_preview)
            self._name_edit.textChanged.connect(self._update_preview)
            self._btn_preview.clicked.connect(lambda: self._execute(apply_changes=False))
            self._btn_apply.clicked.connect(lambda: self._execute(apply_changes=True))

        # -------------------------------------------------------------------
        # Public API
        # -------------------------------------------------------------------

        def load_topic(
            self,
            topic_name: str,
            graph_index: dict,
            scan_roots: list[str] | None = None,
        ) -> None:
            """Populate the panel with *topic_name*'s data from *graph_index*."""
            self._current_topic = topic_name
            self._graph_index = graph_index
            if scan_roots:
                self._scan_roots = list(scan_roots)

            self._current_label.setText(topic_name)

            # Namespace combo
            namespaces = _extract_namespaces(graph_index)
            self._ns_combo.blockSignals(True)
            self._ns_combo.clear()
            for ns in namespaces:
                self._ns_combo.addItem(ns)
            parts = topic_name.split(".")
            if len(parts) >= 2:
                current_ns = ".".join(parts[:-1])
                idx = self._ns_combo.findText(current_ns)
                if idx >= 0:
                    self._ns_combo.setCurrentIndex(idx)
                else:
                    self._ns_combo.setCurrentText(current_ns)
                self._name_edit.setText(parts[-1])
            else:
                self._name_edit.setText(topic_name)
            self._ns_combo.blockSignals(False)

            # Completer for constant names
            all_topics = sorted((graph_index.get("topics") or {}).keys())
            constant_names = sorted({t.split(".")[-1] for t in all_topics})
            completer = qt.QCompleter(constant_names)
            completer.setCaseSensitivity(qt.Qt.CaseSensitivity.CaseInsensitive)
            self._name_edit.setCompleter(completer)

            # Publishers / Subscribers
            topic_entry = (graph_index.get("topics") or {}).get(topic_name) or {}
            publishers = list(topic_entry.get("publishers") or [])
            subscribers = list(topic_entry.get("subscribers") or [])
            self._pub_list.clear()
            for pub in publishers:
                self._pub_list.addItem(pub)
            self._sub_list.clear()
            for sub in subscribers:
                self._sub_list.addItem(sub)

            self._update_preview()
            self._status_label.setText("")
            self.show()

        def clear(self) -> None:
            """Reset all fields."""
            self._current_topic = None
            self._current_label.setText("")
            self._ns_combo.blockSignals(True)
            self._ns_combo.clear()
            self._ns_combo.blockSignals(False)
            self._name_edit.setText("")
            self._pub_list.clear()
            self._sub_list.clear()
            self._preview_label.setText("")
            self._status_label.setText("")

        def _on_sub_context_menu(self, pos) -> None:
            """Context menu for the Subscribers list: copy name or open module file."""
            item = self._sub_list.itemAt(pos)
            if not item:
                return
            module_key = item.text()
            menu = qt.QMenu(self)
            copy_action = menu.addAction("이름 복사")
            open_action = menu.addAction("파일 열기")
            snippet_action = menu.addAction("구독 코드 스니펫 복사")
            action = menu.exec(qt.QCursor.pos())
            if action == copy_action:
                qt.copy_text_to_clipboard(module_key)
            elif action == open_action:
                module_entry = (self._graph_index.get("modules") or {}).get(module_key) or {}
                rel_path = module_entry.get("path")
                if rel_path:
                    from urllib.parse import quote as _url_quote
                    abs_path = (repo_root / rel_path).resolve()
                    editor_url = f"vscode://file/{_url_quote(abs_path.as_posix(), safe='/:')}"
                    if not qt.QDesktopServices.openUrl(qt.QUrl(editor_url)):
                        qt.QDesktopServices.openUrl(qt.QUrl.fromLocalFile(str(abs_path)))
            elif action == snippet_action:
                topic = self._current_topic or ""
                snippet = f"self._event_bus.subscribe({topic}, self._on_event)"
                qt.copy_text_to_clipboard(snippet)

        def load_topic_directly(self, topic_name: str, graph_index: dict) -> None:
            """Load *topic_name* into the embedded rename panel.

            Visibility is handled by ``load_topic()`` (calls ``show()`` internally).
            """
            self.load_topic(topic_name, graph_index)

        # -------------------------------------------------------------------
        # Internal helpers
        # -------------------------------------------------------------------

        def _update_preview(self) -> None:
            ns = self._ns_combo.currentText().strip()
            name = self._name_edit.text().strip()
            if ns and name:
                self._preview_label.setText(f"→ {ns}.{name}")
            elif name:
                self._preview_label.setText(f"→ Topics.{name}")
            else:
                self._preview_label.setText("")

        def _get_new_topic(self) -> str:
            ns = self._ns_combo.currentText().strip()
            name = self._name_edit.text().strip()
            if not name:
                return ""
            full = f"{ns}.{name}" if ns else f"Topics.{name}"
            full = re.sub(r"\.+", ".", full).strip(".")
            if not full.startswith("Topics."):
                full = f"Topics.{full}"
            return full

        def _execute(self, *, apply_changes: bool) -> None:
            if not self._current_topic:
                self._status_label.setText("⚠ 선택된 TOPIC이 없습니다.")
                return

            old_topic = self._current_topic
            new_topic = self._get_new_topic()

            if not new_topic:
                self._status_label.setText("⚠ 새 TOPIC 이름을 입력하세요.")
                return

            if old_topic == new_topic:
                self._status_label.setText("⚠ 변경 전/후 TOPIC이 동일합니다.")
                return

            known_topics: set[str] = set((self._graph_index.get("topics") or {}).keys())
            known_namespaces: set[str] = {
                t.rsplit(".", 1)[0] for t in known_topics if "." in t
            }
            ns = self._ns_combo.currentText().strip()

            # Unknown namespace → confirm creation
            if ns and ns not in known_namespaces:
                reply = qt.QMessageBox.question(
                    self,
                    "Unknown Namespace",
                    f"'{ns}' 은(는) 등록되지 않은 네임스페이스입니다.\n\n"
                    f"새 TOPIC '{new_topic}' 을(를) 생성하시겠습니까?",
                    qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.No,
                    qt.QMessageBox.StandardButton.No,
                )
                if reply != qt.QMessageBox.StandardButton.Yes:
                    return

            # Duplicate topic → confirm merge
            if new_topic in known_topics and new_topic != old_topic:
                reply = qt.QMessageBox.question(
                    self,
                    "TOPIC 중복",
                    f"'{new_topic}' 은(는) 이미 존재하는 TOPIC 입니다.\n\n"
                    f"'{old_topic}' 의 모든 Publishers/Subscribers 를\n"
                    f"'{new_topic}' 으로 통합하시겠습니까?",
                    qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.No,
                    qt.QMessageBox.StandardButton.No,
                )
                if reply != qt.QMessageBox.StandardButton.Yes:
                    return

            mode_label = "apply" if apply_changes else "preview"
            self._status_label.setText(f"Running {mode_label}…")
            self._btn_preview.setEnabled(False)
            self._btn_apply.setEnabled(False)

            try:
                report = execute_topic_rename_direct(
                    repo_root=repo_root,
                    rules=[{"old": old_topic, "new": new_topic}],
                    target_roots=self._scan_roots,
                    apply_changes=apply_changes,
                )
            except Exception as exc:
                self._status_label.setText(f"⚠ 오류: {exc}")
                return
            finally:
                self._btn_preview.setEnabled(True)
                self._btn_apply.setEnabled(True)

            changed = int(report.get("changed_file_count") or 0)
            total = int(report.get("total_replacements") or 0)
            if apply_changes:
                self._status_label.setText(
                    f"✔ 적용 완료: {changed}개 파일, {total}개 교체"
                )
                self.renameApplied.emit(report)
            else:
                self._status_label.setText(
                    f"Preview: {changed}개 파일 변경 예정, {total}개 교체"
                )

    return TopicRenamePanel


__all__ = ["create_inline_rename_panel"]
