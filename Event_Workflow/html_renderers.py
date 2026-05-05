# tools/user_interface_tool/Event_Workflow/html_renderers.py
"""html_renderers.py – HTML renderers for topic details and system summary panels.
Depends on HtmlAdapter for core HTML escaping and location rendering.
"""
from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Any, Mapping, Iterable
from .module_graph.html_templates import interactive_mermaid_html_module, build_static_mermaid_html_module
from .topics_graph.html_templates import interactive_mermaid_html_topic , build_static_mermaid_html_topic
from .module_graph.module_grouper import DisplayUnit
from .settings_widget.setting.cach_helper import Classifier

COMPACT_SPACING = {
    "flow_node_spacing": 18,
    "flow_rank_spacing": 24,
    "seq_actor_margin": 26,
    "seq_message_margin": 14,
    "seq_note_margin": 10,
}

PANEL_STYLE = "font-family:Segoe UI,Arial,sans-serif;color:#d4d4d4;background:#1e1e1e;padding:10px;"
MUTED = "margin-top:8px;color:#a0a0a0"
BASE_STYLE = (
        "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}"
        "h3,h4{margin:0 0 6px 0;} .section{margin-top:10px;} .muted{color:#a0a0a0;font-size:12px;}"
        "ul.locs{margin:4px 0 0 16px;padding:0;} ul.locs li{margin:5px 0;}"
        "a{color:#7cdcff;text-decoration:none;} a:hover{text-decoration:underline;}"
        "pre{background:#252526;padding:7px;border-radius:5px;white-space:pre-wrap;word-break:break-word;font-size:12px;}"
    )

TOPIC_GRAPH = "topics_graph"
MODULE_GRAPH = "module_graph"
_BUILDER_MAP = {
    MODULE_GRAPH: (interactive_mermaid_html_module, build_static_mermaid_html_module),
    TOPIC_GRAPH: (interactive_mermaid_html_topic, build_static_mermaid_html_topic),
}
TOPIC_EXPR_PATTERN = re.compile(r"Topics\.[A-Za-z0-9_.]+")

def _normalize_diagram_family(diagram_family: str | None) -> str:
    """Normalize and validate the Mermaid template family selector.

    ``None`` falls back to the topics graph templates. Any non-empty value must
    match one of the known graph families or a ``ValueError`` is raised.
    """

    if diagram_family is None:
        return TOPIC_GRAPH
    family = str(diagram_family).strip()
    if not family:
        raise ValueError("diagram_family must be 'topics_graph' or 'module_graph'")
    if family not in (TOPIC_GRAPH, MODULE_GRAPH):
        raise ValueError(f"Unsupported diagram_family: {diagram_family!r}")
    return family

class HtmlAdapter:
    """Base HTML adapter: escaping, location anchors, and Mermaid HTML pages."""

    _ESCAPE_TABLE = str.maketrans(
        {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;"}
    )
    def __init__(
        self,
        *,
        compact_spacing: Mapping[str, int] | None = None,
        diagram_family: str = "topics_graph",
    ) -> None:
        self._spacing = dict(compact_spacing or COMPACT_SPACING)
        self._diagram_family = _normalize_diagram_family(diagram_family)
        self._interactive_builder, self._static_builder = _BUILDER_MAP[self._diagram_family]

    # ------------------------------------------------------------------
    # Escaping
    # ------------------------------------------------------------------

    @classmethod
    def escape(cls, value: Any) -> str:
        text = "" if value is None else str(value)
        return text.translate(cls._ESCAPE_TABLE)

    def plain_text_to_html(self, value: Any, *, inline: bool = False) -> str:
        text = self.escape(value).replace("\n", "<br/>")
        if inline:
            return text
        return f"<p>{text}</p>"

    @staticmethod
    def extract_entity_name(data: Any) -> str:
        """Return the best available entity display key from a bridge payload.

        Priority order is: ``entity_key`` → ``topic_name`` → ``module_name`` →
        ``name`` → ``label``.
        """
        if not isinstance(data, Mapping):
            return str(data).strip()
        if data.get("entity_type") == "edge":
            return str(
                data.get("relation_text")
                or data.get("name")
                or data.get("edge_label")
                or data.get("label")
                or data.get("entity_key")
                or ""
            ).strip()
        return str(
            data.get("entity_key")
            or data.get("topic_name")
            or data.get("module_name")
            or data.get("name")
            or data.get("label")
            or ""
        ).strip()

    @staticmethod
    def strip_inline_paragraphs(value: str) -> str:
        text = value.strip()
        text = re.sub(r"^<p>", "", text)
        text = re.sub(r"</p>$", "", text)
        return text

    # ------------------------------------------------------------------
    # Location anchors
    # ------------------------------------------------------------------

    def _location_anchor(self, location: Mapping[str, Any]) -> str:
        from urllib.parse import quote
        path = location.get("path")
        line = location.get("line")
        label = Path(path).name if path else location.get("module", "unknown")
        if line:
            label = f"{label}:{line}"
        if not path:
            return self.plain_text_to_html(label, inline=True)
        params = [f"path={quote(str(path), safe='/:')}"]
        if line is not None:
            params.append(f"line={line}")
        return f'<a href="editorlink://open?{"&".join(params)}">{self.plain_text_to_html(label, inline=True)}</a>'

    def render_locations(self, title: str, locations: list[Mapping[str, Any]] | None, empty: str = "None.") -> str:
        if not locations:
            return (
                f'<div class="section"><h4>{self.plain_text_to_html(title, inline=True)}</h4>'
                f'<div class="muted">{self.plain_text_to_html(empty, inline=True)}</div></div>'
            )
        items: list[str] = []
        for loc in locations:
            anchor = self._location_anchor(loc)
            bits = []
            for key in ("module", "handler", "topic", "resolved_topic", "status"):
                if loc.get(key):
                    bits.append(
                        f"{self.plain_text_to_html(key, inline=True)}: "
                        f"{self.plain_text_to_html(loc.get(key), inline=True)}"
                    )
            if loc.get("wildcard") is True:
                bits.append("wildcard")
            if loc.get("has_filter") is True:
                bits.append("filtered")
            extra = f'<div class="muted">{" · ".join(bits)}</div>' if bits else ""
            items.append(f"<li>{anchor}{extra}</li>")
        return (
            f'<div class="section"><h4>{self.plain_text_to_html(title, inline=True)}</h4>'
            f'<ul class="locs">{"".join(items)}</ul></div>'
        )

    # ------------------------------------------------------------------
    # Metadata panel
    # ------------------------------------------------------------------



    def render_metadata_html(self, data: Mapping[str, Any], meta: Mapping[str, Any] | None) -> str:
        if data.get("entity_type") == "view" and not meta:
            path = data.get("path") or ""
            label = data.get("label") or data.get("entity_key") or "View"
            return (
                "<!doctype html><html><head><meta charset='utf-8'></head>"
                "<body style='font-family:Segoe UI,Arial,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;'>"
                f"<h3 style='margin-top:0'>{self.plain_text_to_html(label, inline=True)}</h3>"
                "<div class='muted' style='color:#a0a0a0'>Inferred companion view file</div>"
                f"<pre style='background:#252526;padding:8px;border-radius:6px'>{self.plain_text_to_html(path, inline=True)}</pre>"
                "</body></html>"
            )
        if data.get("entity_type") == "edge":
            relation_type = (
                data.get("relation_type")
                or data.get("edge_kind")
                or data.get("kind")
                or "edge"
            )
            relation_text = (
                data.get("relation_text")
                or data.get("name")
                or data.get("label")
                or data.get("entity_key")
                or "Edge"
            )
            source_label = (
                data.get("source_label")
                or data.get("source_module")
                or data.get("source_topic")
                or data.get("source_key")
                or "-"
            )
            target_label = (
                data.get("target_label")
                or data.get("target_module")
                or data.get("target_topic")
                or data.get("target_key")
                or "-"
            )
            topics = [str(topic).strip() for topic in (data.get("topics") or []) if str(topic).strip()]
            flags: list[str] = []
            if data.get("wildcard") is True:
                flags.append("wildcard")
            if data.get("filtered") is True or data.get("has_filter") is True:
                flags.append("filtered")

            parts = [
                f"<!doctype html><html><head><meta charset='utf-8'><style>{BASE_STYLE}</style></head><body>",
                f"<h3>{self.plain_text_to_html(relation_text, inline=True)}</h3>",
                f"<div class='muted'>type: {self.plain_text_to_html(relation_type, inline=True)} · "
                f"topics: {self.plain_text_to_html(len(topics), inline=True)}</div>",
                f"<div class='section'><h4>Relation</h4>"
                f"<pre>{self.plain_text_to_html(data.get('relation_text') or relation_text, inline=True)}</pre></div>",
                f"<div class='section'><h4>Source / Target</h4>"
                f"<div>Source: <b>{self.plain_text_to_html(source_label, inline=True)}</b></div>"
                f"<div>Target: <b>{self.plain_text_to_html(target_label, inline=True)}</b></div>"
                f"<div class='muted'>Topics: {self.plain_text_to_html(', '.join(topics) if topics else '-', inline=True)}"
                f"{(' · ' + self.plain_text_to_html(' / '.join(flags), inline=True)) if flags else ''}</div></div>",
            ]
            publish_locations = list(data.get("publish_locations") or [])
            subscribe_locations = list(data.get("subscribe_locations") or [])
            if publish_locations:
                parts.append(self.render_locations("Publish Locations", publish_locations, "None."))
            if subscribe_locations:
                parts.append(self.render_locations("Subscribe Locations", subscribe_locations, "None."))
            if not publish_locations and not subscribe_locations:
                parts.append("<div class='muted'>No location metadata available.</div>")
            parts.append("</body></html>")
            return "\n".join(parts)
        title = (
            meta.get("topic") if meta and meta.get("type") == "topic"
            else meta.get("module") if meta and meta.get("type") == "module"
            else data.get("name")
            or data.get("topic_name")
            or data.get("module_name")
            or data.get("entity_key")
            or "Node"
        )
        parts = [
            f"<!doctype html><html><head><meta charset='utf-8'><style>{BASE_STYLE}</style></head><body>",
            f"<h3>{self.plain_text_to_html(title, inline=True)}</h3>",
        ]
        if meta:
            pub = meta.get("pub_count", meta.get("publisher_count", "-"))
            sub = meta.get("sub_count", meta.get("subscriber_count", "-"))
            raw_type = str(meta.get("type") or "?")
            classify_info = Classifier.classify_entity(raw_type, title=title, meta=meta)
            display_type = classify_info.get("display_type", raw_type)
            parts.append(
                f"<div class='muted'>type: {self.plain_text_to_html(display_type, inline=True)} · "
                f"pub: {self.plain_text_to_html(pub, inline=True)} · sub: {self.plain_text_to_html(sub, inline=True)}</div>"
            )
            if meta.get("type") == "topic":
                issues = meta.get("runtime_issue_codes") or []
                if issues:
                    payload = json.dumps(issues, ensure_ascii=False, indent=2)
                    parts.append(
                        f"<div class='section'><h4>⚠ Runtime Issues</h4><pre>{self.plain_text_to_html(payload, inline=True)}</pre></div>"
                    )
                parts.append(self.render_locations("Publishers", meta.get("publishers_detail", []), "No publishers."))
                parts.append(self.render_locations("Subscribers", meta.get("subscribers_detail", []), "No subscribers."))
            elif meta.get("type") == "module":
                parts.append(self.render_locations("Publish Locations", meta.get("publish_locations", []), "None."))
                parts.append(self.render_locations("Subscribe Locations", meta.get("subscribe_locations", []), "None."))
                impact = {
                    "publishes": meta.get("publishes", []),
                    "subscribes": meta.get("subscribes", []),
                    "upstream_modules": meta.get("upstream_modules", []),
                    "downstream_modules": meta.get("downstream_modules", []),
                    "impact_score": meta.get("impact_score"),
                }
                payload = json.dumps(impact, ensure_ascii=False, indent=2)
                parts.append(f"<div class='section'><h4>Impact</h4><pre>{self.plain_text_to_html(payload, inline=True)}</pre></div>")
        else:
            payload = json.dumps(dict(data), ensure_ascii=False, indent=2)
            parts.append(f"<div class='section'><h4>Node Payload</h4><pre>{self.plain_text_to_html(payload, inline=True)}</pre></div>")
            parts.append("<div class='muted'>No metadata available.</div>")
        parts.append("</body></html>")
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Interactive Mermaid HTML
    # ------------------------------------------------------------------

    def render_interactive_mermaid_html(
        self,
        code: str,
        *,
        node_index: Mapping[str, Mapping[str, str]] | None = None,
        edge_index: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> str:
        return self._interactive_builder(
            code,
            node_index=node_index or {},
            edge_index=edge_index or {},
            spacing=self._spacing,
        )

    # ------------------------------------------------------------------
    # Static Mermaid HTML
    # ------------------------------------------------------------------

    def render_static_mermaid_html(self, block_code: str, title: str) -> str:
        return self._static_builder(block_code, safe_title=self.escape(title))

BASE = HtmlAdapter()  # module-level singleton adapter with default settings

class TopicHtmlRenderer:
    """HTML renderers for topic-related and system-level side panels."""

    def __init__(self, adapter: HtmlAdapter | None = None) -> None:
        self._adapter = adapter or BASE

    # ------------------------------------------------------------------
    # Topic detail
    # ------------------------------------------------------------------

    def render_topic_details(self, topic_name: str, entry: Mapping[str, Any]) -> str:
        adapter = self._adapter
        issues = entry.get("runtime_issue_codes") or []
        publishers  = list(entry.get("publishers",  []))
        subscribers = list(entry.get("subscribers", []))
        consumes     = list(entry.get("consumes",        []))
        affected     = list(entry.get("affected",        []))
        upstream     = list(entry.get("upstream_modules",  []))
        downstream   = list(entry.get("downstream_modules", []))

        def _module_list(items: list[str], label: str) -> str:
            if not items:
                return ""
            li = "".join(
                f"<li>{adapter.plain_text_to_html(m, inline=True)}</li>"
                for m in sorted(set(items))
            )
            return (
                f"<div class='section'><h4>{label}</h4>"
                f"<ul style='margin:2px 0 0 14px;padding:0'>{li}</ul></div>"
            )

        css = (
            "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;"
            "background:#1e1e1e;color:#d4d4d4;margin:8px;}"
            "h3,h4{margin:0 0 4px 0;}.section{margin-top:10px;}"
            ".muted{color:#a0a0a0;font-size:12px;}"
            "ul{list-style:disc;}"
        )
        parts = [
            f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<style>{css}</style></head><body>",
            f"<h3 style='margin-top:0'>Topic: "
            f"{adapter.plain_text_to_html(topic_name, inline=True)}</h3>",
            f"<div>Publishers: <b>{len(publishers)}</b> · "
            f"Subscribers: <b>{len(subscribers)}</b></div>",
        ]
        if issues:
            parts.append(
                f"<div style='margin-top:6px;color:#ff8080'>Runtime Issues: "
                f"{adapter.plain_text_to_html(', '.join(str(c) for c in issues), inline=True)}"
                f"</div>"
            )
        parts.append(_module_list(publishers,  "📤 Publishers"))
        parts.append(_module_list(subscribers, "📥 Subscribers"))
        parts.append(_module_list(consumes,    "🔗 Consumes"))
        parts.append(_module_list(affected,    "⚡ Affected"))
        parts.append(_module_list(upstream,    "⬆ Upstream Modules"))
        parts.append(_module_list(downstream,  "⬇ Downstream Modules"))

        unique_publishers = sorted({m for m in publishers if m})
        unique_subscribers = sorted({m for m in subscribers if m})
        if unique_publishers and unique_subscribers:
            relation_rows: list[str] = []
            subscriber_text = ", ".join(unique_subscribers)
            for publisher in unique_publishers:
                relation_rows.append(
                    f"<li>{adapter.plain_text_to_html(publisher, inline=True)} → "
                    f"<b>{adapter.plain_text_to_html(topic_name, inline=True)}</b> → "
                    f"{adapter.plain_text_to_html(subscriber_text, inline=True)}</li>"
                )
            parts.append(
                f"<div class='section'><h4>🔗 Publisher / Subscriber Relation</h4>"
                f"<ul style='margin:2px 0 0 14px;padding:0'>{''.join(relation_rows)}</ul>"
                f"<div class='muted'>각 publisher는 이 topic을 통해 subscriber들과 연결됩니다.</div></div>"
            )

        # Location links
        pub_locs = list(entry.get("publish_locations", []))
        sub_locs = list(entry.get("subscribe_locations", []))
        parts.append(adapter.render_locations("📍 Publish Locations",   pub_locs, "None."))
        parts.append(adapter.render_locations("📍 Subscribe Locations", sub_locs, "None."))

        parts.append(
            f"<div class='muted'>모듈 우클릭 → [표시 확장]으로 1-hop 연결을 추가할 수 있습니다.</div>"
        )
        parts.append("</body></html>")
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # System summary panel
    # ------------------------------------------------------------------

    def render_system_summary_details(self, summary: Mapping[str, Any]) -> str:
        adapter = self._adapter
        module_count = adapter.plain_text_to_html(summary.get("module_count", "-"), inline=True)
        topic_count = adapter.plain_text_to_html(summary.get("topic_count", "-"), inline=True)
        runtime_count = adapter.plain_text_to_html(summary.get("runtime_topic_count", "-"), inline=True)
        return (
            f"<div style='{PANEL_STYLE}'>"
            f"<h3 style='margin-top:0'>🌟 Full System Sequence Diagram</h3>"
            f"<div>modules: <b>{module_count}</b> · topics: <b>{topic_count}</b> · runtime topics: <b>{runtime_count}</b></div>"
            f"<div style='{MUTED}'>마우스 휠만 확대/축소를 지원합니다. "
            "노드 우클릭으로 Context Menu를 열 수 있고, "
            "선 레이블은 드래그로 위치를 조정할 수 있습니다.</div>"
            "</div>"
        )

    # ------------------------------------------------------------------
    # Generic bulleted view panel
    # ------------------------------------------------------------------

    def render_view_details(self, title: str, bullets: list[str]) -> str:
        adapter = self._adapter
        items = "".join(f"<li>{adapter.plain_text_to_html(b, inline=True)}</li>" for b in bullets)
        return (
            f"<div style='{PANEL_STYLE}'>"
            f"<h3 style='margin-top:0'>{adapter.plain_text_to_html(title, inline=True)}</h3>"
            f"<ul>{items}</ul>"
            f"<div style='{MUTED}'>"
            "노드를 클릭하면 메타데이터를 보고, 우클릭 후 [표시 확장]으로 1-hop 연결을 확장할 수 있습니다."
            "</div></div>"
        )

class ModuleHtmlRenderer:
    """HTML renderers for module-related and display-unit side panels."""

    def __init__(self, adapter: HtmlAdapter | None = None) -> None:
        self._adapter = adapter or BASE

    # ------------------------------------------------------------------
    # DisplayUnit detail panel
    # ------------------------------------------------------------------

    def render_display_unit_detail(
        self,
        unit: DisplayUnit,
        module_map: dict[str, Any],
    ) -> str:
        """Render the detail panel for a DisplayUnit (may contain multiple modules)."""
        adapter = self._adapter
        anchor_entry = module_map.get(unit.anchor_module) or {}
        pub, sub = unit.pub_sub_counts(module_map)
        role_info = Classifier.classify_role_info(unit.role, entity_type="module")
        role_color = role_info.get("color", "#333")
        role_label = role_info.get("label", unit.role)

        parts = [
            "<!doctype html><html><head><meta charset='utf-8'><style>",
            "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}",
            "h3,h4{margin:0 0 6px 0;} .section{margin-top:10px;} .muted{color:#a0a0a0;font-size:12px;}",
            ".badge{display:inline-block;padding:1px 7px;border-radius:4px;font-size:11px;font-weight:bold;color:#fff;}",
            ".member{padding:4px 8px;margin:2px 0;border-radius:4px;background:#252526;font-size:12px;}",
            ".member.anchor{border-left:3px solid #7856ff;}",
            ".member.model{border-left:3px solid #b55466;opacity:0.85;}",
            ".member.topic{border-left:3px solid #5a8c60;opacity:0.85;}",
            ".member.event{border-left:3px solid #7d7d7d;opacity:0.85;}",
            ".member.view{border-left:3px solid #888;opacity:0.85;}",
            ".member.service{border-left:3px solid #5a9e6a;opacity:0.85;}",
            "ul.locs{margin:4px 0 0 16px;padding:0;} ul.locs li{margin:5px 0;}",
            "a{color:#7cdcff;text-decoration:none;} a:hover{text-decoration:underline;}",
            "pre{background:#252526;padding:7px;border-radius:5px;white-space:pre-wrap;word-break:break-word;font-size:12px;}",
            # Two-column grid for impact section
            ".impact-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px;}",
            ".impact-col{background:#252526;padding:6px 8px;border-radius:4px;}",
            ".impact-col h5{margin:0 0 4px 0;font-size:12px;color:#9cdcfe;}",
            ".impact-col ul{margin:0 0 0 14px;padding:0;font-size:11px;}",
            ".impact-col li{margin:2px 0;}",
            "</style></head><body>",
        ]

        # Header
        role_badge = (
            f"<span class='badge' style='background:{role_color}'>{adapter.escape(role_label)}</span>"
        )
        parts.append(
            f"<h3 style='margin-top:0'>"
            f"{role_badge} &nbsp;"
            f"{adapter.plain_text_to_html(unit.anchor_module, inline=True)}"
            f"</h3>"
        )
        parts.append(
            f"<div class='muted'>total pub: {pub} · sub: {sub} · "
            f"grouped modules: {len(unit.members)}</div>"
        )

        # Member list
        parts.append("<div class='section'><h4>Grouped Modules</h4>")
        for m in unit.members:
            me = module_map.get(m) or {}
            classify_info = Classifier.classify_entity("module", title=m, meta=me)
            mrole = classify_info.get("display_type", me.get("role", "Other"))
            css_class = (
                "anchor" if m == unit.anchor_module
                else str(classify_info.get("detail_css_class") or "")
            )
            mp = me.get("publish_count", len(me.get("publishes", [])))
            ms = me.get("subscribe_count", len(me.get("subscribes", [])))
            parts.append(
                f"<div class='member {css_class}'>"
                f"{adapter.plain_text_to_html(m, inline=True)}"
                f"<span class='muted' style='margin-left:8px'>[{mrole}] P{mp}/S{ms}</span>"
                f"</div>"
            )
        parts.append("</div>")

        # Runtime issues (aggregated across members)
        all_issues: list[str] = []
        for m in unit.members:
            me = module_map.get(m) or {}
            all_issues.extend(me.get("runtime_issue_codes") or [])
        seen: set[str] = set()
        unique_issues = [i for i in all_issues if not (i in seen or seen.add(i))]
        if unique_issues:
            payload = json.dumps(unique_issues, ensure_ascii=False, indent=2)
            parts.append(
                f"<div class='section'><h4>⚠ Runtime Issues</h4>"
                f"<pre>{adapter.plain_text_to_html(payload, inline=True)}</pre></div>"
            )

        # Anchor Impact – compact 2-column grid layout
        def _list_col(title: str, items: list) -> str:
            if not items:
                lis = "<li style='color:#a0a0a0'>—</li>"
            else:
                lis = "".join(
                    f"<li>{adapter.plain_text_to_html(str(x), inline=True)}</li>"
                    for x in items
                )
            return (
                f"<div class='impact-col'>"
                f"<h5>{adapter.escape(title)}</h5>"
                f"<ul>{lis}</ul></div>"
            )

        publishes        = anchor_entry.get("publishes", [])
        subscribes       = anchor_entry.get("subscribes", [])
        consumes_list    = anchor_entry.get("consumes", [])
        affected_list    = anchor_entry.get("affected", [])
        upstream_list    = anchor_entry.get("upstream_modules", [])
        downstream_list  = anchor_entry.get("downstream_modules", [])
        impact_score     = anchor_entry.get("impact_score")

        score_text = f" · impact score: {impact_score}" if impact_score is not None else ""
        parts.append(
            f"<div class='section'>"
            f"<h4>Anchor Impact"
            f" <span class='muted' style='font-weight:normal;font-size:11px'>"
            f"({adapter.escape(unit.anchor_module)}{score_text})</span></h4>"
            f"<div class='impact-grid'>"
            + _list_col("📤 Publishes",   publishes)
            + _list_col("📥 Subscribes",  subscribes)
            + _list_col("🔗 Consumes",    consumes_list)
            + _list_col("⚡ Affected",    affected_list)
            + _list_col("⬆ Upstream",    upstream_list)
            + _list_col("⬇ Downstream",  downstream_list)
            + "</div></div>"
        )

        # Location links (anchor only)
        pub_locs = anchor_entry.get("publish_locations") or []
        sub_locs = anchor_entry.get("subscribe_locations") or []
        parts.append(adapter.render_locations("📍 Publish Locations",   pub_locs, "None."))
        parts.append(adapter.render_locations("📍 Subscribe Locations", sub_locs, "None."))
        parts.append("</body></html>")
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Split detail: returns (main_html, impact_html) for dual-panel layout
    # ------------------------------------------------------------------

    def render_display_unit_detail_split(
        self,
        unit: DisplayUnit,
        module_map: dict[str, Any],
    ) -> tuple[str, str]:
        """Return (main_html, impact_html) for the 3:1 split detail panel.

        main_html – Header, Grouped Modules, Runtime Issues, Locations.
        impact_html – Anchor Impact grid (Publishes/Subscribes/…).
        """
        adapter = self._adapter
        anchor_entry = module_map.get(unit.anchor_module) or {}
        pub, sub = unit.pub_sub_counts(module_map)
        role_info = Classifier.classify_role_info(unit.role, entity_type="module")
        role_color = role_info.get("color", "#333")
        role_label = role_info.get("label", unit.role)

        _CSS_BASE = (
            "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}"
            "h3,h4{margin:0 0 6px 0;} .section{margin-top:10px;} .muted{color:#a0a0a0;font-size:12px;}"
            ".badge{display:inline-block;padding:1px 7px;border-radius:4px;font-size:11px;font-weight:bold;color:#fff;}"
            ".member{padding:4px 8px;margin:2px 0;border-radius:4px;background:#252526;font-size:12px;}"
            ".member.anchor{border-left:3px solid #7856ff;}"
            ".member.model{border-left:3px solid #b55466;opacity:0.85;}"
            ".member.topic{border-left:3px solid #5a8c60;opacity:0.85;}"
            ".member.event{border-left:3px solid #7d7d7d;opacity:0.85;}"
            ".member.view{border-left:3px solid #888;opacity:0.85;}"
            ".member.service{border-left:3px solid #5a9e6a;opacity:0.85;}"
            "ul.locs{margin:4px 0 0 16px;padding:0;} ul.locs li{margin:5px 0;}"
            "a{color:#7cdcff;text-decoration:none;} a:hover{text-decoration:underline;}"
            "pre{background:#252526;padding:7px;border-radius:5px;white-space:pre-wrap;word-break:break-word;font-size:12px;}"
        )
        _CSS_IMPACT = (
            "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}"
            "h3,h4,h5{margin:0 0 4px 0;} .muted{color:#a0a0a0;font-size:11px;}"
            ".impact-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px;}"
            ".impact-col{background:#252526;padding:6px 8px;border-radius:4px;}"
            ".impact-col h5{margin:0 0 4px 0;font-size:12px;color:#9cdcfe;}"
            ".impact-col ul{margin:0 0 0 14px;padding:0;font-size:11px;}"
            ".impact-col li{margin:2px 0;}"
        )

        role_badge = (
            f"<span class='badge' style='background:{role_color}'>{adapter.escape(role_label)}</span>"
        )

        # --- Main panel ---
        main_parts = [
            f"<!doctype html><html><head><meta charset='utf-8'><style>{_CSS_BASE}</style></head><body>",
            f"<h3 style='margin-top:0'>{role_badge} &nbsp;"
            f"{adapter.plain_text_to_html(unit.anchor_module, inline=True)}</h3>",
            f"<div class='muted'>total pub: {pub} · sub: {sub} · grouped modules: {len(unit.members)}</div>",
            "<div class='section'><h4>Grouped Modules</h4>",
        ]
        for m in unit.members:
            me = module_map.get(m) or {}
            classify_info = Classifier.classify_entity("module", title=m, meta=me)
            mrole = classify_info.get("display_type", me.get("role", "Other"))
            css_class = (
                "anchor" if m == unit.anchor_module
                else str(classify_info.get("detail_css_class") or "")
            )
            mp = me.get("publish_count", len(me.get("publishes", [])))
            ms = me.get("subscribe_count", len(me.get("subscribes", [])))
            main_parts.append(
                f"<div class='member {css_class}'>"
                f"{adapter.plain_text_to_html(m, inline=True)}"
                f"<span class='muted' style='margin-left:8px'>[{mrole}] P{mp}/S{ms}</span>"
                f"</div>"
            )
        main_parts.append("</div>")

        all_issues: list[str] = []
        for m in unit.members:
            me = module_map.get(m) or {}
            all_issues.extend(me.get("runtime_issue_codes") or [])
        seen: set[str] = set()
        unique_issues = [i for i in all_issues if not (i in seen or seen.add(i))]
        if unique_issues:
            payload = json.dumps(unique_issues, ensure_ascii=False, indent=2)
            main_parts.append(
                f"<div class='section'><h4>⚠ Runtime Issues</h4>"
                f"<pre>{adapter.plain_text_to_html(payload, inline=True)}</pre></div>"
            )

        pub_locs = anchor_entry.get("publish_locations") or []
        sub_locs = anchor_entry.get("subscribe_locations") or []
        main_parts.append(adapter.render_locations("📍 Publish Locations",   pub_locs, "None."))
        main_parts.append(adapter.render_locations("📍 Subscribe Locations", sub_locs, "None."))
        main_parts.append("</body></html>")
        main_html = "\n".join(main_parts)

        # --- Anchor Impact panel ---
        def _list_col(title: str, items: list) -> str:
            if not items:
                lis = "<li style='color:#a0a0a0'>—</li>"
            else:
                lis = "".join(
                    f"<li>{adapter.plain_text_to_html(str(x), inline=True)}</li>"
                    for x in items
                )
            return (
                f"<div class='impact-col'>"
                f"<h5>{adapter.escape(title)}</h5>"
                f"<ul>{lis}</ul></div>"
            )

        impact_score = anchor_entry.get("impact_score")
        score_text = f" · score: {impact_score}" if impact_score is not None else ""
        impact_html = "\n".join([
            f"<!doctype html><html><head><meta charset='utf-8'><style>{_CSS_IMPACT}</style></head><body>",
            f"<h4 style='margin-top:0'>Anchor Impact</h4>",
            f"<div class='muted'>{adapter.escape(unit.anchor_module)}{score_text}</div>",
            "<div class='impact-grid'>",
            _list_col("📤 Publishes",  anchor_entry.get("publishes", [])),
            _list_col("📥 Subscribes", anchor_entry.get("subscribes", [])),
            _list_col("🔗 Consumes",   anchor_entry.get("consumes", [])),
            _list_col("⚡ Affected",   anchor_entry.get("affected", [])),
            _list_col("⬆ Upstream",   anchor_entry.get("upstream_modules", [])),
            _list_col("⬇ Downstream", anchor_entry.get("downstream_modules", [])),
            "</div>",
            "</body></html>",
        ])

        return main_html, impact_html

    def render_module_detail_split(
        self, module_name: str, module_entry: dict[str, Any]
    ) -> tuple[str, str]:
        """Return (main_html, impact_html) for the 3:1 split panel (raw-module fallback)."""
        adapter = self._adapter
        classify_info = Classifier.classify_entity("module", title=module_name, meta=module_entry)
        display_type = classify_info.get("display_type", module_entry.get("type", "module"))
        pub_count = module_entry.get("publish_count", len(module_entry.get("publishes", [])))
        sub_count = module_entry.get("subscribe_count", len(module_entry.get("subscribes", [])))
        issues = module_entry.get("runtime_issue_codes") or []

        _CSS_BASE = (
            "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}"
            "h3,h4{margin:0 0 6px 0;} .section{margin-top:10px;} .muted{color:#a0a0a0;font-size:12px;}"
            "ul.locs{margin:4px 0 0 16px;padding:0;} ul.locs li{margin:5px 0;}"
            "a{color:#7cdcff;text-decoration:none;} a:hover{text-decoration:underline;}"
            "pre{background:#252526;padding:7px;border-radius:5px;white-space:pre-wrap;word-break:break-word;font-size:12px;}"
        )
        _CSS_IMPACT = (
            "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}"
            "h4,h5{margin:0 0 4px 0;} .muted{color:#a0a0a0;font-size:11px;}"
            ".impact-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px;}"
            ".impact-col{background:#252526;padding:6px 8px;border-radius:4px;}"
            ".impact-col h5{margin:0 0 4px 0;font-size:12px;color:#9cdcfe;}"
            ".impact-col ul{margin:0 0 0 14px;padding:0;font-size:11px;}"
            ".impact-col li{margin:2px 0;}"
        )

        main_parts = [
            f"<!doctype html><html><head><meta charset='utf-8'><style>{_CSS_BASE}</style></head><body>",
            f"<h3>{adapter.plain_text_to_html(module_name, inline=True)}</h3>",
            f"<div class='muted'>type: {adapter.plain_text_to_html(display_type, inline=True)} · pub: {pub_count} · sub: {sub_count}</div>",
        ]
        if issues:
            payload_j = json.dumps(issues, ensure_ascii=False, indent=2)
            main_parts.append(
                f"<div class='section'><h4>⚠ Runtime Issues</h4>"
                f"<pre>{adapter.plain_text_to_html(payload_j, inline=True)}</pre></div>"
            )
        pub_locs = module_entry.get("publish_locations") or []
        sub_locs = module_entry.get("subscribe_locations") or []
        main_parts.append(adapter.render_locations("📍 Publish Locations",   pub_locs, "None."))
        main_parts.append(adapter.render_locations("📍 Subscribe Locations", sub_locs, "None."))
        main_parts.append("</body></html>")
        main_html = "\n".join(main_parts)

        def _list_col(title: str, items: list) -> str:
            if not items:
                lis = "<li style='color:#a0a0a0'>—</li>"
            else:
                lis = "".join(
                    f"<li>{adapter.plain_text_to_html(str(x), inline=True)}</li>"
                    for x in items
                )
            return (
                f"<div class='impact-col'>"
                f"<h5>{adapter.escape(title)}</h5>"
                f"<ul>{lis}</ul></div>"
            )

        impact_html = "\n".join([
            f"<!doctype html><html><head><meta charset='utf-8'><style>{_CSS_IMPACT}</style></head><body>",
            f"<h4 style='margin-top:0'>Impact</h4>",
            "<div class='impact-grid'>",
            _list_col("📤 Publishes",  module_entry.get("publishes", [])),
            _list_col("📥 Subscribes", module_entry.get("subscribes", [])),
            _list_col("🔗 Consumes",   module_entry.get("consumes", [])),
            _list_col("⚡ Affected",   module_entry.get("affected", [])),
            _list_col("⬆ Upstream",   module_entry.get("upstream_modules", [])),
            _list_col("⬇ Downstream", module_entry.get("downstream_modules", [])),
            "</div>",
            "</body></html>",
        ])
        return main_html, impact_html


    def render_module_sequence_details(
        self,
        selected_modules: Iterable[str],
        *,
        related_module_count: int,
        related_model_count: int,
        view_companion_count: int,
        event_flow_count: int,
    ) -> str:
        selected = list(selected_modules)
        selected_text = self._adapter.plain_text_to_html(", ".join(selected), inline=True)
        return (
            f"<div style='{PANEL_STYLE}'>"
            f"<h3 style='margin-top:0'>Merged Module Sequence · {len(selected)} selected</h3>"
            f"<div><b>Selected</b>: {selected_text}</div>"
            f"<div style='margin-top:6px'>"
            f"Related modules: <b>{related_module_count}</b> · "
            f"Related model modules: <b>{related_model_count}</b> · "
            f"Inferred view files: <b>{view_companion_count}</b> · "
            f"Event flows: <b>{event_flow_count}</b>"
            f"</div>"
            f"<div style='{MUTED}'>"
            "Ctrl/Shift로 모듈을 중첩 선택하면 하나의 시퀀스 다이어그램으로 합쳐서 표시합니다.<br>"
            "선 레이블은 마우스로 드래그해 선을 따라 위치를 조정할 수 있고, "
            "노드 우클릭 메뉴로 이름 복사가 가능합니다."
            "</div></div>"
        )

    @staticmethod
    def render_empty_module_sequence_details() -> str:
        return (
            f"<div style='{PANEL_STYLE}'>"
            "<h3 style='margin-top:0'>Merged Module Sequence</h3>"
            "<div>Select one or more modules in the module list.</div></div>"
        )

    # ------------------------------------------------------------------
    # Companion view panel
    # ------------------------------------------------------------------

    def render_companion_view_details(self, label: str, path: str) -> str:
        return (
            "<!doctype html><html><head><meta charset='utf-8'></head>"
            "<body style='font-family:Segoe UI,Arial,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;'>"
            f"<h3 style='margin-top:0'>{self._adapter.plain_text_to_html(label, inline=True)}</h3>"
            "<div class='muted' style='color:#a0a0a0'>Inferred companion view file</div>"
            f"<pre style='background:#252526;padding:8px;border-radius:6px'>{self._adapter.plain_text_to_html(path, inline=True)}</pre>"
            "</body></html>"
        )

    # ------------------------------------------------------------------
    # Raw module detail panel (fallback for single raw module)
    # ------------------------------------------------------------------

    def render_module_detail(self, module_name: str, module_entry: dict[str, Any]) -> str:
        adapter = self._adapter
        classify_info = Classifier.classify_entity("module", title=module_name, meta=module_entry)
        display_type = classify_info.get("display_type", module_entry.get("type", "module"))
        pub_count = module_entry.get("publish_count", len(module_entry.get("publishes", [])))
        sub_count = module_entry.get("subscribe_count", len(module_entry.get("subscribes", [])))
        issues = module_entry.get("runtime_issue_codes") or []

        def _list_col(title: str, items: list) -> str:
            if not items:
                lis = "<li style='color:#a0a0a0'>—</li>"
            else:
                lis = "".join(
                    f"<li>{adapter.plain_text_to_html(str(x), inline=True)}</li>"
                    for x in items
                )
            return (
                f"<div class='impact-col'>"
                f"<h5>{adapter.escape(title)}</h5>"
                f"<ul>{lis}</ul></div>"
            )

        parts = [
            "<!doctype html><html><head><meta charset='utf-8'><style>",
            "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}",
            "h3,h4{margin:0 0 6px 0;} .section{margin-top:10px;} .muted{color:#a0a0a0;font-size:12px;}",
            "ul.locs{margin:4px 0 0 16px;padding:0;} ul.locs li{margin:5px 0;}",
            "a{color:#7cdcff;text-decoration:none;} a:hover{text-decoration:underline;}",
            "pre{background:#252526;padding:7px;border-radius:5px;white-space:pre-wrap;word-break:break-word;font-size:12px;}",
            ".impact-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px;}",
            ".impact-col{background:#252526;padding:6px 8px;border-radius:4px;}",
            ".impact-col h5{margin:0 0 4px 0;font-size:12px;color:#9cdcfe;}",
            ".impact-col ul{margin:0 0 0 14px;padding:0;font-size:11px;}",
            ".impact-col li{margin:2px 0;}",
            "</style></head><body>",
            f"<h3>{adapter.plain_text_to_html(module_name, inline=True)}</h3>",
            f"<div class='muted'>type: {adapter.plain_text_to_html(display_type, inline=True)} · pub: {pub_count} · sub: {sub_count}</div>",
        ]
        if issues:
            payload_j = json.dumps(issues, ensure_ascii=False, indent=2)
            parts.append(
                f"<div class='section'><h4>⚠ Runtime Issues</h4>"
                f"<pre>{adapter.plain_text_to_html(payload_j, inline=True)}</pre></div>"
            )
        parts.append(
            "<div class='section'><h4>Impact</h4>"
            "<div class='impact-grid'>"
            + _list_col("📤 Publishes",   module_entry.get("publishes", []))
            + _list_col("📥 Subscribes",  module_entry.get("subscribes", []))
            + _list_col("🔗 Consumes",    module_entry.get("consumes", []))
            + _list_col("⚡ Affected",    module_entry.get("affected", []))
            + _list_col("⬆ Upstream",    module_entry.get("upstream_modules", []))
            + _list_col("⬇ Downstream",  module_entry.get("downstream_modules", []))
            + "</div></div>"
        )
        pub_locs = module_entry.get("publish_locations") or []
        sub_locs = module_entry.get("subscribe_locations") or []
        parts.append(adapter.render_locations("📍 Publish Locations",   pub_locs, "None."))
        parts.append(adapter.render_locations("📍 Subscribe Locations", sub_locs, "None."))
        parts.append("</body></html>")
        return "\n".join(parts)


__all__ = [
    "HtmlAdapter",
    "TopicHtmlRenderer",
    "ModuleHtmlRenderer",
    "TOPIC_EXPR_PATTERN",
    "PANEL_STYLE"
]
