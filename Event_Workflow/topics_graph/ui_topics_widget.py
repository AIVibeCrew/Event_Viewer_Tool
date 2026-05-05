"""ui_topics_widget.py – Topics pane for the Event Workflow Viewer.

TopicsPane is a QWidget that provides the complete Topics workflow:
  – Navigation list of topics (ExtendedSelection: Shift/Ctrl multi-select).
  – View-mode combo: Hierarchical / Semantic / Impact  (independent from Modules pane).
  – Topic prefix-grouping: topics sharing a common prefix are shown as a single
    wildcard entry (e.g. "file.cache.preview.*") and expand as a group.
  – Interactive Mermaid diagram rendered in a QWebEngineView.
  – Detail panel (QTextBrowser).

This class is intentionally decoupled from ModulesPane; they share no
``_mode_combo`` or rendering logic.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote
from pathlib import Path
from ..html_renderers import HtmlAdapter, TopicHtmlRenderer
if TYPE_CHECKING:
    from types import SimpleNamespace
from .mermaid_topics import TopicDiagramBuilder, metadata_from_graph_index
from .graph_builder import TopicGraphBuilder

# View-mode constants (Topics-specific)
VIEW_FLOWCHART = "flowchart"
VIEW_STATE     = "state"

# List-item roles
SYSTEM_OVERVIEW_ITEM = "🌟 [Topic Flow Overview]"

# Minimum number of topics that must share a prefix before they are grouped, and maximum prefix depth to consider for grouping (to avoid over-nesting).
_GROUP_MIN = 2
_GROUP_MAX_DEPTH = 4


def _temporary_graph_seed(
    graph_index: dict[str, Any],
    *,
    entity_type: str | None,
    entity_key: str | None,
) -> tuple[set[str], set[str]]:
    """Return temporary graph seed sets for a web-view node context action."""
    if not entity_key:
        return set(), set()
    topic_map = graph_index.get("topics") or {}
    module_map = graph_index.get("modules") or {}
    if entity_type == "topic" and entity_key in topic_map:
        return {entity_key}, set()
    if entity_type == "module" and entity_key in module_map:
        return set(), {entity_key}
    return set(), set()


def _topic_prefix_groups(topics: list[str]) -> dict[str, list[str]]:
    """Group topic names by the longest common dot-prefix that covers ≥ _GROUP_MIN topics.

    Returns a dict mapping each representative group key to a list of member
    topic names.  Topics that do not share a prefix with any other remain as
    single-element groups keyed by their own name.

    Examples
    --------
    ["a.b.c.d", "a.b.c.e", "a.b.c.f", "x.y"] →
    {"a.b.c.*": ["a.b.c.d", "a.b.c.e", "a.b.c.f"], "x.y": ["x.y"]}
    """
    # Build a mapping prefix → matching topics for every prefix depth.
    from collections import defaultdict
    prefix_map: dict[str, list[str]] = defaultdict(list)
    for t in topics:
        parts = t.split(".")
        for depth in range(1, min(len(parts), _GROUP_MAX_DEPTH) + 1):
            prefix = ".".join(parts[:depth])
            prefix_map[prefix].append(t)

    # Find the best (longest, largest) prefix groupings greedily.
    assigned: set[str] = set()
    groups: dict[str, list[str]] = {}

    # Sort by depth desc, then by group size desc to prefer long specific prefixes.
    candidates = sorted(
        prefix_map.items(),
        key=lambda kv: (-kv[0].count("."), -len(kv[1])),
    )
    for prefix, members in candidates:
        unassigned = [t for t in members if t not in assigned]
        if len(unassigned) < _GROUP_MIN:
            continue
        key = f"{prefix}.*"
        groups[key] = unassigned
        assigned.update(unassigned)

    # Remaining topics are their own group.
    for t in topics:
        if t not in assigned:
            groups[t] = [t]

    return groups


def create_topics_pane(qt: "SimpleNamespace", repo_root: Path):
    """Factory: creates and returns the TopicsPane QWidget class.

    Parameters
    ----------
    qt:
        Qt-bindings namespace injected by Event_Workflow_Viewer.py.
    repo_root:
        Absolute path to the repository root (for metadata lookups).
    """

    _html = HtmlAdapter(diagram_family="topics_graph")
    _topic_html = TopicHtmlRenderer(_html)
    _builder = TopicDiagramBuilder(_topic_html)
    _graph_builder = TopicGraphBuilder()

    # -----------------------------------------------------------------------

    class TopicsPane(qt.QWidget):
        """Full-featured Topics navigation pane."""

        _ROLE_KEY   = qt.Qt.ItemDataRole.UserRole
        _ROLE_KIND  = qt.Qt.ItemDataRole.UserRole + 1
        _ROLE_GROUP = qt.Qt.ItemDataRole.UserRole + 2   # list of topic names in a group

        def __init__(self, bridge, parent: Any = None) -> None:
            super().__init__(parent)
            self._bridge = bridge
            self.graph_index: dict[str, Any] = {}
            self.metadata_map: dict[str, Any] = {}
            self.topic_health_by_topic: dict[str, list[dict[str, Any]]] = {}
            self.expanded_topics: set[str] = set()
            self.expanded_modules: set[str] = set()
            self._view_mode: str = VIEW_FLOWCHART
            self._selected_topic_key: str | None = None
            # Map of currently rendered group keys → member topics (updated in _populate_list)
            self._group_map: dict[str, list[str]] = {}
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

            left_lyt.addWidget(qt.QLabel("<b>🗞️ Topics Navigator</b>"))

            mode_row = qt.QHBoxLayout()
            mode_row.addWidget(qt.QLabel("View:"))
            self._mode_combo = qt.QComboBox()
            self._mode_combo.addItem("Flowcharts", VIEW_FLOWCHART)
            self._mode_combo.addItem("State diagrams", VIEW_STATE)
            mode_row.addWidget(self._mode_combo)
            left_lyt.addLayout(mode_row)

            self._filter_edit = qt.QLineEdit()
            self._filter_edit.setPlaceholderText("Filter topics…")
            left_lyt.addWidget(self._filter_edit)

            hint = qt.QLabel("Shift/Ctrl 복수선택 · 그래프 노드 우클릭 → 표시 확장 / 영향도")
            hint.setWordWrap(True)
            hint.setStyleSheet("color:#9a9a9a;font-size:11px;")
            left_lyt.addWidget(hint)

            self.nav_list = qt.QListWidget()
            self.nav_list.setStyleSheet(
                "background-color:#252526;color:#cccccc;border:none;"
                "font-family:'Malgun Gothic',Consolas,monospace;font-size:12px;"
            )
            self.nav_list.setSpacing(1)
            # ExtendedSelection enables Shift/Ctrl multi-select.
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

            self.detail_panel = qt.QTextBrowser()
            self.detail_panel.setStyleSheet(
                "background-color:#1e1e1e;color:#d4d4d4;"
                "font-family:'Malgun Gothic',Consolas,monospace;border-top:1px solid #333;"
            )
            self.detail_panel.setOpenExternalLinks(False)

            right_splitter.addWidget(self.web_view)
            right_splitter.addWidget(self.detail_panel)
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
            self._filter_edit.textChanged.connect(self._populate_list)
            self._clear_btn.clicked.connect(self._clear_expansion)

        # -------------------------------------------------------------------
        # Public API called by MainWindow
        # -------------------------------------------------------------------

        def set_scan_data(self, scan_data: dict[str, Any]) -> None:
            """Build graph_index from raw scan data using TopicGraphBuilder."""
            topic_health = scan_data.get("topic_health") or {}
            self.topic_health_by_topic = dict(topic_health.get("issues_by_topic") or {})
            graph_index = _graph_builder.build(
                module_mapping=scan_data.get("module_mapping") or {},
                topic_index=scan_data.get("topic_index") or {},
                resolved_topic_index=scan_data.get("resolved_topic_index") or {},
                runtime_report=scan_data.get("runtime_report"),
            )
            self.set_graph_index(graph_index)

        def set_graph_index(self, graph_index: dict[str, Any]) -> None:
            self.graph_index = graph_index
            self.metadata_map = metadata_from_graph_index(graph_index)
            topic_map = graph_index.get("topics") or {}
            module_map = graph_index.get("modules") or {}
            self.expanded_topics  = {t for t in self.expanded_topics  if t in topic_map}
            self.expanded_modules = {m for m in self.expanded_modules if m in module_map}
            if self._selected_topic_key not in topic_map:
                self._selected_topic_key = None
            self._populate_list()

        def render_initial(self) -> None:
            """Render the default overview on first load."""
            self._render_overview()

        def render_current(self) -> None:
            """Re-render whatever is currently selected."""
            if self.expanded_topics or self.expanded_modules:
                self._render_temporary_graph()
                return
            selected = self._selected_topic_keys()
            if selected:
                self._render_topic_view_multi(selected)
            else:
                self._render_overview()

        # -------------------------------------------------------------------
        # List population
        # -------------------------------------------------------------------

        def _populate_list(self) -> None:
            flt = self._filter_edit.text().strip().lower()
            self.nav_list.blockSignals(True)
            self.nav_list.clear()
            self._group_map = {}

            sys_item = qt.QListWidgetItem(SYSTEM_OVERVIEW_ITEM)
            sys_item.setData(self._ROLE_KEY,   None)
            sys_item.setData(self._ROLE_KIND,  "system")
            sys_item.setData(self._ROLE_GROUP, [])
            self.nav_list.addItem(sys_item)

            topic_map = self.graph_index.get("topics") or {}
            all_topics = sorted(topic_map.keys())

            # Build prefix groups
            groups = _topic_prefix_groups(all_topics)

            # Order: groups alphabetically by their key
            for group_key in sorted(groups.keys()):
                members = groups[group_key]
                is_wildcard = group_key.endswith(".*")

                # Aggregate pub/sub counts and issues across members
                total_pub = 0
                total_sub = 0
                all_issues: list[str] = []
                for t in members:
                    entry = topic_map.get(t, {})
                    total_pub += entry.get("publisher_count", len(entry.get("publishers", [])))
                    total_sub += entry.get("subscriber_count", len(entry.get("subscribers", [])))
                    all_issues.extend(entry.get("runtime_issue_codes") or [])
                    all_issues.extend(
                        issue.get("kind", "")
                        for issue in (self.topic_health_by_topic.get(t) or [])
                        if isinstance(issue, dict)
                    )
                has_issues = bool(all_issues)

                if is_wildcard:
                    display = f"{'⚠ ' if has_issues else ''} 🗞️ {group_key}  ({len(members)})"
                else:
                    entry = topic_map.get(group_key, {})
                    display = (
                        f"{'⚠ ' if has_issues else ''}{group_key}"
                        f"  (P{total_pub}/S{total_sub})"
                    )

                if flt and flt not in display.lower() and not any(flt in t.lower() for t in members):
                    continue

                item = qt.QListWidgetItem(display)
                item.setData(self._ROLE_KEY,   group_key)
                item.setData(self._ROLE_KIND,  "topic-group" if is_wildcard else "topic")
                item.setData(self._ROLE_GROUP, members)
                if has_issues:
                    item.setForeground(qt.QBrush(qt.QColor("#ff8080")))
                # Highlight if any member is expanded
                if any(t in self.expanded_topics for t in members):
                    item.setBackground(qt.QBrush(qt.QColor("#6b5200")))
                if is_wildcard:
                    item.setForeground(qt.QBrush(qt.QColor("#ddb76a")))
                self.nav_list.addItem(item)
                self._group_map[group_key] = members

            # Restore selection
            if self._selected_topic_key:
                for i in range(self.nav_list.count()):
                    it = self.nav_list.item(i)
                    members = it.data(self._ROLE_GROUP) or []
                    if self._selected_topic_key in members or it.data(self._ROLE_KEY) == self._selected_topic_key:
                        it.setSelected(True)
                        self.nav_list.setCurrentItem(it)
                        break
            else:
                sys_item.setSelected(True)
                self.nav_list.setCurrentItem(sys_item)

            self.nav_list.blockSignals(False)

        def _selected_topic_keys(self) -> list[str]:
            """Return all individual topic names for the current multi-selection."""
            result: list[str] = []
            seen: set[str] = set()
            for it in self.nav_list.selectedItems():
                members = it.data(self._ROLE_GROUP) or []
                for t in members:
                    if t not in seen:
                        seen.add(t)
                        result.append(t)
            return result

        # -------------------------------------------------------------------
        # Rendering
        # -------------------------------------------------------------------

        def _render_overview(self) -> None:
            summary = self.graph_index.get("summary") or {}
            if self._view_mode == VIEW_STATE:
                payload = _builder.build_state(
                    graph_index=self.graph_index,
                    expanded_topics=self.expanded_topics,
                    expanded_modules=self.expanded_modules,
                )
            else:
                payload = _builder.build_hierarchical(
                    self.graph_index,
                    expanded_topics=self.expanded_topics,
                    expanded_modules=self.expanded_modules,
                )
            detail_html = _topic_html.render_system_summary_details(summary)
            self._set_graph(
                payload.get("code", 'flowchart LR\nempty["No topic data"]'),
                payload.get("node_index", {}),
                payload.get("edge_index", {}),
                detail_html,
            )

        def _render_topic_view_multi(self, topic_names: list[str]) -> None:
            """Render the active view for one or more selected topics."""
            topic_map = self.graph_index.get("topics") or {}
            # Use the first topic as the primary for detail panel.
            primary = topic_names[0] if topic_names else None

            if self._view_mode == VIEW_STATE:
                payload = _builder.build_state(
                    self.graph_index,
                    selected_topics=set(topic_names),
                    expanded_topics=self.expanded_topics - set(topic_names),
                    expanded_modules=self.expanded_modules,
                )
            else:
                payload = _builder.build_hierarchical(
                    self.graph_index,
                    selected_topics=set(topic_names),
                    expanded_topics=self.expanded_topics - set(topic_names),
                    expanded_modules=self.expanded_modules,
                )

            if primary and primary in topic_map:
                detail_html = _topic_html.render_topic_details(primary, topic_map[primary])
                health_issues = self.topic_health_by_topic.get(primary) or []
                if health_issues:
                    badge_items = []
                    for issue in health_issues:
                        if not isinstance(issue, dict):
                            continue
                        badge_items.append(str(issue.get("kind") or "unknown"))
                    badges = ", ".join(sorted(set(badge_items)))
                    warning_html = (
                        "<div style='margin:0 0 8px 0;padding:8px;border:1px solid #7f3b3b;"
                        "background:#2b1f1f;color:#ffb3b3;'>"
                        "<b>Topic Health Warning</b><br/>"
                        f"Issues: {_html.escape(badges)}"
                        "</div>"
                    )
                    detail_html = warning_html + detail_html
            else:
                detail_html = _topic_html.render_system_summary_details(
                    self.graph_index.get("summary") or {}
                )

            self._set_graph(
                payload.get("code", 'flowchart LR\nempty["No topic data"]'),
                payload.get("node_index", {}),
                payload.get("edge_index", {}),
                detail_html,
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
            topic_map = self.graph_index.get("topics") or {}
            module_map = self.graph_index.get("modules") or {}

            # Pre-compute 2-hop neighbourhood for module seeds:
            # module seed → published/subscribed topics → all publishers/subscribers of those topics.
            extra_topics: set[str] = set()
            extra_modules: set[str] = set()
            for m in self.expanded_modules:
                me = module_map.get(m) or {}
                for t in me.get("publishes", []) + me.get("subscribes", []):
                    if t not in topic_map:
                        continue
                    extra_topics.add(t)
                    te = topic_map[t]
                    extra_modules.update(
                        m2
                        for m2 in te.get("publishers", []) + te.get("subscribers", [])
                        if m2 in module_map
                    )
            # Exclude seeds from expanded sets since they are already passed as selected
            # parameters, to preserve their purple highlight.
            extra_topics -= self.expanded_topics
            extra_modules -= self.expanded_modules

            if self._view_mode == VIEW_STATE:
                payload = _builder.build_state(
                    self.graph_index,
                    selected_topics=set(self.expanded_topics),
                    selected_modules=set(self.expanded_modules),
                    expanded_topics=extra_topics,
                    expanded_modules=extra_modules,
                )
            else:
                payload = _builder.build_hierarchical(
                    self.graph_index,
                    selected_topics=set(self.expanded_topics),
                    selected_modules=set(self.expanded_modules),
                    expanded_topics=extra_topics,
                    expanded_modules=extra_modules,
                )
            detail_html = _topic_html.render_view_details(
                "Temporary Graph",
                [
                    f"Temporary topic seeds: {len(self.expanded_topics)}",
                    f"Temporary module seeds: {len(self.expanded_modules)}",
                    "그래프 노드 우클릭 [표시 확장]은 현재 임시 그래프에 연결 노드와 엣지를 계속 추가합니다.",
                ],
            )
            self._set_graph(
                payload.get("code", 'flowchart LR\nempty["No topic data"]'),
                payload.get("node_index", {}),
                payload.get("edge_index", {}),
                detail_html,
            )

        # -------------------------------------------------------------------
        # Event handlers
        # -------------------------------------------------------------------

        def _on_selection_changed(self) -> None:
            selected = self._selected_topic_keys()
            if selected:
                self._selected_topic_key = selected[0]
                self._render_topic_view_multi(selected)
            else:
                self._selected_topic_key = None
                self._render_overview()

        def _on_view_mode_changed(self) -> None:
            self._view_mode = str(self._mode_combo.currentData())
            self.render_current()

        def _on_list_context_menu(self, pos) -> None:
            if not (self.expanded_topics or self.expanded_modules):
                return
            menu = qt.QMenu(self)
            clear_action = menu.addAction("임시 그래프 해제")
            action = menu.exec(qt.QCursor.pos())
            if action == clear_action:
                self._clear_expansion()

        def _clear_expansion(self) -> None:
            self.expanded_topics.clear()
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
                if not meta and isinstance(data, dict) and data.get("entity_type") == "topic":
                    meta = self.metadata_map.get(data.get("label") or "")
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
            can_expand = entity_type in {"topic", "module"}
            is_module = entity_type == "module"
            menu = qt.QMenu(self)
            copy_action   = menu.addAction("이름 복사")
            expand_action = menu.addAction("표시 확장") if can_expand else None
            impact_action = menu.addAction("영향도 분석") if is_module else None
            action = menu.exec(qt.QCursor.pos())
            if action == copy_action:
                qt.copy_text_to_clipboard(copy_text)
            elif expand_action and action == expand_action and entity_key:
                topic_seeds, module_seeds = _temporary_graph_seed(
                    self.graph_index,
                    entity_type=entity_type,
                    entity_key=str(entity_key),
                )
                self.expanded_topics.update(topic_seeds)
                self.expanded_modules.update(module_seeds)
                self._populate_list()
                self._render_temporary_graph()
            elif impact_action and action == impact_action and entity_key:
                payload = _builder.build_impact(self.graph_index, focus_module=entity_key)
                detail  = _topic_html.render_view_details(
                    f"Impact Analysis · {entity_key}", [f"Module: {entity_key}"]

                )
                self._set_graph(
                    payload.get("code", 'flowchart LR\nempty["No topic data"]'),
                    payload.get("node_index", {}),
                    payload.get("edge_index", {}),
                    detail,
                )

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

    return TopicsPane


__all__ = [
    "SYSTEM_OVERVIEW_ITEM",
    "_temporary_graph_seed",
    "create_topics_pane",
]
