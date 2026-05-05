"""Event_Workflow package – self-contained EDA event workflow viewer.

Sub-modules
-----------
runtime_analyzer  Parses event-bus debug logs into a runtime report dict.
topics_graph      Topic-centric GraphBuilder and related modules.
module_graph      Module-centric GraphBuilder and related modules.
html_adapter      Core HTML escaping, interactive/static Mermaid HTML pages.
"""
from __future__ import annotations

from . import module_graph
from . import runtime_analyzer
from . import topics_graph

__all__ = [
    "runtime_analyzer",
    "topics_graph",
    "module_graph",
]
