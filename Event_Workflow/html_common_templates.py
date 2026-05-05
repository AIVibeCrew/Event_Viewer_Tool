BASE_DARK_CSS = (
    "html, body {"
    "  margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden;"
    "  background: #1e1e1e; color: #d4d4d4;"
    "  font-family: 'Malgun Gothic', Segoe UI, Arial, sans-serif;"
    "  user-select: none;"
    "}"
    "#viewport { width: 100vw; height: 100vh; overflow: hidden; background: #1e1e1e; }"
    "#container { width: 100%; height: 100%; display: flex; align-items: flex-start; justify-content: center; }"
    "svg { max-width: none !important; width: auto; height: auto; }"
    ".node, .actor, .participant { cursor: pointer; }"
    ".edgePath, .edgeLabel, .messageLine, .message { cursor: pointer; }"
    ".node text, .actor text, .participant text { user-select: text; }"
)
STATIC_BASE_CSS = (
    "body{margin:8px;font-family:Segoe UI,Arial,Helvetica,sans-serif;"
    "background:#1e1e1e;color:#d4d4d4}"
    ".mermaid{max-width:100%;}"
)

INIT_ZOOM_JS = """
    function scheduleInitZoom(attempt) {
      setTimeout(function() { initZoom((attempt || 0) + 1); }, 120);
    }

    function initZoom(attempt) {
      const svg = document.querySelector('svg');
      if (!svg) { scheduleInitZoom(attempt); return; }
      const rect = svg.getBoundingClientRect();
      if (!rect || rect.width < 8 || rect.height < 8) { scheduleInitZoom(attempt); return; }
      svg.style.height = '100%'; svg.style.width = '100%';
      try {
        if (window._panZoom) { try { window._panZoom.destroy(); } catch (e) {} }
        window._panZoom = svgPanZoom(svg, {
          zoomEnabled: true, panEnabled: true, controlIconsEnabled: false,
          fit: false, center: false, minZoom: 0.05, maxZoom: 20,
          zoomScaleSensitivity: 0.2, mouseWheelZoomEnabled: false,
          dblClickZoomEnabled: false, preventMouseEventsDefault: false
        });
        window._panZoom.resize();
        window._panZoom.fit();
        window._panZoom.center();
      } catch (e) {
        try { if (window._panZoom) window._panZoom.destroy(); } catch (err) {}
        window._panZoom = null;
        if ((attempt || 0) < 40) { scheduleInitZoom(attempt); }
        return;
      }
      const viewport = document.getElementById('viewport');
      if (viewport && !viewport._edaWheelBound) {
        viewport._edaWheelBound = true;
        viewport.addEventListener('wheel', function(ev) {
          if (!window._panZoom) return;
          ev.preventDefault();
          window._panZoom.zoomAtPointBy(ev.deltaY < 0 ? 1.12 : 0.89, { x: ev.clientX, y: ev.clientY });
        }, { passive: false });
      }
    }
"""

NODE_PAYLOAD_JS = """
    const EDA_NODE_ID_PATTERN = /(t|m)_[0-9a-f]{32}/i;

    function nodePayload(node) {
      // Skip SVG pan-zoom container / viewport elements – not diagram nodes.
      const cls = node.getAttribute('class') || '';
      if (cls.includes('svg-pan-zoom')) return null;
      const index = window._edaNodeIndex || {};
      // Collect all IDs from this node and its descendants.
      const ids = [];
      if (node.id) ids.push(node.id);
      node.querySelectorAll('[id]').forEach(function(child) { if (child.id) ids.push(child.id); });
      let meta = null;
      let resolvedNodeId = null;
      for (const id of ids) {
        const matchedNodeId = (id.match(EDA_NODE_ID_PATTERN) || [])[0];
        if (matchedNodeId && index[matchedNodeId]) {
          meta = index[matchedNodeId];
          resolvedNodeId = matchedNodeId;
          break;
        }
      }
      // Label-based fallback for sequence diagram actors when UUID is not preserved
      // in the element id (safety net for Mermaid version changes).
      if (!meta && (cls.includes('actor') || cls.includes('participant'))) {
        const li = window._edaLabelIndex || {};
        const textParts = Array.from(node.querySelectorAll('text'))
          .map(function(t) { return (t.textContent || '').trim(); })
          .filter(Boolean);
        const joined = textParts.join(' ');
        if (joined && li[joined]) { meta = li[joined]; resolvedNodeId = node.id || null; }
        else if (textParts.length && li[textParts[0]]) { meta = li[textParts[0]]; resolvedNodeId = node.id || null; }
      }
      // If not indexed AND no mermaid diagram-node class, treat as background element.
      if (!meta && !cls.includes('node') && !cls.includes('actor') && !cls.includes('participant')) return null;
      let text = '';
      const texts = node.querySelectorAll('text');
      if (texts.length) text = Array.from(texts).map(function(n) { return n.textContent || ''; }).join('\\n');
      else text = node.getAttribute('id') || '';
      const payload = meta ? Object.assign({}, meta) : {};
      if (meta && meta.entity_type === 'module' && meta.module_name) payload.name = meta.module_name;
      else if (meta && meta.entity_type === 'topic' && meta.topic_name) payload.name = meta.topic_name;
      else payload.name = text;
      payload.node_id = resolvedNodeId || node.id || null;
      payload.classes = cls;
      return payload;
    }
"""

EDGE_PAYLOAD_JS = """
    const EDA_EDGE_ID_PATTERN = /e_[0-9a-f]{32}/i;

    function _pickEdgeMeta(value) {
      if (Array.isArray(value)) return value[0] || null;
      return value || null;
    }

    function edgePayload(node) {
      const cls = node.getAttribute('class') || '';
      const index = window._edaEdgeIndex || {};
      const ids = [];
      if (node.id) ids.push(node.id);
      node.querySelectorAll('[id]').forEach(function(child) { if (child.id) ids.push(child.id); });
      let meta = null;
      let resolvedEdgeId = null;
      for (const id of ids) {
        const matchedEdgeId = (id.match(EDA_EDGE_ID_PATTERN) || [])[0];
        if (matchedEdgeId && index[matchedEdgeId]) {
          meta = index[matchedEdgeId];
          resolvedEdgeId = matchedEdgeId;
          break;
        }
      }
      if (!meta) {
        const li = window._edaEdgeLabelIndex || {};
        const textParts = Array.from(node.querySelectorAll('text'))
          .map(function(t) { return (t.textContent || '').trim(); })
          .filter(Boolean);
        const joined = textParts.join(' ');
        const candidate = (joined && li[joined]) || (textParts.length && li[textParts[0]]);
        meta = _pickEdgeMeta(candidate);
        if (meta) resolvedEdgeId = meta.edge_id || meta.entity_key || node.id || null;
      }
      if (!meta && !cls.includes('edge') && !cls.includes('message') && !cls.includes('flowchart-link')) return null;
      let text = '';
      const texts = node.querySelectorAll('text');
      if (texts.length) text = Array.from(texts).map(function(n) { return n.textContent || ''; }).join('\\n');
      else text = node.getAttribute('id') || '';
      const payload = meta ? Object.assign({}, meta) : {};
      if (!payload.name) payload.name = text;
      payload.node_id = resolvedEdgeId || node.id || null;
      payload.classes = cls;
      payload.entity_type = payload.entity_type || 'edge';
      payload.entity_key = payload.entity_key || payload.node_id || text;
      return payload;
    }
"""

INIT_BRIDGE_JS = """
    function initBridge(callback) {
      var MAX_ATTEMPTS = 15;
      var RETRY_DELAY_MS = 200;
      function tryConnect(attempt) {
        if (attempt > MAX_ATTEMPTS) return;
        try {
          new QWebChannel(qt.webChannelTransport, function(channel) {
            window.pybridge = channel.objects.pybridge;
            callback();
          });
        } catch (e) {
          setTimeout(function() { tryConnect(attempt + 1); }, RETRY_DELAY_MS);
        }
      }
      if (typeof QWebChannel === 'undefined') {
        var s = document.createElement('script');
        s.src = 'qrc:///qtwebchannel/qwebchannel.js';
        s.onload = function() { tryConnect(0); };
        document.head.appendChild(s);
      } else {
        tryConnect(0);
      }
    }
"""

ATTACH_NODE_HANDLERS_JS = """
    function attachNodeHandlers() {
      const svg = document.querySelector('.mermaid svg, svg');
      if (!svg) return;
      const nodes = svg.querySelectorAll('.node, g.actor, g.participant, g[id]');
      nodes.forEach(function(node) {
        if (node._edaHandlerAttached) return;
        node._edaHandlerAttached = true;
        node.addEventListener('mousedown', function(ev) {
          if (ev.button === 2) { ev.preventDefault(); ev.stopPropagation(); }
        }, true);
        node.addEventListener('click', function(ev) {
          ev.stopPropagation();
          const payload = nodePayload(node);
          if (!payload) return;
          if (window.pybridge && window.pybridge.nodeClicked) window.pybridge.nodeClicked(JSON.stringify(payload));
        });
        node.addEventListener('dblclick', function(ev) {
          ev.preventDefault(); ev.stopPropagation();
          const payload = nodePayload(node);
          if (!payload) return;
          // Select all text in node via browser selection API, then copy to clipboard.
          const texts = node.querySelectorAll('text');
          if (texts.length) {
            const sel = window.getSelection();
            if (sel) {
              sel.removeAllRanges();
              texts.forEach(function(t) {
                const range = document.createRange();
                range.selectNodeContents(t);
                sel.addRange(range);
              });
            }
          }
          // Also try to copy via clipboard API (requires secure context or user gesture).
          const name = payload.name || payload.entity_key || '';
          if (name && navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(name).catch(function() {});
          }
          if (window.pybridge && window.pybridge.nodeClicked) window.pybridge.nodeClicked(JSON.stringify(payload));
        });
        node.addEventListener('contextmenu', function(ev) {
          ev.preventDefault(); ev.stopPropagation();
          const payload = nodePayload(node);
          if (!payload) return;
          if (window.pybridge && window.pybridge.nodeContextRequested) window.pybridge.nodeContextRequested(JSON.stringify(payload));
        });
      });
    }
"""

ATTACH_EDGE_HANDLERS_JS = """
    function attachEdgeHandlers() {
      const svg = document.querySelector('.mermaid svg, svg');
      if (!svg || svg._edaEdgeHandlerAttached) return;
      svg._edaEdgeHandlerAttached = true;
      const selector = '.edgePath, .edgeLabel, .messageLine, .message, path.flowchart-link, path.messageLine, g.edgePath, g.edgeLabel, g.message, g.messageLine, g[class*="edge"], g[class*="message"]';
      svg.addEventListener('click', function(ev) {
        const edgeNode = ev.target.closest(selector);
        if (!edgeNode) return;
        const payload = edgePayload(edgeNode);
        if (!payload) return;
        ev.stopPropagation();
        if (window.pybridge && window.pybridge.nodeClicked) window.pybridge.nodeClicked(JSON.stringify(payload));
      });
      svg.addEventListener('contextmenu', function(ev) {
        const edgeNode = ev.target.closest(selector);
        if (!edgeNode) return;
        const payload = edgePayload(edgeNode);
        if (!payload) return;
        ev.preventDefault(); ev.stopPropagation();
        if (window.pybridge && window.pybridge.nodeContextRequested) window.pybridge.nodeContextRequested(JSON.stringify(payload));
      });
    }
"""


__all__ = [
    "BASE_DARK_CSS",
    "STATIC_BASE_CSS",
    "INIT_ZOOM_JS",
    "NODE_PAYLOAD_JS",
    "EDGE_PAYLOAD_JS",
    "INIT_BRIDGE_JS",
    "ATTACH_NODE_HANDLERS_JS",
    "ATTACH_EDGE_HANDLERS_JS"
]