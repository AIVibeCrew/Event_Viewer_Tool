"""topics_graph/graph_builder.py – topic-centric graph index builder.

Consumes the outputs of TopicScanner + RuntimeLogAnalyzer and produces a
graph_index dict consumed by the Topics pane (ui_topics_widget.py).

No JSON files are read or written here.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

TOPIC_EXPR_PATTERN = re.compile(r"Topics\.[A-Za-z0-9_.]+")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _unique_list(values) -> list:
    seen: set = set()
    result = []
    for v in values:
        if v in seen:
            continue
        seen.add(v)
        result.append(v)
    return result


def _unique_dicts(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for v in values:
        try:
            key = json.dumps(v, ensure_ascii=False, sort_keys=True)
        except Exception:
            key = str(v)
        if key not in seen:
            seen.add(key)
            result.append(v)
    return result


def _shorten_module(module: str) -> str:
    parts = [p for p in module.split(".") if p]
    if len(parts) <= 3:
        return module
    return ".".join(parts[-3:])


def _shorten_topic(topic: str) -> str:
    text = str(topic).strip()
    if len(text) <= 56:
        return text
    return f"{text[:26]}…{text[-24:]}"


def _module_group(module: str) -> str:
    parts = [p for p in str(module).split(".") if p]
    if len(parts) >= 3:
        return ".".join(parts[:3])
    return ".".join(parts) if parts else "other"


def _topic_namespace(topic: str) -> str:
    parts = [p for p in str(topic).split(".") if p]
    if not parts:
        return "other"
    if parts[0] == "Topics":
        return ".".join(parts[:2]) if len(parts) >= 2 else parts[0]
    return ".".join(parts[:2]) if len(parts) >= 2 else parts[0]


def _topic_names_from_location(location: dict[str, Any]) -> list[str]:
    resolved = location.get("resolved_topic")
    if isinstance(resolved, str) and resolved.strip():
        return [resolved.strip()]
    candidates: list[str] = []
    for key in ("topic_expr", "topic"):
        value = location.get(key)
        if not isinstance(value, str):
            continue
        matches = TOPIC_EXPR_PATTERN.findall(value)
        if matches:
            candidates.extend(matches)
        else:
            cleaned = value.strip()
            if cleaned:
                candidates.append(cleaned)
    return _unique_list(candidates)


def _normalize_location(
    entry: Any, *, default_topic: str | None = None, default_role: str
) -> dict[str, Any]:
    if isinstance(entry, dict):
        location = {
            k: entry[k]
            for k in (
                "topic", "topic_expr", "resolved_topic", "module", "path", "line",
                "handler", "wildcard", "has_filter", "status", "source", "text",
            )
            if k in entry
        }
        if default_topic is not None and "topic" not in location:
            location["topic"] = default_topic
        location["role"] = default_role
        return location
    if isinstance(entry, str):
        return {"module": entry, "role": default_role, "topic": default_topic}
    return {"value": str(entry), "role": default_role, "topic": default_topic}


def _extract_publishers(topic_entry: dict[str, Any] | None) -> list[str]:
    publishers: list[str] = []
    for item in (topic_entry.get("publishers", []) if topic_entry else []):
        if isinstance(item, str):
            publishers.append(item)
        elif isinstance(item, dict):
            if isinstance(item.get("module"), str):
                publishers.append(item["module"])
            elif isinstance(item.get("path"), str):
                publishers.append(item["path"])
    return _unique_list(publishers)


# ---------------------------------------------------------------------------
# TopicGraphBuilder
# ---------------------------------------------------------------------------

class TopicGraphBuilder:
    """Builds a topic-centric graph_index for the Topics pane.

    Input comes from TopicScanner + RuntimeLogAnalyzer outputs (raw scan data).
    """

    def build(
        self,
        module_mapping: dict[str, Any],
        topic_index: dict[str, Any],
        resolved_topic_index: dict[str, Any],
        runtime_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build and return a topic-focused graph_index dict.

        Parameters
        ----------
        module_mapping:
            TopicScanner.scan()[0]
        topic_index:
            TopicScanner.scan()[1]
        resolved_topic_index:
            TopicScanner.scan()[2]
        runtime_report:
            Optional RuntimeLogAnalyzer.build_report() result.
        """
        ctx_topics: dict[str, Any] = resolved_topic_index or topic_index or {}

        runtime_map: dict[str, Any] = {}
        for _rt_item in (runtime_report or {}).get("topics") or []:
            if isinstance(_rt_item, dict):
                _rt_key = _rt_item.get("topic")
                if isinstance(_rt_key, str) and _rt_key:
                    runtime_map[_rt_key] = _rt_item

        modules: dict[str, dict[str, Any]] = {}
        topics: dict[str, dict[str, Any]] = {}
        publish_edges: list[dict[str, Any]] = []
        subscribe_edges: list[dict[str, Any]] = []

        def ensure_module(name: str) -> dict[str, Any]:
            entry = modules.get(name)
            if entry is None:
                entry = {
                    "module": name,
                    "short_label": _shorten_module(name),
                    "path": None,
                    "publishes": [],
                    "subscribes": [],
                    "publish_locations": [],
                    "subscribe_locations": [],
                    "upstream_modules": [],
                    "upstream_topics": [],
                    "downstream_modules": [],
                    "downstream_topics": [],
                    "impact_score": 0,
                    "group": _module_group(name),
                    "runtime_issue_codes": [],
                }
                modules[name] = entry
            return entry

        def ensure_topic(name: str) -> dict[str, Any]:
            entry = topics.get(name)
            if entry is None:
                entry = {
                    "topic": name,
                    "short_label": _shorten_topic(name),
                    "aliases": [],
                    "publishers": [],
                    "subscribers": [],
                    "publish_locations": [],
                    "subscribe_locations": [],
                    "runtime_entry": None,
                    "runtime_issue_codes": [],
                    "runtime_issue_count": 0,
                    "wildcard_subscriber_count": 0,
                    "filtered_subscriber_count": 0,
                    "namespace": _topic_namespace(name),
                }
                topics[name] = entry
            return entry

        def add_alias(topic_name: str, alias: str | None) -> None:
            if alias:
                ensure_topic(topic_name)["aliases"].append(alias)

        def add_publish_edge(
            module_name: str, topic_name: str, location: dict[str, Any]
        ) -> None:
            m = ensure_module(module_name)
            t = ensure_topic(topic_name)
            if location.get("path") and not m.get("path"):
                m["path"] = location["path"]
            m["publishes"].append(topic_name)
            m["publish_locations"].append(location)
            t["publishers"].append(module_name)
            t["publish_locations"].append(location)
            publish_edges.append({"module": module_name, "topic": topic_name})

        def add_subscribe_edge(
            module_name: str, topic_name: str, location: dict[str, Any]
        ) -> None:
            m = ensure_module(module_name)
            t = ensure_topic(topic_name)
            if location.get("path") and not m.get("path"):
                m["path"] = location["path"]
            m["subscribes"].append(topic_name)
            m["subscribe_locations"].append(location)
            t["subscribers"].append(module_name)
            t["subscribe_locations"].append(location)
            subscribe_edges.append(
                {
                    "topic": topic_name,
                    "module": module_name,
                    "wildcard": bool(location.get("wildcard")),
                    "has_filter": bool(location.get("has_filter")),
                }
            )

        # -- Ingest resolved topic index --
        for topic_name, info in ctx_topics.items():
            ensure_topic(topic_name)
            for alias in (info.get("topic_aliases") or info.get("resolved_topics") or []):
                add_alias(topic_name, alias)

        # -- Ingest module_mapping publish/subscribe locations --
        for module_name, module_info in module_mapping.items():
            if not isinstance(module_info, dict):
                continue
            m = ensure_module(module_name)
            m["path"] = module_info.get("path") or m.get("path")

            pub_locs = module_info.get("publish_locations") or []
            if not pub_locs:
                # Fallback 1: full-scan in-memory format uses publishes_resolved.
                # Fallback 2: v8 DB-loaded format has no locations but has 'publishes'.
                fallback_pub = (
                    module_info.get("publishes_resolved")
                    or module_info.get("publishes")
                    or []
                )
                pub_locs = [
                    {
                        "topic": t, "resolved_topic": t,
                        "module": module_name, "path": m.get("path"),
                    }
                    for t in fallback_pub
                ]
            for raw in pub_locs:
                loc = _normalize_location(raw, default_role="publisher")
                loc["module"] = module_name
                if m.get("path") and not loc.get("path"):
                    loc["path"] = m["path"]
                for topic_name in _topic_names_from_location(loc):
                    ll = dict(loc)
                    ll["resolved_topic"] = topic_name
                    add_alias(topic_name, ll.get("topic"))
                    add_alias(topic_name, ll.get("topic_expr"))
                    add_publish_edge(module_name, topic_name, ll)

            sub_locs = module_info.get("subscribe_locations") or []
            if not sub_locs:
                # Fallback 1: full-scan in-memory format uses subscribes_resolved.
                # Fallback 2: v8 DB-loaded format has no locations but has 'subscribes'.
                fallback_sub = (
                    module_info.get("subscribes_resolved")
                    or module_info.get("subscribes")
                    or []
                )
                sub_locs = [
                    {
                        "topic": t, "resolved_topic": t,
                        "module": module_name, "path": m.get("path"),
                    }
                    for t in fallback_sub
                ]
            for raw in sub_locs:
                loc = _normalize_location(raw, default_role="subscriber")
                loc["module"] = module_name
                if m.get("path") and not loc.get("path"):
                    loc["path"] = m["path"]
                for topic_name in _topic_names_from_location(loc):
                    ll = dict(loc)
                    ll["resolved_topic"] = topic_name
                    add_alias(topic_name, ll.get("topic"))
                    add_alias(topic_name, ll.get("topic_expr"))
                    add_subscribe_edge(module_name, topic_name, ll)

        # -- Overlay runtime report --
        for topic_name, runtime_entry in runtime_map.items():
            t = ensure_topic(topic_name)
            t["runtime_entry"] = runtime_entry
            issues = runtime_entry.get("issues") or []
            t["runtime_issue_codes"] = _unique_list(
                i.get("code") for i in issues if isinstance(i, dict) and i.get("code")
            )
            t["runtime_issue_count"] = sum(
                int(i.get("count", 0)) for i in issues if isinstance(i, dict)
            )

            for publisher in _extract_publishers(runtime_entry):
                m = ensure_module(publisher)
                loc = {
                    "module": publisher,
                    "topic": topic_name,
                    "resolved_topic": topic_name,
                    "role": "publisher",
                }
                if topic_name not in m["publishes"]:
                    add_publish_edge(publisher, topic_name, loc)

            raw_subs = runtime_entry.get("subscribers") or {}
            runtime_subs: list[Any] = []
            if isinstance(raw_subs, dict):
                runtime_subs.extend(raw_subs.get("exact") or [])
                runtime_subs.extend(raw_subs.get("wildcard") or [])
            else:
                runtime_subs.extend(raw_subs)
            for subscriber in runtime_subs:
                loc = _normalize_location(
                    subscriber, default_topic=topic_name, default_role="subscriber"
                )
                module_name = loc.get("module")
                if not module_name:
                    continue
                loc["resolved_topic"] = topic_name
                if topic_name not in ensure_module(module_name)["subscribes"]:
                    add_subscribe_edge(module_name, topic_name, loc)

        # -- Finalise topic entries --
        topic_to_publishers_final: dict[str, set[str]] = defaultdict(set)
        topic_to_subscribers_final: dict[str, set[str]] = defaultdict(set)
        for edge in publish_edges:
            topic_to_publishers_final[edge["topic"]].add(edge["module"])
        for edge in subscribe_edges:
            topic_to_subscribers_final[edge["topic"]].add(edge["module"])

        for topic_name, t in topics.items():
            t["aliases"] = sorted({a for a in t["aliases"] if a and a != topic_name})
            t["publishers"] = sorted(set(t["publishers"]))
            t["subscribers"] = sorted(set(t["subscribers"]))
            t["publish_locations"] = _unique_dicts(t["publish_locations"])
            t["subscribe_locations"] = _unique_dicts(t["subscribe_locations"])
            t["wildcard_subscriber_count"] = sum(
                1 for ll in t["subscribe_locations"] if ll.get("wildcard") is True
            )
            t["filtered_subscriber_count"] = sum(
                1 for ll in t["subscribe_locations"] if ll.get("has_filter") is True
            )
            t["publisher_count"] = len(t["publishers"])
            t["subscriber_count"] = len(t["subscribers"])

        # -- Finalise basic module entries (path + pub/sub lists only) --
        for module_name, m in modules.items():
            m["publishes"] = sorted(set(m["publishes"]))
            m["subscribes"] = sorted(set(m["subscribes"]))
            m["publish_locations"] = _unique_dicts(m["publish_locations"])
            m["subscribe_locations"] = _unique_dicts(m["subscribe_locations"])
            m["upstream_topics"] = list(m["subscribes"])
            m["downstream_topics"] = list(m["publishes"])
            up_mods: list[str] = []
            for tn in m["subscribes"]:
                up_mods.extend(
                    sorted(topic_to_publishers_final.get(tn, set()) - {module_name})
                )
            dn_mods: list[str] = []
            for tn in m["publishes"]:
                dn_mods.extend(
                    sorted(topic_to_subscribers_final.get(tn, set()) - {module_name})
                )
            m["upstream_modules"] = _unique_list(up_mods)
            m["downstream_modules"] = _unique_list(dn_mods)
            m["impact_score"] = (
                len(m["downstream_topics"])
                + len(m["downstream_modules"])
                + len(m["upstream_topics"])
                + len(m["upstream_modules"])
            )
            m["publish_count"] = len(m["publishes"])
            m["subscribe_count"] = len(m["subscribes"])

        # -- Summary --
        namespace_counts: dict[str, dict[str, int]] = defaultdict(
            lambda: {"topics": 0, "publishers": 0, "subscribers": 0}
        )
        for t in topics.values():
            b = namespace_counts[t["namespace"]]
            b["topics"] += 1
            b["publishers"] += t["publisher_count"]
            b["subscribers"] += t["subscriber_count"]

        ranked_topics = sorted(
            topics.values(),
            key=lambda e: (
                -int(e.get("runtime_issue_count", 0)),
                -(int(e.get("publisher_count", 0)) + int(e.get("subscriber_count", 0))),
                e.get("topic", ""),
            ),
        )
        hint_topics = [e["topic"] for e in ranked_topics[:4]]

        return {
            "modules": modules,
            "topics": topics,
            "edges": {
                "publish": publish_edges,
                "subscribe": subscribe_edges,
            },
            "summary": {
                "module_count": len(modules),
                "topic_count": len(topics),
                "runtime_topic_count": len(runtime_map),
                "issue_topic_count": sum(
                    1 for t in topics.values() if t.get("runtime_issue_codes")
                ),
                "selection_hint_topics": hint_topics,
                "selection_hint_modules": [],
                "topic_namespaces": [
                    {"name": name, **counts}
                    for name, counts in sorted(
                        namespace_counts.items(),
                        key=lambda kv: (-kv[1]["topics"], kv[0]),
                    )
                ],
            },
        }


__all__ = ["TopicGraphBuilder"]
