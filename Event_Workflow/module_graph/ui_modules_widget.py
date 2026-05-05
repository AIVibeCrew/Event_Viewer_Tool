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

    # Helpers
    def _unit_display_label(unit: "DisplayUnit") -> str:
        return unit.display_label()

    # -----------------------------------------------------------------------

    class ModulesPane(qt.QWidget):
        """Full-featured Modules navigation pane."""

        _ROLE_KEY  = qt.Qt.ItemDataRole.UserRole
        _ROLE_KIND = qt.Qt.ItemDataRole.UserRole + 1

        def __init__(self, bridge, parent: Any = None) -> None:
            super().__init__(parent)
            self._bridge = bridge
            self.graph_index: dict[str, Any] = {}
            self.metadata_map: dict[str, Any] = {}
            self.expanded_modules: set[str] = set()
            self._view_mode: str = VIEW_MODULE_SEQUENCE
            self._selected_module_keys: set[str] = set()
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

            # ---- Right panel (diagram + detail) ----
            right_splitter = qt.QSplitter(qt.Qt.Orientation.Vertical)
            self.web_view = qt.QWebEngineView()
            self.web_view.setStyleSheet("background-color:#1e1e1e;")
            self.web_view.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.NoContextMenu)

            # Bottom row: detail_panel (3/4) + anchor_impact_panel (1/4)
            bottom_widget = qt.QWidget()
            bottom_layout = qt.QHBoxLayout(bottom_widget)
            bottom_layout.setContentsMargins(0, 0, 0, 0)
            bottom_layout.setSpacing(0)

            self.detail_panel = qt.QTextBrowser()
            self.detail_panel.setStyleSheet(
                "background-color:#1e1e1e;color:#d4d4d4;"
                "font-family:'Malgun Gothic',Consolas,monospace;border-top:1px solid #333;"
            )
            self.detail_panel.setOpenExternalLinks(False)

            self.anchor_impact_panel = qt.QTextBrowser()
            self.anchor_impact_panel.setStyleSheet(
                "background-color:#1a1a1a;color:#d4d4d4;"
                "font-family:'Malgun Gothic',Consolas,monospace;"
                "border-top:1px solid #333;border-left:1px solid #444;"
            )
            self.anchor_impact_panel.setOpenExternalLinks(False)

            # 3:1 width ratio via stretch
            bottom_layout.addWidget(self.detail_panel, 3)
            bottom_layout.addWidget(self.anchor_impact_panel, 1)

            right_splitter.addWidget(self.web_view)
            right_splitter.addWidget(bottom_widget)
            right_splitter.setSizes([700, 300])

            main_splitter.addWidget(left)
            main_splitter.addWidget(right_splitter)
            main_splitter.setSizes([220, 1280])

            outer = qt.QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(main_splitter)

            # Connections
            self.detail_panel.anchorClicked.connect(self._open_editor_link)
            self.anchor_impact_panel.anchorClicked.connect(self._open_editor_link)
            self.nav_list.itemSelectionChanged.connect(self._on_selection_changed)
            self.nav_list.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
            self.nav_list.customContextMenuRequested.connect(self._on_list_context_menu)
            self._mode_combo.currentIndexChanged.connect(self._on_view_mode_changed)
            self._filter_edit.textChanged.connect(self._populate_list)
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

        def set_graph_index(self, graph_index: dict[str, Any], metadata_map: dict[str, Any]) -> None:
            self.graph_index  = graph_index
            self.metadata_map = metadata_map
            module_map = graph_index.get("modules") or {}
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
            display_units = build_display_units(module_map)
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
            all_units  = build_display_units(module_map)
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
                    "",
                )
                return

            if view_mode == VIEW_MODULE_IMPACT:
                focus = anchor_keys[0] if anchor_keys else None
                payload = _builder.build_impact(self.graph_index, selected_modules=[focus] if focus else None)
                if focus and len(selected_units) == 1:
                    main_html, impact_html = render_display_unit_detail_split(selected_units[0], module_map)
                else:
                    main_html  = payload["details_html"]
                    impact_html = ""
                self._set_graph(
                    payload["code"],
                    payload["node_index"],
                    payload.get("edge_index", {}),
                    main_html,
                    impact_html,
                )
                return

            # Default: Sequence
            payload = _builder.build_sequence(self.graph_index, selected_units)
            if len(selected_units) == 1:
                main_html, impact_html = render_display_unit_detail_split(selected_units[0], module_map)
            else:
                main_html  = payload["details_html"]
                impact_html = ""
            self._set_graph(
                payload["code"],
                payload["node_index"],
                payload.get("edge_index", {}),
                main_html,
                impact_html,
            )

        def _set_graph(self, code: str, node_index: dict, edge_index: dict | None, detail_html: str, impact_html: str = "") -> None:
            self._active_node_index = node_index or {}
            html = _html.render_interactive_mermaid_html(
                code,
                node_index=self._active_node_index,
                edge_index=edge_index or {},
            )
            self.web_view.setHtml(html)
            self.detail_panel.setHtml(detail_html)
            self.anchor_impact_panel.setHtml(impact_html if impact_html else "")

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
                "",
            )

        # -------------------------------------------------------------------
        # Event handlers
        # -------------------------------------------------------------------

        def _on_selection_changed(self) -> None:
            keys = self._selected_list_keys("module")
            self._selected_module_keys = set(keys)
            if keys:
                self._render_selected_units(keys)
                return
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
            self.anchor_impact_panel.setHtml("")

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
