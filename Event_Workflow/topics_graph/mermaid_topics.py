"""mermaid_topics.py – Topic-centric Mermaid diagram builders.

Provides diagram builders dedicated to the Topics pane:
  build_hierarchical_view   – flowchart TB of topics ↔ module relationships.
  build_semantic_view       – flowchart LR with semantic edge labels.
  build_module_impact_view  – impact-analysis flowchart from a focus module.
  build_full_system_sequence – full system sequenceDiagram.

Shared label / ID helpers are exported so that mermaid_modules.py can import
them without creating a circular dependency.
"""
from __future__ import annotations

from collections import defaultdict
import unicodedata
import uuid
from typing import Any, Iterable, Mapping, Set
from ..html_renderers import TopicHtmlRenderer
from ..settings_widget.setting.cach_helper import Classifier

_DETAILS_RENDERER = TopicHtmlRenderer()
_TOPIC_NODE_IDS: dict[str, str] = {}
_MODULE_NODE_IDS: dict[str, str] = {}
_EDGE_IDS: dict[str, str] = {}

# ---------------------------------------------------------------------------
# HTML rendering helpers
# ---------------------------------------------------------------------------

def render_topic_details(topic_name: str, entry: Mapping[str, Any]) -> str:
    return _DETAILS_RENDERER.render_topic_details(topic_name, entry)


def render_system_summary_details(summary: Mapping[str, Any]) -> str:
    return _DETAILS_RENDERER.render_system_summary_details(summary)


def render_view_details(title: str, bullets: list[str]) -> str:
    return _DETAILS_RENDERER.render_view_details(title, bullets)

# ---------------------------------------------------------------------------
# ID helpers
# ---------------------------------------------------------------------------

def _node_uuid_id(cache: dict[str, str], name: str, prefix: str) -> str:
    """Return a simple cached UUID node ID for the current Python process.

    The cache is module-level so repeated renders reuse the same UUID string
    for the same entity name without extra node-ID reconstruction logic.
    """
    node_id = cache.get(name)
    if node_id is None:
        node_id = f"{prefix}_{uuid.uuid4().hex}"
        cache[name] = node_id
    return node_id


def topic_to_id(topic: str) -> str:
    return _node_uuid_id(_TOPIC_NODE_IDS, topic, "t")


def module_to_id(module: str) -> str:
    return _node_uuid_id(_MODULE_NODE_IDS, module, "m")


def edge_to_id(edge_key: str) -> str:
    return _node_uuid_id(_EDGE_IDS, edge_key, "e")


# ---------------------------------------------------------------------------
# Label helpers
# ---------------------------------------------------------------------------

def shorten_module(module: str) -> str:
    parts = [p for p in module.split(".") if p]
    if len(parts) <= 3:
        return module
    return ".".join(parts[-3:])


def shorten_topic(topic: str) -> str:
    text = str(topic).strip()
    if len(text) <= 56:
        return text
    return f"{text[:26]}…{text[-24:]}"


def _display_width(value: str) -> int:
    width = 0
    for ch in str(value):
        width += 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1
    return width


def _split_balanced(value: str, target: int) -> tuple[str, str]:
    text = str(value).strip()
    if not text:
        return "", ""
    break_chars = set("./:_- >|,;)")
    width = 0
    last_break = None
    best_break = None
    for i, ch in enumerate(text):
        width += 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1
        if ch in break_chars:
            last_break = i + 1
            if width <= target:
                best_break = i + 1
        if width >= target:
            split_at = best_break or last_break or i + 1
            left = text[:split_at].rstrip("./:_- >|,;")
            right = text[split_at:].lstrip("./:_- >|,;")
            return left, right
    return text, ""


def wrap_label_lines(
    value: str,
    preferred_width: int = 17,
    extended_width: int = 34,
    max_lines: int = 2,
) -> list[str]:
    text = " ".join(str(value).split())
    if not text:
        return [""]
    total = _display_width(text)
    if total <= preferred_width:
        return [text]
    if total <= extended_width:
        left, right = _split_balanced(text, max(preferred_width, total // 2))
        return [ln for ln in (left, right) if ln]
    lines: list[str] = []
    remaining = text
    while remaining and len(lines) < max_lines - 1:
        left, right = _split_balanced(remaining, preferred_width)
        if not left:
            break
        lines.append(left)
        remaining = right
        if _display_width(remaining) <= extended_width:
            break
    if remaining:
        if _display_width(remaining) > extended_width:
            left, right = _split_balanced(remaining, preferred_width)
            lines.extend(p for p in (left, right) if p)
        else:
            lines.append(remaining)
    return [ln for ln in lines[:max_lines] if ln]


def _quote_label(value: str) -> str:
    return str(value).replace('"', "'")


def format_node_label(value: str) -> str:
    lines = wrap_label_lines(value, max_lines=2)
    font_size = 11 if len(lines) == 2 else 12
    content = "<br/>".join(_quote_label(ln) for ln in lines)
    if len(lines) > 1 or font_size != 12:
        return f"<span style='font-size:{font_size}px'>{content}</span>"
    return content


def format_sequence_label(value: str, max_lines: int = 2) -> str:
    lines = wrap_label_lines(value, max_lines=max_lines)
    return "<br/>".join(ln.replace('"', "'") for ln in lines)


def format_topic_list(topics: Iterable[str], *, max_items: int = 3) -> str:
    ordered: list[str] = []
    seen: set[str] = set()
    for topic in topics:
        text = str(topic).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(shorten_topic(text))
    if not ordered:
        return ""
    if len(ordered) <= max_items:
        return " · ".join(ordered)
    return " · ".join(ordered[:max_items]) + f" (+{len(ordered) - max_items})"


# ---------------------------------------------------------------------------
# Node rendering helpers
# ---------------------------------------------------------------------------

def render_topic_node(topic_entry: dict[str, Any]) -> str:
    label = topic_entry.get("short_label") or topic_entry.get("topic")
    return f'{topic_to_id(topic_entry["topic"])}(["{format_node_label(label)}"])'


def render_module_node(module_entry: dict[str, Any]) -> str:
    label = module_entry.get("short_label") or module_entry.get("module")
    module_id = module_to_id(module_entry["module"])
    content = format_node_label(label)
    return Classifier.render_module_node(
        module_id,
        content,
        module_entry.get("module") or "",
        role=module_entry.get("role"),
        path=module_entry.get("path"),
    )


def build_node_payload(
    entity_type: str,
    entity_key: str,
    *,
    label: str | None = None,
) -> dict[str, str]:
    """Build a node_index payload aligned with graph_index naming.

    Parameters
    ----------
    entity_type:
        ``"topic"`` or ``"module"``.
    entity_key:
        Canonical lookup value shared with graph_index metadata.
    label:
        Optional display label override. Defaults to ``entity_key``.

    Returns
    -------
    dict[str, str]
        Common payload fields plus ``topic_name`` for topic nodes or
        ``module_name`` for module nodes.
    """
    payload = {
        "entity_type": entity_type,
        "entity_key": entity_key,
        "label": label or entity_key,
    }
    if entity_type == "module":
        payload["module_name"] = entity_key
    elif entity_type == "topic":
        payload["topic_name"] = entity_key
    return payload


def build_edge_payload(
    edge_key: str,
    *,
    relation_type: str,
    source_type: str,
    source_key: str,
    target_type: str,
    target_key: str,
    label: str | None = None,
    diagram_label: str | None = None,
    topics: Iterable[str] | None = None,
    publish_locations: list[dict[str, Any]] | None = None,
    subscribe_locations: list[dict[str, Any]] | None = None,
    source_label: str | None = None,
    target_label: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    topic_list = [str(topic).strip() for topic in (topics or []) if str(topic).strip()]
    payload: dict[str, Any] = {
        "entity_type": "edge",
        "entity_key": edge_key,
        "name": label or edge_key,
        "edge_id": edge_key,
        "edge_key": edge_key,
        "edge_label": diagram_label or label or edge_key,
        "relation_type": relation_type,
        "source_type": source_type,
        "source_key": source_key,
        "target_type": target_type,
        "target_key": target_key,
        "source_label": source_label or source_key,
        "target_label": target_label or target_key,
        "topics": topic_list,
        "topic_count": len(topic_list),
    }
    if source_type == "module": payload["source_module"] = source_key
    elif source_type == "topic":
        payload["source_topic"] = source_key
    if target_type == "module": payload["target_module"] = target_key
    elif target_type == "topic":
        payload["target_topic"] = target_key
    if publish_locations is not None:
        payload["publish_locations"] = publish_locations
    if subscribe_locations is not None:
        payload["subscribe_locations"] = subscribe_locations
    if extra:
        payload.update(extra)
    return payload


def build_node_index(topic_keys: Iterable[str],module_keys: Iterable[str]) -> dict[str, dict[str, str]]:
    index: dict[str, dict[str, str]] = {}
    for t in topic_keys:
        index[topic_to_id(t)] = build_node_payload("topic", t)
    for m in module_keys:
        index[module_to_id(m)] = build_node_payload("module", m)
    return index


def _append_class_assignments(lines: list[str], assignments: dict[str, list[str]]) -> None:
    for class_name, node_ids in assignments.items():
        if node_ids:
            lines.append(f"class {','.join(node_ids)} {class_name};")


def _module_node_class(
    module_name: str,
    module_entry: Mapping[str, Any],
    *,
    selected: bool = False,
    plugin: bool = False,
) -> str:
    classify_info = Classifier.classify_entity("module", title=module_name, meta=module_entry)
    state_name = "selected" if selected else "plugin" if plugin or bool(classify_info.get("plugin")) else None
    return Classifier.resolve_mermaid_node_class(classify_info, state_name=state_name)


def _topic_node_class(*, selected: bool = False, plugin: bool = False, issue: bool = False) -> str:
    classify_info = Classifier.classify_entity("topic")
    # Topic nodes keep their base class colors. Only runtime-issue text emphasis is applied.
    state_name = "issue" if issue else None
    return Classifier.resolve_mermaid_node_class(classify_info, state_name=state_name)


# ---------------------------------------------------------------------------
# Selection helpers (Topic-centric)
# ---------------------------------------------------------------------------

def _sanitize(values: Iterable[str] | None, pool: dict) -> set[str]:
    if not values:
        return set()
    return {v for v in values if v in pool}


def _pick_default_topics(graph_index: dict[str, Any], limit: int = 4) -> list[str]:
    hinted = [
        t for t in (graph_index.get("summary") or {}).get("selection_hint_topics", [])
        if t in (graph_index.get("topics") or {})
    ]
    if hinted:
        return hinted[:limit]
    ranked = sorted(
        (graph_index.get("topics") or {}).values(),
        key=lambda e: (
            -int(e.get("runtime_issue_count", 0)),
            -(int(e.get("publisher_count", 0)) + int(e.get("subscriber_count", 0))),
            e.get("topic", ""),
        ),
    )
    return [e["topic"] for e in ranked[:limit]]


def resolve_visible_selection(
    graph_index: dict[str, Any],
    *,
    selected_topics: Iterable[str] | None = None,
    selected_modules: Iterable[str] | None = None,
    expanded_topics: Iterable[str] | None = None,
    expanded_modules: Iterable[str] | None = None,
) -> dict[str, Set[str]]:
    topic_map = graph_index.get("topics") or {}
    module_map = graph_index.get("modules") or {}
    chosen_topics = _sanitize(selected_topics, topic_map)
    chosen_modules = _sanitize(selected_modules, module_map)
    open_topics = _sanitize(expanded_topics, topic_map)
    open_modules = _sanitize(expanded_modules, module_map)
    if not chosen_topics and not chosen_modules:
        chosen_topics = set(_pick_default_topics(graph_index))
    visible_topics = set(chosen_topics) | set(open_topics)
    visible_modules = set(chosen_modules) | set(open_modules)
    for topic_name in chosen_topics | open_topics:
        entry = topic_map.get(topic_name) or {}
        visible_modules.update(entry.get("publishers", []))
        visible_modules.update(entry.get("subscribers", []))
    for module_name in chosen_modules | open_modules:
        entry = module_map.get(module_name) or {}
        visible_topics.update(entry.get("publishes", []))
        visible_topics.update(entry.get("subscribes", []))
    return {
        "selected_topics": chosen_topics,
        "selected_modules": chosen_modules,
        "expanded_topics": open_topics,
        "expanded_modules": open_modules,
        "visible_topics": visible_topics,
        "visible_modules": visible_modules,
    }


def _relation_flags(topic_entry: dict[str, Any], module_name: str) -> dict[str, bool]:
    wildcard = filtered = False
    for loc in topic_entry.get("subscribe_locations", []):
        if loc.get("module") != module_name:
            continue
        wildcard = wildcard or bool(loc.get("wildcard"))
        filtered = filtered or bool(loc.get("has_filter"))
    return {"wildcard": wildcard, "filtered": filtered}


def _locations_for_module(locations: list[dict[str, Any]] | None, module_name: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for loc in locations or []:
        if isinstance(loc, dict) and loc.get("module") == module_name:
            result.append(dict(loc))
    return result

# ---------------------------------------------------------------------------
# Topic-centric diagram builders
# ---------------------------------------------------------------------------

def build_hierarchical_view(
    graph_index: dict[str, Any],
    *,
    selected_topics: Iterable[str] | None = None,
    selected_modules: Iterable[str] | None = None,
    expanded_topics: Iterable[str] | None = None,
    expanded_modules: Iterable[str] | None = None,
    _renderer: TopicHtmlRenderer | None = None,
) -> dict[str, Any]:
    renderer = _renderer or _DETAILS_RENDERER
    state = resolve_visible_selection(
        graph_index,
        selected_topics=selected_topics,
        selected_modules=selected_modules,
        expanded_topics=expanded_topics,
        expanded_modules=expanded_modules,
    )
    topic_map = graph_index.get("topics") or {}
    module_map = graph_index.get("modules") or {}
    edge_index: dict[str, dict[str, Any]] = {}
    lines = ["flowchart TB"]
    vis_modules = sorted(state["visible_modules"])
    vis_topics = sorted(state["visible_topics"])
    if not vis_topics and not vis_modules:
        lines.append("empty[\"No EDA data available\"]")
        return {
            "title": "Hierarchical Layout",
            "code": "\n".join(lines),
            "node_index": {},
            "details_html": renderer.render_view_details("Hierarchical Layout", ["EDA graph data was not available."]),
        }
    for m in vis_modules:
        lines.append(render_module_node(module_map[m]))
    for t in vis_topics:
        lines.append(render_topic_node(topic_map[t]))
    for t in vis_topics:
        te = topic_map[t]
        tid = topic_to_id(t)
        for pub in te.get("publishers", []):
            if pub in state["visible_modules"]:
                edge_id = edge_to_id(f"topic_publish::{pub}::{t}")
                edge_index[edge_id] = build_edge_payload(
                    edge_id,
                    relation_type="publish",
                    source_type="module",
                    source_key=pub,
                    target_type="topic",
                    target_key=t,
                    label=f"{shorten_module(pub)} → {shorten_topic(t)}",
                    diagram_label="publish",
                    topics=[t],
                    publish_locations=_locations_for_module(te.get("publish_locations"), pub),
                    source_label=shorten_module(pub),
                    target_label=shorten_topic(t),
                    extra={"module_name": pub, "topic_name": t},
                )
                lines.append(f"{module_to_id(pub)} {edge_id}@-->|publish| {tid}")
        for sub in te.get("subscribers", []):
            if sub not in state["visible_modules"]:
                continue
            flags = _relation_flags(te, sub)
            edge_id = edge_to_id(f"topic_subscribe::{t}::{sub}")
            edge_index[edge_id] = build_edge_payload(
                edge_id,
                relation_type="subscribe",
                source_type="topic",
                source_key=t,
                target_type="module",
                target_key=sub,
                label=f"{shorten_topic(t)} → {shorten_module(sub)}",
                diagram_label="wildcard" if flags["wildcard"] else "filtered" if flags["filtered"] else "subscribe",
                topics=[t],
                subscribe_locations=_locations_for_module(te.get("subscribe_locations"), sub),
                source_label=shorten_topic(t),
                target_label=shorten_module(sub),
                extra={
                    "wildcard": flags["wildcard"],
                    "filtered": flags["filtered"],
                    "module_name": sub,
                    "topic_name": t,
                },
            )
            if flags["wildcard"]:
                lines.append(f"{tid} {edge_id}@-. wildcard .-> {module_to_id(sub)}")
            elif flags["filtered"]:
                lines.append(f"{tid} {edge_id}@-. filtered .-> {module_to_id(sub)}")
            else:
                lines.append(f"{tid} {edge_id}@-->|subscribe| {module_to_id(sub)}")
    lines.extend(Classifier.build_mermaid_classdefs())
    groups: dict[str, list[str]] = defaultdict(list)
    focus_module = sorted(state["selected_modules"])[0] if state["selected_modules"] else None
    for m in vis_modules:
        nid = module_to_id(m)
        groups[
            _module_node_class(
                m,
                module_map.get(m) or {},
                selected=m in state["selected_modules"] and (focus_module is None or m == focus_module or m in state["selected_modules"]),
                plugin=m in state["expanded_modules"],
            )
        ].append(nid)

    for t in vis_topics:
        nid = topic_to_id(t)
        groups[
            _topic_node_class(
                selected=t in state["selected_topics"],
                plugin=t in state["expanded_topics"],
                issue=bool(topic_map[t].get("runtime_issue_codes")),
            )
        ].append(nid)
    _append_class_assignments(lines, groups)
    bullets = [
        f"Selected topics: {len(state['selected_topics'])} · selected modules: {len(state['selected_modules'])}",
        f"Visible topics: {len(vis_topics)} · visible modules: {len(vis_modules)}",
        f"Issue topics in view: {sum(1 for t in vis_topics if topic_map[t].get('runtime_issue_codes'))}",
    ]
    return {
        "title": "Hierarchical Layout",
        "code": "\n".join(lines),
        "node_index": build_node_index(vis_topics, vis_modules),
        "edge_index": edge_index,
        "details_html": renderer.render_view_details("Hierarchical Layout", bullets),
    }


def build_semantic_view(
    graph_index: dict[str, Any],
    *,
    selected_topics: Iterable[str] | None = None,
    selected_modules: Iterable[str] | None = None,
    expanded_topics: Iterable[str] | None = None,
    expanded_modules: Iterable[str] | None = None,
    _renderer: TopicHtmlRenderer | None = None,
) -> dict[str, Any]:
    renderer = _renderer or _DETAILS_RENDERER
    state = resolve_visible_selection(
        graph_index,
        selected_topics=selected_topics,
        selected_modules=selected_modules,
        expanded_topics=expanded_topics,
        expanded_modules=expanded_modules,
    )
    topic_map = graph_index.get("topics") or {}
    module_map = graph_index.get("modules") or {}
    lines = ["flowchart LR"]
    edge_index: dict[str, dict[str, Any]] = {}
    vis_modules = sorted(state["visible_modules"])
    vis_topics = sorted(state["visible_topics"])
    for m in vis_modules:
        lines.append(render_module_node(module_map[m]))
    for t in vis_topics:
        te = topic_map[t]
        label = te.get("short_label") or t
        if te.get("runtime_issue_codes"):
            label = f"⚠ {label}"
        lines.append(f'{topic_to_id(t)}(("{_quote_label(label)}"))')
    wildcard_edges = filtered_edges = 0
    for t in vis_topics:
        te = topic_map[t]
        tid = topic_to_id(t)
        for pub in te.get("publishers", []):
            if pub in state["visible_modules"]:
                edge_id = edge_to_id(f"semantic_emit::{pub}::{t}")
                edge_index[edge_id] = build_edge_payload(
                    edge_id,
                    relation_type="emit",
                    source_type="module",
                    source_key=pub,
                    target_type="topic",
                    target_key=t,
                    label=f"{shorten_module(pub)} → {shorten_topic(t)}",
                    diagram_label="emit",
                    topics=[t],
                    publish_locations=_locations_for_module(te.get("publish_locations"), pub),
                    source_label=shorten_module(pub),
                    target_label=shorten_topic(t),
                    extra={"module_name": pub, "topic_name": t},
                )
                lines.append(f"{module_to_id(pub)} {edge_id}@-->|emit| {tid}")
        for sub in te.get("subscribers", []):
            if sub not in state["visible_modules"]:
                continue
            flags = _relation_flags(te, sub)
            if flags["wildcard"]:
                wildcard_edges += 1
                edge_id = edge_to_id(f"semantic_wildcard::{t}::{sub}")
                edge_index[edge_id] = build_edge_payload(
                    edge_id,
                    relation_type="wildcard",
                    source_type="topic",
                    source_key=t,
                    target_type="module",
                    target_key=sub,
                    label=f"{shorten_topic(t)} → {shorten_module(sub)}",
                    diagram_label="wildcard",
                    topics=[t],
                    subscribe_locations=_locations_for_module(te.get("subscribe_locations"), sub),
                    source_label=shorten_topic(t),
                    target_label=shorten_module(sub),
                    extra={"wildcard": True, "module_name": sub, "topic_name": t},
                )
                lines.append(f"{tid} {edge_id}@-. wildcard .-> {module_to_id(sub)}")
            elif flags["filtered"]:
                filtered_edges += 1
                edge_id = edge_to_id(f"semantic_filtered::{t}::{sub}")
                edge_index[edge_id] = build_edge_payload(
                    edge_id,
                    relation_type="filtered",
                    source_type="topic",
                    source_key=t,
                    target_type="module",
                    target_key=sub,
                    label=f"{shorten_topic(t)} → {shorten_module(sub)}",
                    diagram_label="filter",
                    topics=[t],
                    subscribe_locations=_locations_for_module(te.get("subscribe_locations"), sub),
                    source_label=shorten_topic(t),
                    target_label=shorten_module(sub),
                    extra={"filtered": True, "module_name": sub, "topic_name": t},
                )
                lines.append(f"{tid} {edge_id}@-. filter .-> {module_to_id(sub)}")
            else:
                edge_id = edge_to_id(f"semantic_exact::{t}::{sub}")
                edge_index[edge_id] = build_edge_payload(
                    edge_id,
                    relation_type="exact",
                    source_type="topic",
                    source_key=t,
                    target_type="module",
                    target_key=sub,
                    label=f"{shorten_topic(t)} → {shorten_module(sub)}",
                    diagram_label="exact",
                    topics=[t],
                    subscribe_locations=_locations_for_module(te.get("subscribe_locations"), sub),
                    source_label=shorten_topic(t),
                    target_label=shorten_module(sub),
                    extra={"module_name": sub, "topic_name": t},
                )
                lines.append(f"{tid} {edge_id}@-->|exact| {module_to_id(sub)}")
    lines.extend(Classifier.build_mermaid_classdefs())
    groups: dict[str, list[str]] = defaultdict(list)
    for m in vis_modules:
        groups[_module_node_class(m, module_map.get(m) or {})].append(module_to_id(m))
    issue_ids = []
    for t in vis_topics:
        has_issue = bool(topic_map[t].get("runtime_issue_codes"))
        if has_issue:
            issue_ids.append(topic_to_id(t))
        groups[_topic_node_class(issue=has_issue)].append(topic_to_id(t))
    _append_class_assignments(lines, groups)
    exact_edges = sum(1 for ln in lines if "|exact|" in ln)
    bullets = [
        f"Exact semantic edges: {exact_edges}",
        f"Wildcard semantic edges: {wildcard_edges}",
        f"Filtered semantic edges: {filtered_edges}",
        f"Runtime issue topics highlighted: {len(issue_ids)}",
    ]
    return {
        "title": "Semantic Relations",
        "code": "\n".join(lines),
        "node_index": build_node_index(vis_topics, vis_modules),
        "edge_index": edge_index,
        "details_html": renderer.render_view_details("Semantic Relations", bullets),
    }


def build_state_diagram_view(
    graph_index: dict[str, Any],
    *,
    selected_topics: Iterable[str] | None = None,
    selected_modules: Iterable[str] | None = None,
    expanded_topics: Iterable[str] | None = None,
    expanded_modules: Iterable[str] | None = None,
    _renderer: TopicHtmlRenderer | None = None,
) -> dict[str, Any]:
    renderer = _renderer or _DETAILS_RENDERER
    state = resolve_visible_selection(
        graph_index,
        selected_topics=selected_topics,
        selected_modules=selected_modules,
        expanded_topics=expanded_topics,
        expanded_modules=expanded_modules,
    )
    topic_map = graph_index.get("topics") or {}
    vis_modules = sorted(state["visible_modules"])
    vis_topics = sorted(state["visible_topics"])
    lines = ["stateDiagram-v2", "    direction LR"]
    edge_index: dict[str, dict[str, Any]] = {}
    if not vis_topics and not vis_modules:
        lines.append('    state "No EDA data available" as empty')
        return {
            "title": "State diagrams",
            "code": "\n".join(lines),
            "node_index": {},
            "details_html": renderer.render_view_details(
                "State diagrams",
                ["EDA graph data was not available."],
            ),
        }
    for m in vis_modules:
        lines.append(f'    state "{_quote_label(shorten_module(m))}" as {module_to_id(m)}')
    for t in vis_topics:
        entry = topic_map.get(t) or {}
        label = entry.get("short_label") or t
        if entry.get("runtime_issue_codes"):
            label = f"⚠ {label}"
        lines.append(f'    state "{_quote_label(label)}" as {topic_to_id(t)}')
    publish_edges = 0
    subscribe_edges = 0
    for t in vis_topics:
        te = topic_map.get(t) or {}
        tid = topic_to_id(t)
        for pub in te.get("publishers", []):
            if pub in state["visible_modules"]:
                edge_id = edge_to_id(f"state_publish::{pub}::{t}")
                edge_index[edge_id] = build_edge_payload(
                    edge_id,
                    relation_type="publish",
                    source_type="module",
                    source_key=pub,
                    target_type="topic",
                    target_key=t,
                    label=f"{shorten_module(pub)} → {shorten_topic(t)}",
                    diagram_label="publish",
                    topics=[t],
                    publish_locations=_locations_for_module(te.get("publish_locations"), pub),
                    source_label=shorten_module(pub),
                    target_label=shorten_topic(t),
                    extra={"module_name": pub, "topic_name": t},
                )
                lines.append(f"    {module_to_id(pub)} --> {tid}: publish")
                publish_edges += 1
        for sub in te.get("subscribers", []):
            if sub not in state["visible_modules"]:
                continue
            flags = _relation_flags(te, sub)
            label = (
                "wildcard" if flags["wildcard"]
                else "filtered" if flags["filtered"]
                else "subscribe"
            )
            edge_id = edge_to_id(f"state_{label}::{t}::{sub}")
            edge_index[edge_id] = build_edge_payload(
                edge_id,
                relation_type=label,
                source_type="topic",
                source_key=t,
                target_type="module",
                target_key=sub,
                label=f"{shorten_topic(t)} → {shorten_module(sub)}",
                diagram_label=label,
                topics=[t],
                subscribe_locations=_locations_for_module(te.get("subscribe_locations"), sub),
                source_label=shorten_topic(t),
                target_label=shorten_module(sub),
                extra={"wildcard": flags["wildcard"], "filtered": flags["filtered"], "module_name": sub, "topic_name": t},
            )
            lines.append(f"    {tid} --> {module_to_id(sub)}: {label}")
            subscribe_edges += 1
    bullets = [
        f"Visible topics: {len(vis_topics)} · visible modules: {len(vis_modules)}",
        f"Publish transitions: {publish_edges}",
        f"Subscribe transitions: {subscribe_edges}",
        f"Issue topics in view: {sum(1 for t in vis_topics if topic_map.get(t, {}).get('runtime_issue_codes'))}",
    ]
    return {
        "title": "State diagrams",
        "code": "\n".join(lines),
        "node_index": build_node_index(vis_topics, vis_modules),
        "edge_index": edge_index,
        "details_html": renderer.render_view_details("State diagrams", bullets),
    }

def _choose_focus_module(
    graph_index: dict[str, Any],
    selected_modules: Iterable[str] | None = None,
) -> str | None:
    module_map = graph_index.get("modules") or {}
    selected = _sanitize(selected_modules, module_map)
    if selected:
        return sorted(selected)[0]
    ranked = sorted(
        module_map.values(),
        key=lambda e: (-int(e.get("impact_score", 0)), e.get("module", "")),
    )
    return ranked[0]["module"] if ranked else None


def build_module_impact_view(
    graph_index: dict[str, Any],
    *,
    focus_module: str | None = None,
    selected_modules: Iterable[str] | None = None,
    _renderer: TopicHtmlRenderer | None = None,
) -> dict[str, Any]:
    renderer = _renderer or _DETAILS_RENDERER
    module_map = graph_index.get("modules") or {}
    topic_map = graph_index.get("topics") or {}
    focus = focus_module or _choose_focus_module(graph_index, selected_modules)
    lines = ["flowchart LR"]
    edge_index: dict[str, dict[str, Any]] = {}
    if not focus or focus not in module_map:
        lines.append("empty[\"No module selected for impact analysis\"]")
        return {
            "title": "Impact Analysis",
            "code": "\n".join(lines),
            "node_index": {},
            "details_html": renderer.render_view_details(
                "Impact Analysis", ["Select at least one module to render impact analysis."]
            ),
        }
    me = module_map[focus]
    up_topics = me.get("subscribes", [])
    dn_topics = me.get("publishes", [])
    up_mods = me.get("upstream_modules", [])
    dn_mods = me.get("downstream_modules", [])
    mod_nodes = set(up_mods) | {focus} | set(dn_mods)
    topic_nodes = set(up_topics) | set(dn_topics)
    for m in sorted(mod_nodes):
        if m in module_map:
            lines.append(render_module_node(module_map[m]))
    for t in sorted(topic_nodes):
        if t in topic_map:
            lines.append(render_topic_node(topic_map[t]))
    for t in up_topics:
        if t not in topic_map:
            continue
        tid = topic_to_id(t)
        for pub in topic_map[t].get("publishers", []):
            if pub in mod_nodes and pub != focus:
                edge_id = edge_to_id(f"impact_upstream::{pub}::{t}")
                edge_index[edge_id] = build_edge_payload(
                    edge_id,
                    relation_type="upstream",
                    source_type="module",
                    source_key=pub,
                    target_type="topic",
                    target_key=t,
                    label=f"{shorten_module(pub)} → {shorten_topic(t)}",
                    diagram_label="upstream",
                    topics=[t],
                    publish_locations=_locations_for_module(topic_map[t].get("publish_locations"), pub),
                    source_label=shorten_module(pub),
                    target_label=shorten_topic(t),
                    extra={"module_name": pub, "topic_name": t, "focus_module": focus},
                )
                lines.append(f"{module_to_id(pub)} {edge_id}@-->|upstream| {tid}")
        consume_edge_id = edge_to_id(f"impact_consumes::{t}::{focus}")
        edge_index[consume_edge_id] = build_edge_payload(
            consume_edge_id,
            relation_type="consumes",
            source_type="topic",
            source_key=t,
            target_type="module",
            target_key=focus,
            label=f"{shorten_topic(t)} → {shorten_module(focus)}",
            diagram_label="consumes",
            topics=[t],
            subscribe_locations=_locations_for_module(topic_map[t].get("subscribe_locations"), focus),
            source_label=shorten_topic(t),
            target_label=shorten_module(focus),
            extra={"module_name": focus, "topic_name": t, "focus_module": focus},
        )
        lines.append(f"{tid} {consume_edge_id}@-->|consumes| {module_to_id(focus)}")
    for t in dn_topics:
        if t not in topic_map:
            continue
        tid = topic_to_id(t)
        publish_edge_id = edge_to_id(f"impact_publishes::{focus}::{t}")
        edge_index[publish_edge_id] = build_edge_payload(
            publish_edge_id,
            relation_type="publishes",
            source_type="module",
            source_key=focus,
            target_type="topic",
            target_key=t,
            label=f"{shorten_module(focus)} → {shorten_topic(t)}",
            diagram_label="publishes",
            topics=[t],
            publish_locations=_locations_for_module(topic_map[t].get("publish_locations"), focus),
            source_label=shorten_module(focus),
            target_label=shorten_topic(t),
            extra={"module_name": focus, "topic_name": t, "focus_module": focus},
        )
        lines.append(f"{module_to_id(focus)} {publish_edge_id}@-->|publishes| {tid}")
        for sub in topic_map[t].get("subscribers", []):
            if sub in mod_nodes and sub != focus:
                flags = _relation_flags(topic_map[t], sub)
                lbl = "affected*" if flags["wildcard"] else "affected?" if flags["filtered"] else "affected"
                affected_edge_id = edge_to_id(f"impact_affected::{t}::{sub}")
                edge_index[affected_edge_id] = build_edge_payload(
                    affected_edge_id,
                    relation_type="affected",
                    source_type="topic",
                    source_key=t,
                    target_type="module",
                    target_key=sub,
                    label=f"{shorten_topic(t)} → {shorten_module(sub)}",
                    diagram_label=lbl,
                    topics=[t],
                    subscribe_locations=_locations_for_module(topic_map[t].get("subscribe_locations"), sub),
                    source_label=shorten_topic(t),
                    target_label=shorten_module(sub),
                    extra={
                        "module_name": sub,
                        "topic_name": t,
                        "focus_module": focus,
                        "wildcard": flags["wildcard"],
                        "filtered": flags["filtered"],
                    },
                )
                lines.append(f"{tid} {affected_edge_id}@-->|{lbl}| {module_to_id(sub)}")
    lines.extend(Classifier.build_mermaid_classdefs())
    groups: dict[str, list[str]] = defaultdict(list)
    for module_name in sorted(mod_nodes):
        if module_name not in module_map:
            continue
        groups[
            _module_node_class(
                module_name,
                module_map[module_name],
                selected=module_name == focus,
            )
        ].append(module_to_id(module_name))
    for topic_name in topic_nodes:
        if topic_name not in topic_map:
            continue
        groups[
            _topic_node_class(issue=bool(topic_map[topic_name].get("runtime_issue_codes")))
        ].append(topic_to_id(topic_name))
    _append_class_assignments(lines, groups)
    issue_count = sum(
        1 for t in topic_nodes if t in topic_map and topic_map[t].get("runtime_issue_codes")
    )
    bullets = [
        f"Focus module: {focus}",
        f"Upstream modules/topics: {len(up_mods)} / {len(up_topics)}",
        f"Downstream modules/topics: {len(dn_mods)} / {len(dn_topics)}",
        f"Issue topics touching focus: {issue_count}",
    ]
    return {
        "title": f"Impact Analysis · {focus}",
        "code": "\n".join(lines),
        "node_index": build_node_index(topic_nodes, mod_nodes),
        "edge_index": edge_index,
        "details_html": renderer.render_view_details(f"Impact Analysis · {focus}", bullets),
    }


def build_full_system_sequence(graph_index: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Build a full system sequence diagram. Returns (code, node_index)."""
    topic_map = graph_index.get("topics") or {}
    participants: list[str] = []
    seen: set[str] = set()
    for entry in topic_map.values():
        for m in list(entry.get("publishers", [])) + list(entry.get("subscribers", [])):
            if m and m not in seen:
                seen.add(m)
                participants.append(m)
    lines = ["sequenceDiagram", "    autonumber"]
    for m in participants:
        lines.append(f'    participant {module_to_id(m)} as {format_sequence_label(shorten_module(m))}')
    for entry in topic_map.values():
        tname = entry.get("topic")
        if not tname:
            continue
        for pub in entry.get("publishers", []):
            for sub in entry.get("subscribers", []):
                if pub != sub:
                    lines.append(
                        f"    {module_to_id(pub)}->>{module_to_id(sub)}: {format_sequence_label(tname, max_lines=3)}"
                    )
    if len(lines) <= 2:
        lines.append("    Note over System: No EDA data found")
    node_index = {
        module_to_id(m): build_node_payload("module", m, label=shorten_module(m))
        for m in participants
    }
    return "\n".join(lines), node_index


def metadata_from_graph_index(graph_index: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for tname, te in (graph_index.get("topics") or {}).items():
        metadata[tname] = {
            "type": "topic",
            **te,
            "pub_count": te.get("publisher_count", len(te.get("publishers", []))),
            "sub_count": te.get("subscriber_count", len(te.get("subscribers", []))),
            "publishers_detail": te.get("publish_locations", []),
            "subscribers_detail": te.get("subscribe_locations", []),
            "handler_resolution": (te.get("runtime_entry") or {}).get("handler_resolution", {}),
        }
        for alias in te.get("aliases", []):
            metadata.setdefault(alias, metadata[tname])
    for mname, me in (graph_index.get("modules") or {}).items():
        metadata[mname] = {
            "type": "module",
            **me,
            "pub_count": me.get("publish_count", len(me.get("publishes", []))),
            "sub_count": me.get("subscribe_count", len(me.get("subscribes", []))),
        }
    return metadata


# ---------------------------------------------------------------------------
# TopicDiagramBuilder – convenience class wrapping the module-level functions
# ---------------------------------------------------------------------------

class TopicDiagramBuilder:
    """Builds Mermaid diagrams for the Topics pane.

    Wraps the module-level build_* functions with an optional custom renderer
    so callers can swap the details-panel HTML renderer without globals.
    """

    def __init__(self, renderer: TopicHtmlRenderer | None = None) -> None:
        self._renderer = renderer or _DETAILS_RENDERER

    def build_hierarchical(
        self,
        graph_index: dict[str, Any],
        *,
        selected_topics: Iterable[str] | None = None,
        selected_modules: Iterable[str] | None = None,
        expanded_topics: Iterable[str] | None = None,
        expanded_modules: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        return build_hierarchical_view(
            graph_index,
            selected_topics=selected_topics,
            selected_modules=selected_modules,
            expanded_topics=expanded_topics,
            expanded_modules=expanded_modules,
            _renderer=self._renderer,
        )

    def build_semantic(
        self,
        graph_index: dict[str, Any],
        *,
        selected_topics: Iterable[str] | None = None,
        selected_modules: Iterable[str] | None = None,
        expanded_topics: Iterable[str] | None = None,
        expanded_modules: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        return build_semantic_view(
            graph_index,
            selected_topics=selected_topics,
            selected_modules=selected_modules,
            expanded_topics=expanded_topics,
            expanded_modules=expanded_modules,
            _renderer=self._renderer,
        )

    def build_state(
        self,
        graph_index: dict[str, Any],
        *,
        selected_topics: Iterable[str] | None = None,
        selected_modules: Iterable[str] | None = None,
        expanded_topics: Iterable[str] | None = None,
        expanded_modules: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        return build_state_diagram_view(
            graph_index,
            selected_topics=selected_topics,
            selected_modules=selected_modules,
            expanded_topics=expanded_topics,
            expanded_modules=expanded_modules,
            _renderer=self._renderer,
        )

    def build_impact(
        self,
        graph_index: dict[str, Any],
        *,
        focus_module: str | None = None,
        selected_modules: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        return build_module_impact_view(
            graph_index,
            focus_module=focus_module,
            selected_modules=selected_modules,
            _renderer=self._renderer,
        )

    def build_full_system_sequence(
        self, graph_index: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        return build_full_system_sequence(graph_index)


__all__ = [
    # ID / label helpers (exported for mermaid_modules.py)
    "_node_uuid_id",
    "topic_to_id",
    "module_to_id",
    "shorten_module",
    "shorten_topic",
    "wrap_label_lines",
    "format_node_label",
    "format_sequence_label",
    "_quote_label",
    # Node rendering (exported for mermaid_modules.py)
    "render_topic_node",
    "render_module_node",
    "build_node_payload",
    "build_node_index",
    # Selection helpers (exported for mermaid_modules.py)
    "resolve_visible_selection",
    "_pick_default_topics",
    "_sanitize",
    "_relation_flags",
    "_choose_focus_module",
    # Topic-centric diagram builders
    "TopicDiagramBuilder",
    "build_hierarchical_view",
    "build_semantic_view",
    "build_state_diagram_view",
    "build_module_impact_view",
    "build_full_system_sequence",
    # Metadata
    "metadata_from_graph_index",
    # Details rendering (exported for details panel)
    "render_system_summary_details",
    "render_topic_details",
    "render_view_details",

]
