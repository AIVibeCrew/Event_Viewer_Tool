# tools/user_interface_tool/Event_Workflow/rendering/html_adapter.py
"""HtmlAdapter — Core HTML escaping, location anchors, and Mermaid HTML page builder.

This module is the shared adapter contract used by both topics_graph and module_graph
renderers.  Renderer classes (TopicHtmlRenderer, ModuleHtmlRenderer) in html_renderers.py
accept an HtmlAdapter instance and delegate all structural HTML concerns here.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

from ..module_graph.html_templates import (
    interactive_mermaid_html_module,
    build_static_mermaid_html_module,
)
from ..topics_graph.html_templates import (
    interactive_mermaid_html_topic,
    build_static_mermaid_html_topic,
)
from ..settings_widget.setting.cach_helper import Classifier

# ---------------------------------------------------------------------------
# Module-level constants (shared between HtmlAdapter and its consumers)
# ---------------------------------------------------------------------------

COMPACT_SPACING: dict[str, int] = {
    "flow_node_spacing": 18,
    "flow_rank_spacing": 24,
    "seq_actor_margin": 26,
    "seq_message_margin": 14,
    "seq_note_margin": 10,
}

BASE_STYLE = (
    "body{font-family:'Malgun Gothic',Segoe UI,sans-serif;background:#1e1e1e;color:#d4d4d4;margin:8px;}"
    "h3,h4{margin:0 0 6px 0;} .section{margin-top:10px;} .muted{color:#a0a0a0;font-size:12px;}"
    "ul.locs{margin:4px 0 0 16px;padding:0;} ul.locs li{margin:5px 0;}"
    "a{color:#7cdcff;text-decoration:none;} a:hover{text-decoration:underline;}"
    "pre{background:#252526;padding:7px;border-radius:5px;white-space:pre-wrap;word-break:break-word;font-size:12px;}"
)

TOPIC_GRAPH = "topics_graph"
MODULE_GRAPH = "module_graph"

_BUILDER_MAP: dict[str, tuple] = {
    MODULE_GRAPH: (interactive_mermaid_html_module, build_static_mermaid_html_module),
    TOPIC_GRAPH: (interactive_mermaid_html_topic, build_static_mermaid_html_topic),
}


def _normalize_diagram_family(diagram_family: str | None) -> str:
    """Normalize and validate the Mermaid template family selector."""
    if diagram_family is None:
        return TOPIC_GRAPH
    family = str(diagram_family).strip()
    if not family:
        raise ValueError("diagram_family must be 'topics_graph' or 'module_graph'")
    if family not in (TOPIC_GRAPH, MODULE_GRAPH):
        raise ValueError(f"Unsupported diagram_family: {diagram_family!r}")
    return family


# ---------------------------------------------------------------------------
# HtmlAdapter
# ---------------------------------------------------------------------------


class HtmlAdapter:
    """Base HTML adapter: escaping, location anchors, and Mermaid HTML pages.

    This class is the shared adapter contract for all Event_Workflow renderers.
    Topics-graph and module-graph renderers receive an HtmlAdapter instance
    and call its public methods; they must not construct HTML directly.
    """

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


__all__ = [
    "HtmlAdapter",
    "COMPACT_SPACING",
    "BASE_STYLE",
    "TOPIC_GRAPH",
    "MODULE_GRAPH",
]
