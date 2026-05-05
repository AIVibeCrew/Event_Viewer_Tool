"""ui_modules_widget.py – Modules pane for the Event Workflow Viewer.

ModulesPane is a QWidget that provides the complete Modules workflow:
  – Navigation list of module display-units (multi-select with Ctrl/Shift).
  – View-mode combo: Sequence / Hierarchy / Impact  (independent from Topics pane).
    • Sequence   – sequenceDiagram for selected display units (existing behaviour).
    • Hierarchy  – NEW: flowchart TB of module-to-module event relations.
    • Impact     – impact-analysis flowchart focused on the first selected module.
  – Interactive Mermaid diagram rendered in a QWebEngineView.
  – Detail panel (QTextBrowser).

This class is intentionally decoupled from TopicsPane; they share no
``_mode_combo`` or rendering logic.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote
from pathlib import Path
from ..html_renderers import HtmlAdapter, ModuleHtmlRenderer, TopicHtmlRenderer
from .graph_builder import VIEW_MODULE_HIERARCHY, VIEW_MODULE_IMPACT, VIEW_MODULE_SEQUENCE
from .mermaid_modules import (
    ModuleDiagramBuilder,
    render_display_unit_detail,
    render_display_unit_detail_split,
    render_empty_module_sequence_details,
    render_module_detail,
    render_module_detail_split,
    render_module_sequence_details,
)
from ..topic_refactor.ui_inline_rename_panel import create_inline_rename_panel

if TYPE_CHECKING:
    from types import SimpleNamespace

def _temporary_module_seed(
    graph_index: dict[str, Any],
    entity_key: str | None,
) -> set[str]:
    """Return a validated module seed set for a web-view temporary graph."""
    if not entity_key:
        return set()
    module_map = graph_index.get("modules") or {}
    return {entity_key} if entity_key in module_map else set()


def create_modules_pane(qt: "SimpleNamespace", repo_root: Path):
    """Factory: creates and returns the ModulesPane QWidget class."""
    if __package__ in {None, ""}:
        from Event_Workflow.topics_graph.mermaid_topics import metadata_from_graph_index
        from Event_Workflow.module_graph.graph_builder import ModuleGraphBuilder
        from Event_Workflow.module_graph.module_grouper import build_display_units, DisplayUnit
    else:
        from ..topics_graph.mermaid_topics import metadata_from_graph_index
        from .graph_builder import ModuleGraphBuilder
        from .module_grouper import build_display_units, DisplayUnit

    _html = HtmlAdapter(diagram_family="module_graph")
    _module_html = ModuleHtmlRenderer(_html)
    _topic_html  = TopicHtmlRenderer(_html)
    _builder     = ModuleDiagramBuilder(module_html=_module_html)
    _graph_builder = ModuleGraphBuilder()
    _ew_dir = repo_root / "tools" / "user_interface_tool" / "Event_Workflow"

    TopicRenamePanel = create_inline_rename_panel(qt, repo_root, _ew_dir)

    # Helpers
    def _unit_display_label(unit: "DisplayUnit") -> str:
        return unit.display_label()

    # -----------------------------------------------------------------------

    class ModuleTopicPanel(qt.QWidget):
        """Side panel that shows topics used in the selected module.

        Layout (vertical):
          • Title label
          • Topic list (QListWidget) – 📤 publish / 📥 subscribe entries
          • Inline TopicRenamePanel (shown when a topic is selected)
        """

        _ROLE_TOPIC = qt.Qt.ItemDataRole.UserRole
        _ROLE_KIND  = qt.Qt.ItemDataRole.UserRole + 1

        renameApplied = qt.pyqtSignal(dict)

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._graph_index: dict = {}
            self._module_key: str | None = None
            self._build_ui()

        def _build_ui(self) -> None:
            lyt = qt.QVBoxLayout(self)
            lyt.setContentsMargins(6, 4, 6, 4)
            lyt.setSpacing(4)
            self.setStyleSheet("background-color:#1a1a1a;color:#d4d4d4;")

            self._title = qt.QLabel("📦 Module Topics")
            self._title.setStyleSheet(
                "font-weight:bold;font-size:12px;color:#9cdcfe;padding-bottom:2px;"
            )
            lyt.addWidget(self._title)

            self._topic_list = qt.QListWidget()
            self._topic_list.setStyleSheet(
                "background:#252526;color:#cccccc;border:none;font-size:11px;"
                "font-family:'Malgun Gothic',Consolas,monospace;"
            )
            self._topic_list.setMaximumHeight(160)
            self._topic_list.setEditTriggers(
                qt.QAbstractItemView.EditTrigger.NoEditTriggers
            )
            lyt.addWidget(self._topic_list)

            # Embedded rename panel
            self._rename_panel = TopicRenamePanel(parent=self)
            self._rename_panel.renameApplied.connect(self.renameApplied.emit)
            lyt.addWidget(self._rename_panel)
            self._rename_panel.hide()

            self._topic_list.itemSelectionChanged.connect(self._on_topic_selected)

        def load_module(self, module_key: str, graph_index: dict) -> None:
            """Populate the panel with topics from *module_key*."""
            self._module_key = module_key
            self._graph_index = graph_index

            module_entry = (graph_index.get("modules") or {}).get(module_key) or {}
            publishes  = list(module_entry.get("publishes")  or [])
            subscribes = list(module_entry.get("subscribes") or [])

            short_name = module_key.split("/")[-1]
            self._title.setText(f"📦 Topics: {short_name}")

            self._topic_list.blockSignals(True)
            self._topic_list.clear()
            if not publishes and not subscribes:
                empty = qt.QListWidgetItem("(no topics)")
                empty.setData(self._ROLE_TOPIC, None)
                empty.setData(self._ROLE_KIND, "empty")
                self._topic_list.addItem(empty)
            else:
                for t in publishes:
                    item = qt.QListWidgetItem(f"📤 {t}")
                    item.setData(self._ROLE_TOPIC, t)
                    item.setData(self._ROLE_KIND, "publish")
                    item.setForeground(qt.QBrush(qt.QColor("#4ec9b0")))
                    self._topic_list.addItem(item)
                for t in subscribes:
                    item = qt.QListWidgetItem(f"📥 {t}")
                    item.setData(self._ROLE_TOPIC, t)
                    item.setData(self._ROLE_KIND, "subscribe")
                    item.setForeground(qt.QBrush(qt.QColor("#dcdcaa")))
                    self._topic_list.addItem(item)
            self._topic_list.blockSignals(False)

            self._rename_panel.clear()
            self._rename_panel.hide()
            self.show()

        def load_topic_directly(self, topic_name: str, graph_index: dict) -> None:
            """Show inline rename panel for *topic_name* without selecting a module first."""
            self._graph_index = graph_index
            self._rename_panel.load_topic(topic_name, graph_index)
            self.show()

        def clear(self) -> None:
            self._module_key = None
            self._topic_list.clear()
            self._rename_panel.clear()
            self._rename_panel.hide()

        def _on_topic_selected(self) -> None:
            selected = self._topic_list.selectedItems()
            if not selected:
                self._rename_panel.clear()
                self._rename_panel.hide()
                return
            topic_key = selected[0].data(self._ROLE_TOPIC)
            if not topic_key:
                self._rename_panel.clear()
                self._rename_panel.hide()
                return
            self._rename_panel.load_topic(topic_key, self._graph_index)

    # -----------------------------------------------------------------------

    class ModulesPane(qt.QWidget):
        """Full-featured Modules navigation pane."""

        _ROLE_KEY  = qt.Qt.ItemDataRole.UserRole
        _ROLE_KIND = qt.Qt.ItemDataRole.UserRole + 1

        renameApplied = qt.pyqtSignal(dict)

        def __init__(self, bridge, parent: Any = None) -> None:
            super().__init__(parent)
            self._bridge = bridge
            self.graph_index: dict[str, Any] = {}
            self.metadata_map: dict[str, Any] = {}
            self.expanded_modules: set[str] = set()
            self._view_mode: str = VIEW_MODULE_SEQUENCE
            self._selected_module_keys: set[str] = set()
            # Cached build_display_units result — recomputed only when graph_index changes.
            self._display_units: list = []
            self._build_ui()

        # -------------------------------------------------------------------
        # UI construction
        # -------------------------------------------------------------------

        def _build_ui(self) -> None:
            main_splitter = qt.QSplitter(qt.Qt.Orientation.Horizontal)

            # ---- Left panel (navigation) ----
            left = qt.QWidget()
            left.setMinimumWidth(220)
            left_lyt = qt.QVBoxLayout(left)
            left_lyt.setContentsMargins(6, 6, 4, 6)
            left_lyt.setSpacing(4)

            left_lyt.addWidget(qt.QLabel("<b>📦 Modules Navigator</b>"))

            mode_row = qt.QHBoxLayout()
            mode_row.addWidget(qt.QLabel("View:"))
            self._mode_combo = qt.QComboBox()
            self._mode_combo.addItem("Sequence",  VIEW_MODULE_SEQUENCE)
            self._mode_combo.addItem("Hierarchy", VIEW_MODULE_HIERARCHY)
            self._mode_combo.addItem("Impact",    VIEW_MODULE_IMPACT)
            mode_row.addWidget(self._mode_combo)
            left_lyt.addLayout(mode_row)

            self._filter_edit = qt.QLineEdit()
            self._filter_edit.setPlaceholderText("Filter modules…")
            left_lyt.addWidget(self._filter_edit)

            hint = qt.QLabel("Module: Ctrl/Shift multi-select · 그래프 노드 우클릭 → 표시 확장 / 영향도")
            hint.setWordWrap(True)
            hint.setStyleSheet("color:#9a9a9a;font-size:11px;")
            left_lyt.addWidget(hint)

            self.nav_list = qt.QListWidget()
            self.nav_list.setStyleSheet(
                "background-color:#252526;color:#cccccc;border:none;"
                "font-family:'Malgun Gothic',Consolas,monospace;font-size:12px;"
            )
            self.nav_list.setSpacing(1)
            self.nav_list.setSelectionMode(
                qt.QAbstractItemView.SelectionMode.ExtendedSelection
            )
            left_lyt.addWidget(self.nav_list)

            btn_row = qt.QHBoxLayout()
            self._clear_btn = qt.QPushButton("Clear")
            self._auto_cb   = qt.QCheckBox("Auto")
            self._auto_cb.setChecked(True)
            btn_row.addWidget(self._clear_btn)
            btn_row.addWidget(self._auto_cb)
            left_lyt.addLayout(btn_row)

            # ---- Right panel (diagram + detail + module topic panel) ----
            right_splitter = qt.QSplitter(qt.Qt.Orientation.Vertical)
            self.web_view = qt.QWebEngineView()
            self.web_view.setStyleSheet("background-color:#1e1e1e;")
            self.web_view.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.NoContextMenu)

            # Bottom: detail panel (left 1/2) + module topic panel (right 1/2)
            bottom_splitter = qt.QSplitter(qt.Qt.Orientation.Horizontal)

            self.detail_panel = qt.QTextBrowser()
            self.detail_panel.setStyleSheet(
                "background-color:#1e1e1e;color:#d4d4d4;"
                "font-family:'Malgun Gothic',Consolas,monospace;border-top:1px solid #333;"
            )
            self.detail_panel.setOpenExternalLinks(False)

            self._module_topic_panel = ModuleTopicPanel()
            self._module_topic_panel.hide()
            self._module_topic_panel.renameApplied.connect(self._on_rename_applied)

            bottom_splitter.addWidget(self.detail_panel)
            bottom_splitter.addWidget(self._module_topic_panel)
            bottom_splitter.setSizes([600, 400])

            right_splitter.addWidget(self.web_view)
            right_splitter.addWidget(bottom_splitter)
            right_splitter.setSizes([700, 300])

            main_splitter.addWidget(left)
            main_splitter.addWidget(right_splitter)
            main_splitter.setSizes([220, 1280])

            outer = qt.QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(main_splitter)

            # Connections
            self.detail_panel.anchorClicked.connect(self._open_editor_link)
            self.nav_list.itemSelectionChanged.connect(self._on_selection_changed)
            self.nav_list.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
            self.nav_list.customContextMenuRequested.connect(self._on_list_context_menu)
            self._mode_combo.currentIndexChanged.connect(self._on_view_mode_changed)
            # Debounce filter input: only rebuild list 200 ms after the last keystroke.
            self._filter_timer = qt.QTimer(self)
            self._filter_timer.setSingleShot(True)
            self._filter_timer.setInterval(200)
            self._filter_timer.timeout.connect(self._populate_list)
            self._filter_edit.textChanged.connect(self._filter_timer.start)
            self._clear_btn.clicked.connect(self._clear_expansion)

        # -------------------------------------------------------------------
        # Public API called by MainWindow
        # -------------------------------------------------------------------

        def set_scan_data(self, scan_data: dict[str, Any]) -> None:
            """Build graph_index from raw scan data using ModuleGraphBuilder."""
            graph_index = _graph_builder.build(
                module_mapping=scan_data.get("module_mapping") or {},
                module_graph=scan_data.get("module_graph"),
                runtime_report=scan_data.get("runtime_report"),
            )
            metadata_map = metadata_from_graph_index(graph_index)
            self.set_graph_index(graph_index, metadata_map)

        def apply_delta(self, delta: dict[str, Any], scan_data: dict[str, Any]) -> bool:
            if not isinstance(delta, dict) or not isinstance(scan_data, dict):
                return False
            mode = str(delta.get("mode") or "").strip().lower()
            if mode in {"full", "full-fallback"}:
                return False

            affected_modules = set(str(m) for m in (delta.get("affected_modules") or []) if str(m))
            should_render = bool(
                self._selected_module_keys.intersection(affected_modules)
                or self.expanded_modules.intersection(affected_modules)
            )

            previous_selected = set(self._selected_module_keys)
            self.set_scan_data(scan_data)
            self._selected_module_keys = {
                key for key in previous_selected if key in (self.graph_index.get("modules") or {})
            }

            if should_render:
                self.render_current()
            return True

        def set_graph_index(self, graph_index: dict[str, Any], metadata_map: dict[str, Any]) -> None:
            self.graph_index  = graph_index
            self.metadata_map = metadata_map
            module_map = graph_index.get("modules") or {}
            # Rebuild display units once when graph_index changes.
            self._display_units = build_display_units(module_map)
            self.expanded_modules     = {m for m in self.expanded_modules     if m in module_map}
            self._selected_module_keys = {m for m in self._selected_module_keys if m in module_map}
            self._populate_list()

        def render_initial(self) -> None:
            """Render the default view on first load."""
            self.render_current()

        def render_current(self) -> None:
            """Re-render whatever is currently selected."""
            if self.expanded_modules:
                self._render_temporary_graph()
            else:
                self._render_selected_units(self._selected_list_keys("module"))

        # -------------------------------------------------------------------
        # List population
        # -------------------------------------------------------------------

        def _populate_list(self) -> None:
            flt = self._filter_edit.text().strip().lower()
            self.nav_list.blockSignals(True)
            self.nav_list.clear()

            module_map = self.graph_index.get("modules") or {}
            display_units = self._display_units
            first_item = None
            for unit in display_units:
                pub, sub = unit.pub_sub_counts(module_map)
                total_affected = 0
                total_consumes = 0
                total_upstream = 0
                for m in unit.members:
                    entry = module_map.get(m) or {}
                    total_affected += len(entry.get("affected") or entry.get("downstream_modules") or [])
                    total_consumes += len(entry.get("consumes") or entry.get("subscribes") or [])
                    total_upstream += len(entry.get("upstream_modules") or [])
                issues: list[str] = []
                for m in unit.members:
                    issues.extend((module_map.get(m) or {}).get("runtime_issue_codes") or [])
                has_issues = bool(issues)
                label = (
                    f"{'⚠ ' if has_issues else ''}"
                    f"{_unit_display_label(unit)}"
                    f"  (P{pub}/S{sub}/A{total_affected}/C{total_consumes}/U{total_upstream})"
                )
                if flt and flt not in label.lower() and flt not in unit.anchor_module.lower():
                    continue
                item = qt.QListWidgetItem(label)
                item.setData(self._ROLE_KEY,  unit.anchor_module)
                item.setData(self._ROLE_KIND, "module")
                if has_issues:
                    item.setForeground(qt.QBrush(qt.QColor("#ff8080")))
                if unit.anchor_module in self.expanded_modules:
                    item.setBackground(qt.QBrush(qt.QColor("#6b5200")))
                self.nav_list.addItem(item)
                if first_item is None:
                    first_item = item

            if self._selected_module_keys:
                for i in range(self.nav_list.count()):
                    it = self.nav_list.item(i)
                    if it.data(self._ROLE_KEY) in self._selected_module_keys:
                        it.setSelected(True)
                        self.nav_list.setCurrentItem(it)
                        break
            elif first_item is not None:
                first_item.setSelected(True)
                self.nav_list.setCurrentItem(first_item)
            else:
                current = self.nav_list.currentItem()
                if current is not None:
                    current.setSelected(True)

            self.nav_list.blockSignals(False)

        def _selected_list_keys(self, kind: str) -> list[str]:
            return [
                str(it.data(self._ROLE_KEY))
                for it in self.nav_list.selectedItems()
                if it.data(self._ROLE_KIND) == kind and it.data(self._ROLE_KEY)
            ]

        # -------------------------------------------------------------------
        # Rendering  – each view mode uses the Modules builder
        # -------------------------------------------------------------------

        def _render_selected_units(self, anchor_keys: list[str]) -> None:
            """Render the active view mode for the selected DisplayUnits."""
            module_map = self.graph_index.get("modules") or {}
            all_units  = self._display_units
            unit_by_key = {u.anchor_module: u for u in all_units}
            selected_units: list[DisplayUnit] = []
            for k in anchor_keys:
                if k in unit_by_key:
                    selected_units.append(unit_by_key[k])
                else:
                    # Fallback: find any unit that contains this key as a member.
                    for u in all_units:
                        if k in u.members:
                            selected_units.append(u)
                            break

            view_mode = self._view_mode

            if view_mode == VIEW_MODULE_HIERARCHY:
                # Expand anchor_keys to all member modules in selected units.
                all_members: set[str] = set()
                for u in selected_units:
                    all_members.update(u.members)
                payload = _builder.build_hierarchical(self.graph_index, selected_modules=all_members)
                self._set_graph(
                    payload["code"],
                    payload["node_index"],
                    payload.get("edge_index", {}),
                    payload["details_html"],
                )
                return

            if view_mode == VIEW_MODULE_IMPACT:
                focus = anchor_keys[0] if anchor_keys else None
                payload = _builder.build_impact(self.graph_index, selected_modules=[focus] if focus else None)
                if focus and len(selected_units) == 1:
                    main_html = render_display_unit_detail(selected_units[0], module_map)
                else:
                    main_html = payload["details_html"]
                self._set_graph(
                    payload["code"],
                    payload["node_index"],
                    payload.get("edge_index", {}),
                    main_html,
                )
                return

            # Default: Sequence
            payload = _builder.build_sequence(self.graph_index, selected_units)
            if len(selected_units) == 1:
                main_html = render_display_unit_detail(selected_units[0], module_map)
            else:
                main_html = payload["details_html"]
            self._set_graph(
                payload["code"],
                payload["node_index"],
                payload.get("edge_index", {}),
                main_html,
            )

        def _set_graph(self, code: str, node_index: dict, edge_index: dict | None, detail_html: str) -> None:
            self._active_node_index = node_index or {}
            html = _html.render_interactive_mermaid_html(
                code,
                node_index=self._active_node_index,
                edge_index=edge_index or {},
            )
            self.web_view.setHtml(html)
            self.detail_panel.setHtml(detail_html)

        def _render_temporary_graph(self) -> None:
            payload = _builder.build_hierarchical(
                self.graph_index,
                selected_modules=set(self.expanded_modules),
            )
            detail_html = _topic_html.render_view_details(
                "Temporary Graph",
                [
                    f"Temporary module seeds: {len(self.expanded_modules)}",
                    "그래프 노드 우클릭 [표시 확장]은 현재 임시 그래프에 연결 노드와 엣지를 계속 추가합니다.",
                ],
            )
            self._set_graph(
                payload["code"],
                payload["node_index"],
                payload.get("edge_index", {}),
                detail_html,
            )

        # -------------------------------------------------------------------
        # Event handlers
        # -------------------------------------------------------------------

        def _on_selection_changed(self) -> None:
            keys = self._selected_list_keys("module")
            self._selected_module_keys = set(keys)
            if keys:
                self._render_selected_units(keys)
                # Populate module topic panel for primary selected module
                primary = keys[0]
                self._module_topic_panel.load_module(primary, self.graph_index)
                return
            self._module_topic_panel.clear()
            self._module_topic_panel.hide()
            self._render_selected_units([])

        def _on_view_mode_changed(self) -> None:
            self._view_mode = str(self._mode_combo.currentData())
            self.render_current()

        def _on_list_context_menu(self, pos) -> None:
            if not self.expanded_modules:
                return
            menu = qt.QMenu(self)
            clear_action = menu.addAction("임시 그래프 해제")
            action = menu.exec(qt.QCursor.pos())
            if action == clear_action:
                self._clear_expansion()

        def _clear_expansion(self) -> None:
            self.expanded_modules.clear()
            self._populate_list()
            self.render_current()

        # -------------------------------------------------------------------
        # Bridge callbacks (called by MainWindow)
        # -------------------------------------------------------------------

        def show_metadata(self, data: dict) -> None:
            name = _html.extract_entity_name(data)
            meta = None
            if isinstance(name, str):
                meta = self.metadata_map.get(name)
            self.detail_panel.setHtml(
                _html.render_metadata_html(
                    data if isinstance(data, dict) else {"payload": str(data)},
                    meta,
                )
            )

        def request_node_menu(self, data: dict) -> None:
            entity_type = data.get("entity_type")
            entity_key  = data.get("entity_key")
            copy_text   = _html.extract_entity_name(data)
            if not copy_text:
                return
            menu = qt.QMenu(self)
            copy_action   = menu.addAction("이름 복사")
            expand_action = menu.addAction("표시 확장") if entity_type == "module" else None
            impact_action = menu.addAction("영향도 분석") if entity_type == "module" else None
            rename_action = menu.addAction("토픽 이름 변경") if entity_type == "topic" else None
            action = menu.exec(qt.QCursor.pos())
            if action == copy_action:
                qt.copy_text_to_clipboard(copy_text)
            elif expand_action and action == expand_action and entity_key:
                self.expanded_modules.update(
                    _temporary_module_seed(self.graph_index, str(entity_key))
                )
                self._populate_list()
                self._render_temporary_graph()
            elif impact_action and action == impact_action and entity_key:
                self._mode_combo.setCurrentIndex(
                    self._mode_combo.findData(VIEW_MODULE_IMPACT)
                )
                self._selected_module_keys = {entity_key}
                self._render_selected_units([entity_key])
            elif rename_action and action == rename_action and entity_key:
                self._open_rename_dialog(str(entity_key))

        def _show_topic_rename_panel(self, topic_expr: str) -> None:
            """Show the module topic panel with inline rename loaded for *topic_expr*."""
            self._module_topic_panel.load_topic_directly(topic_expr, self.graph_index)

        def _open_rename_dialog(self, topic_expr: str | None = None) -> None:
            """Show inline rename panel (called from node context menu with a topic key)."""
            if topic_expr:
                self._show_topic_rename_panel(topic_expr)

        def show_rename_for_topic(self, topic_expr: str | None = None) -> None:
            """Called by bridge/main window to show inline rename for a topic."""
            if topic_expr:
                self._show_topic_rename_panel(topic_expr)

        def _on_rename_applied(self, report: dict) -> None:
            """Bubble rename completion signal to the main window."""
            self.renameApplied.emit(report)

        def handle_topic_rename_request(self, data: dict) -> dict[str, Any] | None:
            topic_key = str((data or {}).get("topic_key") or "").strip()
            self._open_rename_dialog(topic_key or None)
            return None

        def _open_editor_link(self, url) -> None:
            if url.scheme() != "editorlink":
                qt.QDesktopServices.openUrl(url)
                return
            query: dict[str, str] = {}
            for part in url.query().split("&"):
                if not part or "=" not in part:
                    continue
                k, v = part.split("=", 1)
                query[k] = v
            path_value = query.get("path")
            line_value = query.get("line")
            if not path_value:
                return
            abs_path = Path(unquote(path_value))
            if not abs_path.is_absolute():
                abs_path = (repo_root / abs_path).resolve()
            line = int(line_value) if line_value and line_value.isdigit() else None
            editor_url = (
                f"vscode://file/{quote(abs_path.as_posix(), safe='/:')}:{line}"
                if line else
                f"vscode://file/{quote(abs_path.as_posix(), safe='/:')}"
            )
            if qt.QDesktopServices.openUrl(qt.QUrl(editor_url)):
                return
            qt.QDesktopServices.openUrl(qt.QUrl.fromLocalFile(str(abs_path)))

    return ModulesPane


__all__ = [
    "VIEW_MODULE_SEQUENCE",
    "VIEW_MODULE_HIERARCHY",
    "VIEW_MODULE_IMPACT",
    "_temporary_module_seed",
    "create_modules_pane",
]
