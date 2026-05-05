"""module_graph/html_templates.py – HTML template helpers for module graphs.

Provides Python helper functions that build the two primary HTML document types
used by HtmlAdapter:

  interactive_mermaid_html_module  – interactive Mermaid page with pan/zoom and
                                    Qt WebChannel bridge.
  build_static_mermaid_html       – read-only Mermaid page with pan/zoom.

This module replaces the documentation-only html_templates.html file and allows
html_renderers.py to compose HTML from reusable template helpers instead of
embedding large f-string blobs directly in methods.
"""
from __future__ import annotations

import json
from typing import Any, Mapping
from ..html_common_templates import BASE_DARK_CSS, STATIC_BASE_CSS, INIT_ZOOM_JS, NODE_PAYLOAD_JS, EDGE_PAYLOAD_JS, INIT_BRIDGE_JS, ATTACH_NODE_HANDLERS_JS, ATTACH_EDGE_HANDLERS_JS

# ---------------------------------------------------------------------------
# Public template builders
# ---------------------------------------------------------------------------

def interactive_mermaid_html_module(
    mermaid_code: str,
    *,
    node_index: Mapping[str, Any] | None = None,
  edge_index: Mapping[str, Any] | None = None,
    spacing: Mapping[str, int] | None = None,
) -> str:
    """Build the full interactive HTML page for a Mermaid diagram.

    Parameters
    ----------
    mermaid_code:
        The Mermaid diagram source code to embed.
    node_index:
        Optional mapping of Mermaid node IDs to entity metadata dicts.
        Used by the Qt WebChannel bridge for click/context-menu payloads.
    edge_index:
      Optional mapping of Mermaid edge IDs to relation metadata dicts.
    spacing:
        Optional compact-spacing overrides (keys: flow_node_spacing, etc.).
    """
    node_index_json = json.dumps(node_index or {}, ensure_ascii=False)
    edge_index_json = json.dumps(edge_index or {}, ensure_ascii=False)
    spacing_json = json.dumps(spacing or {}, ensure_ascii=False)
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
    <script>window._edaGraphKind = "module_graph"; window._edaNodeIndex = {node_index_json}; window._edaEdgeIndex = {edge_index_json}; window._edaSpacing = {spacing_json};(function(){{var ni=window._edaNodeIndex||{{}};var li={{}};Object.keys(ni).forEach(function(k){{var m=ni[k];if(m&&m.label&&m.label!==m.entity_key)li[m.label]=m;}});window._edaLabelIndex=li;var ei=window._edaEdgeIndex||{{}};var eli={{}};Object.keys(ei).forEach(function(k){{var m=ei[k];if(!m)return;[m.edge_label,m.label,m.name,m.entity_key].filter(Boolean).forEach(function(label){{if(!eli[label]) eli[label]=m; else if (Array.isArray(eli[label])) eli[label].push(m); else eli[label]=[eli[label], m];}});}});window._edaEdgeLabelIndex=eli;}})();</script>
  <script src="https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/svg-pan-zoom@3.6.1/dist/svg-pan-zoom.min.js"></script>
  <style>{BASE_DARK_CSS}</style>
</head>
<body>
  <div id="viewport"><div id="container" class="mermaid">{mermaid_code}</div></div>
  <script>
    const spacing = window._edaSpacing || {{}};
    mermaid.initialize({{
      startOnLoad: true,
      theme: 'dark',
      securityLevel: 'loose',
      sequence: {{
        useMaxWidth: false, mirrorActors: true,
        actorMargin: spacing.seq_actor_margin || 26,
        messageMargin: spacing.seq_message_margin || 14,
        noteMargin: spacing.seq_note_margin || 10,
        boxMargin: 8, boxTextMargin: 4
      }},
      flowchart: {{
        useMaxWidth: false, htmlLabels: true,
        nodeSpacing: spacing.flow_node_spacing || 18,
        rankSpacing: spacing.flow_rank_spacing || 24,
        curve: 'basis'
      }}
    }});
{INIT_ZOOM_JS}
{NODE_PAYLOAD_JS}
{EDGE_PAYLOAD_JS}
{INIT_BRIDGE_JS}
{ATTACH_NODE_HANDLERS_JS}
{ATTACH_EDGE_HANDLERS_JS}
    mermaid.run().then(function() {{
      initZoom();
      initBridge(function() {{
        const timer = setInterval(function() {{
          const svg = document.querySelector('.mermaid svg, svg');
          if (!svg) return;
          attachNodeHandlers();
          attachEdgeHandlers();
          clearInterval(timer);
        }}, 180);
      }});
    }});
  </script>
</body>
</html>"""


def build_static_mermaid_html_module(mermaid_code: str, *, safe_title: str) -> str:
    """Build a read-only static HTML page for a Mermaid diagram.

    Parameters
    ----------
    mermaid_code:
        The Mermaid diagram source code to embed.
    safe_title:
        Already-escaped page title string.
    """
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{safe_title}</title>
  <script src="https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/svg-pan-zoom@3.6.1/dist/svg-pan-zoom.min.js"></script>
  <style>{STATIC_BASE_CSS}</style>
</head>
<body>
<div id="graph-container" class="mermaid">{mermaid_code}</div>
<script>
mermaid.initialize({{startOnLoad:true, securityLevel:'loose',
  flowchart: {{ useMaxWidth: false, htmlLabels: true }},
  sequence: {{ useMaxWidth: false, mirrorActors: true }}}});
function initPanZoom() {{
  const svg = document.querySelector('svg');
  if (!svg) {{ setTimeout(initPanZoom, 120); return; }}
  if (window._panZoom) {{ try {{ window._panZoom.destroy(); }} catch(e) {{}} }}
  window._panZoom = svgPanZoom(svg, {{
    zoomEnabled: true, controlIconsEnabled: true, fit: true, center: true,
    minZoom: 0.1, maxZoom: 10, zoomScaleSensitivity: 0.3,
    mouseWheelZoomEnabled: false, dblClickZoomEnabled: false
  }});
  document.body.addEventListener('wheel', function(ev) {{
    if (!window._panZoom) return;
    ev.preventDefault();
    window._panZoom.zoomAtPointBy(ev.deltaY < 0 ? 1.12 : 0.89, {{ x: ev.clientX, y: ev.clientY }});
  }}, {{ passive: false }});
}}
window.addEventListener('load', initPanZoom);
</script>
</body>
</html>
"""


__all__ = [
    "interactive_mermaid_html_module",
    "build_static_mermaid_html_module",
]
