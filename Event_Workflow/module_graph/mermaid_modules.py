"""mermaid_modules.py – Module-centric Mermaid diagram builders.

Provides diagram builders dedicated to the Modules pane:
  build_module_sequence_view         – sequenceDiagram for selected DisplayUnits.
  build_module_hierarchical_view     – flowchart TB of module-to-module relations.
  build_module_impact_view_by_selection – impact-analysis flowchart for a selected module.
  build_module_relations_block       – overview of all inferred module relations.

Shared label / ID helpers are imported from mermaid_topics to avoid duplication.
"""
from __future__ import annotations

from typing import Any, Iterable
import json
from collections import defaultdict
from ..html_renderers import ModuleHtmlRenderer, DisplayUnit, TopicHtmlRenderer
from ..settings_widget.setting.cach_helper import Classifier
from Event_Workflow.topics_graph.mermaid_topics import (
    _append_class_assignments,
        _choose_focus_module,
        _quote_label,
        _relation_flags,
        build_node_payload,
        build_module_impact_view,
        build_node_index,
        build_edge_payload,
        format_node_label,
        format_sequence_label,
        format_topic_list,
        edge_to_id,
        module_to_id,
        render_module_node,
        render_topic_node,
        shorten_module,
        shorten_topic,
        topic_to_id,
    )

_MODULE_HTML = ModuleHtmlRenderer()
_TOPIC_HTML = TopicHtmlRenderer()


def _unique_locations(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for value in values:
        key = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _locations_for_module(locations: list[dict[str, Any]] | None, module_name: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for loc in locations or []:
        if isinstance(loc, dict) and loc.get("module") == module_name:
            result.append(dict(loc))
    return result

# ---------------------------------------------------------------------------
# 공유 인스턴스를 통한 실행 인터페이스 (Facade)
# ---------------------------------------------------------------------------

def render_display_unit_detail(unit: DisplayUnit, module_map: dict[str, Any]) -> str:
    return _MODULE_HTML.render_display_unit_detail(unit, module_map)


def render_display_unit_detail_split(unit: DisplayUnit, module_map: dict[str, Any]) -> tuple[str, str]:
    return  _MODULE_HTML.render_display_unit_detail_split(unit, module_map)


def render_module_detail_split(module_name: str, module_entry: dict[str, Any]) -> tuple[str, str]:
    return _MODULE_HTML.render_module_detail_split(module_name, module_entry)


def render_module_sequence_details(
    selected_modules: Iterable[str],
    *,
    related_module_count: int,
    related_model_count: int,
    view_companion_count: int,
    event_flow_count: int,
) -> str:
    return _MODULE_HTML.render_module_sequence_details(
        selected_modules,
        related_module_count=related_module_count,
        related_model_count=related_model_count,
        view_companion_count=view_companion_count,
        event_flow_count=event_flow_count,
    )


def render_empty_module_sequence_details() -> str:
    return _MODULE_HTML.render_empty_module_sequence_details()


def render_module_detail(module_name: str, module_entry: dict[str, Any]) -> str:
    return _MODULE_HTML.render_module_detail(module_name, module_entry)

# ---------------------------------------------------------------------------
# Module-centric diagram builders
# ---------------------------------------------------------------------------

def build_module_sequence_view(
    graph_index: dict[str, Any],
    selected_units: list[DisplayUnit],
    module_html: ModuleHtmlRenderer | None = None,
) -> dict[str, Any]:
    """Build a sequenceDiagram payload for one or more selected DisplayUnits.

    All constituent members of every selected DisplayUnit are expanded into
    the diagram as individual participants so the actual event flows are
    visible.  Related modules (those sharing topics) are included too.
    """
    html = module_html or _MODULE_HTML
    module_map = graph_index.get("modules") or {}
    all_relations = (graph_index.get("edges") or {}).get("module_relations") or []

    if not selected_units:
        return {
            "title": "Merged Module Sequence",
            "code": "sequenceDiagram\n    autonumber\n    Note over System: No module selected",
            "node_index": {},
            "details_html": html.render_empty_module_sequence_details(),
        }

    # Collect all members from every selected unit (preserving order).
    selected_members: list[str] = []
    seen_members: set[str] = set()
    for unit in selected_units:
        for m in unit.members:
            if m not in seen_members:
                seen_members.add(m)
                selected_members.append(m)

    # Expand: include related modules that share topics with selected members.
    related_members = set(selected_members)
    active_relations = []
    
    for rel in all_relations:
        # 선택된 모듈이 발행자 혹은 구독자인 관계만 필터링
        if rel["source"] in seen_members or rel["target"] in seen_members:
            related_members.add(rel["source"])
            related_members.add(rel["target"])
            active_relations.append(rel)

    lines = ["sequenceDiagram", "    autonumber"]
    node_index: dict[str, dict[str, str]] = {}
    aliases: dict[str, str] = {}

    # Selected-unit members first, then sorted related.
    ordered = list(selected_members) + sorted(related_members - set(selected_members), key=lambda n: n.lower())
    for m in ordered:
        if m not in module_map: continue
        role = module_map[m].get("role", "Other")
        role_tag = {"Controller": "[C]", "Management": "[Mgr]", "Model": "[M]", "View": "[V]", "Service": "[S]"}.get(role, "")
        stem = m.split(".")[-1]
        alias = module_to_id(m)
        aliases[m] = alias
        label = f"{role_tag} {stem}" if role_tag else stem
        lines.append(f'    participant {alias} as {format_sequence_label(label)}')
        node_index[alias] = build_node_payload("module", m, label=label)

    # Message Flow builder – for each topic, find all publisher-subscriber pairs and draw edges.
    event_lines = 0
    edge_index: dict[str, dict[str, Any]] = {}
    for rel in active_relations:
        pub, sub = rel["source"], rel["target"]
        if pub not in aliases or sub not in aliases: continue
        
        for t in rel["topics"]:
            edge_id = edge_to_id(f"sequence::{pub}::{sub}::{t}")
            message_label = format_sequence_label(
                f"{shorten_topic(t)} · {shorten_module(pub)} → {shorten_module(sub)}",
                max_lines=3,
            )
            # 별도의 location 필터링 로직 없이 rel["pub_locs"] 등을 그대로 사용
            edge_index[edge_id] = build_edge_payload(
                edge_id,
                relation_type="sequence",
                source_type="module", source_key=pub,
                target_type="module", target_key=sub,
                label=f"{shorten_topic(t)} · {shorten_module(pub)} → {shorten_module(sub)}",
                diagram_label=message_label,
                topics=[t],
                publish_locations=[loc for loc in rel.get("pub_locs", []) if loc.get("resolved_topic") == t],
                subscribe_locations=[loc for loc in rel.get("sub_locs", []) if loc.get("resolved_topic") == t],
                source_label=shorten_module(pub),
                target_label=shorten_module(sub),
            )
            lines.append(f"    {aliases[pub]}->>{aliases[sub]}: {message_label}")
            event_lines += 1

    if event_lines == 0:
        lines.append("    Note over System: No shared event flow found for the selected modules")

    anchor_names = [u.anchor_module for u in selected_units]
    model_role = Classifier.type_name("model")
    view_role = Classifier.type_name("view")
    related_model_count = sum(
        1
        for m in related_members
        if Classifier.classify_entity("module", title=m, meta=module_map.get(m) or {}).get("role") == model_role
    )
    details_html = html.render_module_sequence_details(
        anchor_names,
        related_module_count=len(related_members),
        related_model_count=related_model_count,
        view_companion_count=sum(
            1
            for m in selected_members
            if Classifier.classify_entity("module", title=m, meta=module_map.get(m) or {}).get("role") == view_role
        ),
        event_flow_count=event_lines,
    )
    return {
        "title": f"Merged Module Sequence · {len(selected_units)} unit(s)",
        "code": "\n".join(lines),
        "node_index": node_index,
        "edge_index": edge_index,
        "details_html": details_html,
    }


def build_module_hierarchical_view(
    graph_index: dict[str, Any],
    selected_modules: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build a flowchart TB showing module-to-module relations for selected modules.

    Selected modules are highlighted in purple; directly connected modules are
    shown as ordinary module nodes.  Edges are drawn per topic (one edge per
    unique publisher→subscriber pair, labelled with the topic's last segment).
    """
    module_map = graph_index.get("modules") or {}
    all_relations = (graph_index.get("edges") or {}).get("module_relations") or []
    selected: set[str] = set(selected_modules or []) & module_map.keys()

    if not selected:
        selected = set(list(module_map.keys())[:20])

    # Expand to all modules directly connected through shared topics.
    visible_relations = [
        rel for rel in all_relations
        if rel["source"] in selected or rel["target"] in selected
    ]
    
    visible_mods: set[str] = set(selected)
    for rel in visible_relations:
        visible_mods.add(rel["source"])
        visible_mods.add(rel["target"])

    lines = ["flowchart TB"]
    
    # Node Rendering (only for modules in view).
    node_index: dict[str, dict[str, Any]] = {}
    for m in sorted(visible_mods):
        if m in module_map:
            lines.append(render_module_node(module_map[m]))
            node_index[module_to_id(m)] = build_node_payload("module", m)

    # Module-to-module edges (skip intermediate topic nodes for clarity).
    edge_index: dict[str, dict[str, Any]] = {}
    for rel in visible_relations:
        pub, sub = rel["source"], rel["target"]
        topic_list = rel["topics"]
        
        edge_id = edge_to_id(f"module_relation::{pub}::{sub}::{','.join(topic_list)}")
        edge_label = format_topic_list(topic_list, max_items=3) or shorten_topic(topic_list[0])
        
        # graph_builder에서 서빙된 데이터를 기반으로 페이로드 구성
        edge_index[edge_id] = build_edge_payload(
            edge_id,
            relation_type="module_relation",
            source_type="module",
            source_key=pub,
            target_type="module",
            target_key=sub,
            label=f"{shorten_module(pub)} → {shorten_module(sub)} ({len(topic_list)} topics)",
            diagram_label=edge_label,
            topics=topic_list,
            publish_locations=rel.get("pub_locs", []), # Builder에서 제공
            subscribe_locations=rel.get("sub_locs", []), # Builder에서 제공
            source_label=shorten_module(pub),
            target_label=shorten_module(sub),
        )
        lines.append(f"{module_to_id(pub)} {edge_id}@-->|{_quote_label(edge_label)}| {module_to_id(sub)}")

    lines.extend(Classifier.build_mermaid_classdefs())
    groups: dict[str, list[str]] = defaultdict(list)
    for module_name in sorted(visible_mods):
        if module_name not in module_map:
            continue
        classify_info = Classifier.classify_entity("module", title=module_name, meta=module_map.get(module_name) or {})
        state_name = "selected" if module_name in selected else "plugin" if classify_info.get("plugin") else None
        groups[Classifier.resolve_mermaid_node_class(classify_info, state_name=state_name)].append(module_to_id(module_name))
    _append_class_assignments(lines, groups)
    
    return {
        "title": "Module Hierarchy",
        "code": "\n".join(lines),
        "node_index": node_index,
        "edge_index": edge_index,
        "details_html": _TOPIC_HTML.render_view_details("Module Hierarchy", [
            f"Selected modules: {len(selected)}",
            f"Connected modules in view: {len(visible_mods)}",
            f"Module-to-module event flows: {len(edge_index)}",
        ]),
    }

def build_module_impact_view_by_selection(
    graph_index: dict[str, Any],
    selected_modules: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build an impact-analysis flowchart focused on the first selected module.

    Delegates to the shared ``build_module_impact_view`` from mermaid_topics;
    the focus module is derived from the selection list.
    """
    module_map = graph_index.get("modules") or {}
    selected = list(selected_modules or [])
    
    # 1. Focus module decision
    focus = next((m for m in selected if m in module_map), None)
    if not focus:
        focus = _choose_focus_module(graph_index)
    
    if not focus or focus not in module_map:
        return {
            "title": "Module Impact Analysis",
            "code": "flowchart LR\n    id1[No Module Selected]",
            "node_index": {},
            "details_html": _TOPIC_HTML.render_view_details("Impact Analysis", ["No module focus found."])
        }

    # 2. Extract upstream/downstream data
    focus_entry = module_map[focus]
    upstream = focus_entry.get("upstream_modules", [])
    downstream = focus_entry.get("downstream_modules", [])
    visible_mods = {focus} | set(upstream) | set(downstream)
    
    lines = ["flowchart LR"]
    node_index: dict[str, dict[str, Any]] = {}
    
    # 3. Render nodes
    for m_name in sorted(visible_mods):
        if m_name in module_map:
            lines.append(render_module_node(module_map[m_name]))
            node_index[module_to_id(m_name)] = build_node_payload("module", m_name)
    
    # 4. Build edges
    edge_index: dict[str, dict[str, Any]] = {}
    all_relations = graph_index.get("edges", {}).get("module_relations", [])
    
    for rel in all_relations:
        pub, sub = rel["source"], rel["target"]
        if (pub == focus and sub in downstream) or (sub == focus and pub in upstream):
            edge_id = edge_to_id(f"impact::{pub}::{sub}")
            topic_list = rel["topics"]
            edge_label = format_topic_list(topic_list, max_items=2)
            
            edge_index[edge_id] = build_edge_payload(
                edge_id,
                relation_type="impact",
                source_type="module", source_key=pub,
                target_type="module", target_key=sub,
                label=f"{shorten_module(pub)} → {shorten_module(sub)}",
                diagram_label=edge_label,
                topics=topic_list,
                publish_locations=rel.get("pub_locs", []),
                subscribe_locations=rel.get("sub_locs", []),
                source_label=shorten_module(pub),
                target_label=shorten_module(sub)
            )
            lines.append(f"{module_to_id(pub)} -- {_quote_label(edge_label)} --> {module_to_id(sub)}")
    
    # 5. Styling and class definitions (Refactored)
    lines.extend(Classifier.build_mermaid_classdefs())
    role_groups = defaultdict(list)
    for m_name in visible_mods:
        m_id = module_to_id(m_name)
        classify_info = Classifier.classify_entity("module", title=m_name, meta=module_map.get(m_name) or {})
        state_name = "selected" if m_name == focus else "plugin" if classify_info.get("plugin") else None
        role_groups[Classifier.resolve_mermaid_node_class(classify_info, state_name=state_name)].append(m_id)

    for role_class, ids in role_groups.items():
        if ids:
            lines.append(f"class {','.join(ids)} {role_class};")

    return {
        "title": f"Impact Analysis: {shorten_module(focus)}",
        "code": "\n".join(lines),
        "node_index": node_index,
        "edge_index": edge_index,
        "details_html": _MODULE_HTML.render_module_detail(focus, focus_entry)
    }

def build_module_relations_block(graph_index: dict[str, Any]) -> str:
    """Build a module-relations flowchart for the top-30 inferred relations."""
    lines = ["flowchart LR"]
    module_map = graph_index.get("modules") or {}
    relations = (graph_index.get("edges") or {}).get("module_relations") or []
    vis: set[str] = set()
    for rel in relations[:30]:
        vis.add(rel["source"])
        vis.add(rel["target"])
    if not vis:
        return 'flowchart LR\nempty["No inferred module relations found"]'
    for m in sorted(vis):
        if m in module_map:
            lines.append(render_module_node(module_map[m]))
    for rel in relations[:30]:
        tc = rel.get("weight", len(rel.get("topics", [])))
        topic_label = format_topic_list(rel.get("topics") or [], max_items=2)
        short_label = _quote_label(topic_label or f"{tc} topic(s)")
        lines.append(
            f"{module_to_id(rel['source'])} -->|{short_label}| {module_to_id(rel['target'])}"
        )
    lines.extend(Classifier.build_mermaid_classdefs())
    groups: dict[str, list[str]] = defaultdict(list)
    for module_name in sorted(vis):
        if module_name not in module_map:
            continue
        classify_info = Classifier.classify_entity("module", title=module_name, meta=module_map.get(module_name) or {})
        state_name = "plugin" if classify_info.get("plugin") else None
        groups[Classifier.resolve_mermaid_node_class(classify_info, state_name=state_name)].append(module_to_id(module_name))
    _append_class_assignments(lines, groups)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# ModuleDiagramBuilder – convenience class
# ---------------------------------------------------------------------------

class ModuleDiagramBuilder:
    """Builds Mermaid diagrams for the Modules pane.

    Wraps the module-level build_* functions so callers get a stateful object
    with a consistent interface (mirrors TopicDiagramBuilder from mermaid_topics).
    """

    def __init__(self, module_html: ModuleHtmlRenderer | None = None) -> None:
        self._module_html = module_html or _MODULE_HTML

    def build_sequence(
        self,
        graph_index: dict[str, Any],
        selected_units: list[DisplayUnit],
    ) -> dict[str, Any]:
        return build_module_sequence_view(
            graph_index, selected_units, module_html=self._module_html
        )

    def build_hierarchical(
        self,
        graph_index: dict[str, Any],
        selected_modules: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        return build_module_hierarchical_view(graph_index, selected_modules)

    def build_impact(
        self,
        graph_index: dict[str, Any],
        selected_modules: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        return build_module_impact_view_by_selection(graph_index, selected_modules)

    def build_relations(self, graph_index: dict[str, Any]) -> str:
        return build_module_relations_block(graph_index)


__all__ = [
    "ModuleDiagramBuilder",
    "build_module_sequence_view",
    "build_module_hierarchical_view",
    "build_module_impact_view_by_selection",
    "build_module_relations_block",
    "render_display_unit_detail",
    "render_display_unit_detail_split",
    "render_empty_module_sequence_details",
    "render_module_detail",
    "render_module_detail_split",
    "render_module_sequence_details",

]
