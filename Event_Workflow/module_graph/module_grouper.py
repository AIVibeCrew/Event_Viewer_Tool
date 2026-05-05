"""module_grouper.py – groups raw module entries into nav-list display units.

Classification rules (by the last segment / stem of the module dotted name):

    *_dialog   *_view             → ROLE_VIEW        (hidden; merged into controller or management)
    *_controller                   → ROLE_CONTROLLER  (list anchor)
    *_model                        → ROLE_MODEL       (hidden; merged into controller, management, or service)
    *_service                      → ROLE_SERVICE     (hidden; merged into controller or management)
    *_manager   *_management       → ROLE_MANAGEMENT  (list anchor)
    topics                         → ROLE_TOPIC
    others (incl. __init__, etc.)  → ROLE_OTHER       (hidden)

Grouping rules (applied per package namespace):
  1. VIEW  → controller in same namespace  →  management in same namespace.
  2. MODEL → controller in same namespace  →  management in same namespace
             → service that shares the most event topics with it (pending-service fallback).
     • When the fallback service is later absorbed by a controller/management,
       the pending model is absorbed along with it.
  3. SERVICE → controller(s) sharing event topics with it.
     • If the service feeds >1 controller  → merge those controllers into ONE display unit.
     • If no controller matches  → management in same namespace.
     • Pending-model modules attached to the service are absorbed into the same target.
  4. Unmatched VIEW / MODEL / SERVICE are discarded (not shown).
  5. Only CONTROLLER and MANAGEMENT units appear in the final list.

"Same namespace" = parent dotted path (all parts except the last segment).
Topic-overlap is used as a tiebreaker / fallback for cross-namespace SERVICE matching.
"""
from __future__ import annotations

from typing import Any

from ..settings_widget.setting.cach_helper import (
    Classifier,
    ROLE_CONTROLLER,
    ROLE_MANAGEMENT,
    ROLE_MODEL,
    ROLE_OTHER,
    ROLE_SERVICE,
    ROLE_TOPIC,
    ROLE_VIEW,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _namespace(module_name: str) -> str:
    """Return the parent package path (all parts except the last segment)."""
    parts = module_name.split(".")
    return ".".join(parts[:-1]) if len(parts) > 1 else ""


def _shared_topic_count(entry_a: dict[str, Any], entry_b: dict[str, Any]) -> int:
    """Count how many event topics two module entries share (publish ∪ subscribe)."""
    topics_a = set(entry_a.get("publishes", [])) | set(entry_a.get("subscribes", []))
    topics_b = set(entry_b.get("publishes", [])) | set(entry_b.get("subscribes", []))
    return len(topics_a & topics_b)


def _impact(entry: dict[str, Any]) -> int:
    return int(entry.get("impact_score", 0))

# ---------------------------------------------------------------------------
# DisplayUnit
# ---------------------------------------------------------------------------

class DisplayUnit:
    """One item in the module nav list.

    anchor_module  – the primary module (controller / management).
    role           – ROLE_CONTROLLER | ROLE_MANAGEMENT.
    members        – all constituent module names (anchor + absorbed views/models/services).
    """

    __slots__ = ("anchor_module", "role", "members")

    def __init__(self, anchor_module: str, role: str) -> None:
        self.anchor_module: str = anchor_module
        self.role: str = role
        self.members: list[str] = [anchor_module]

    @property
    def display_key(self) -> str:
        return self.anchor_module

    def absorb(self, module_name: str) -> None:
        if module_name not in self.members:
            self.members.append(module_name)

    def merge(self, other: "DisplayUnit") -> None:
        """Merge all members of *other* into *self*."""
        for m in other.members:
            self.absorb(m)

    def pub_sub_counts(self, module_map: dict[str, Any]) -> tuple[int, int]:
        """Return aggregated (publish_count, subscribe_count) across all members."""
        pub = sum(
            len(module_map.get(m, {}).get("publishes", []))
            for m in self.members
        )
        sub = sum(
            len(module_map.get(m, {}).get("subscribes", []))
            for m in self.members
        )
        return pub, sub

    def total_impact(self, module_map: dict[str, Any]) -> int:
        return sum(_impact(module_map.get(m, {})) for m in self.members)

    def display_label(self) -> str:
        """Short label for the list item (role prefix + anchor stem)."""
        return Classifier.display_label(self.anchor_module, self.role)

    def __repr__(self) -> str:
        return f"DisplayUnit({self.role}, {self.anchor_module!r}, members={len(self.members)})"


# ---------------------------------------------------------------------------
# Main grouping function
# ---------------------------------------------------------------------------

def build_display_units(module_map: dict[str, Any]) -> list["DisplayUnit"]:
    """Build ordered display units from the raw module_map.

    Parameters
    ----------
    module_map:
        The ``graph_index["modules"]`` dict produced by GraphBuilder.

    Returns
    -------
    list[DisplayUnit]
        Sorted list of display units, ready for the nav list widget.
        Only CONTROLLER and MANAGEMENT units appear; VIEW, MODEL, SERVICE,
        and OTHER modules are absorbed into them.
    """
    # ---- Step 1: classify all modules --------------------------------
    # Step 1: Builder가 분류해둔 Role에 따라 분류
    by_role: dict[str, list[str]] = {
        ROLE_CONTROLLER: [], ROLE_MODEL: [], ROLE_SERVICE: [],
        ROLE_MANAGEMENT: [], ROLE_VIEW: [], "Other": [], "Topic": []
    }
    for mname, info in module_map.items():
        role = info.get("role", "Other")
        if role in by_role: by_role[role].append(mname)

    # ---- Step 2: create anchor display units (controller + management only)
    units: dict[str, DisplayUnit] = {}
    for mname in by_role[ROLE_CONTROLLER]:
        units[mname] = DisplayUnit(mname, ROLE_CONTROLLER)
    for mname in by_role[ROLE_MANAGEMENT]:
        units[mname] = DisplayUnit(mname, ROLE_MANAGEMENT)

    # ---- Step 3: assign VIEW modules --------------------------------
    for view_mod in by_role[ROLE_VIEW]:
        pkg = _namespace(view_mod)
        target = _find_controller_in_ns(pkg, units) or _find_management_in_ns(pkg, units)
        if target:
            target.absorb(view_mod)

    # ---- Step 3.5: assign MODEL modules ------------------------------
    model_pending_service: dict[str, str] = {}

    for model_mod in by_role[ROLE_MODEL]:
        pkg = _namespace(model_mod)
        target = _find_controller_in_ns(pkg, units)
        if not target:
            target = _find_management_in_ns(pkg, units)
            
        if target:
            target.absorb(model_mod)
        else:
            model_entry = module_map.get(model_mod, {})
            best_svc: str | None = None
            best_count = 0
            for svc_mod in by_role[ROLE_SERVICE]:
                svc_entry = module_map.get(svc_mod, {})
                count = _shared_topic_count(model_entry, svc_entry)
                if count > best_count:
                    best_count = count
                    best_svc = svc_mod
            if best_svc:
                model_pending_service[model_mod] = best_svc

    # ---- Step 4: assign SERVICE modules ------------------------------
    for svc_mod in by_role[ROLE_SERVICE]:
        svc_entry = module_map.get(svc_mod, {})
        ctrl_units = [
            u for u in units.values()
            if u.role == ROLE_CONTROLLER
            and _shared_topic_count(svc_entry, _combined_entry(u, module_map)) > 0
        ]
        
        if len(ctrl_units) > 1:
            ctrl_units.sort(key=lambda u: -u.total_impact(module_map))
            primary = ctrl_units[0]
            for other in ctrl_units[1:]:
                primary.merge(other)
                if other.anchor_module in units:
                    del units[other.anchor_module]
            primary.absorb(svc_mod)
        elif ctrl_units:
            ctrl_units[0].absorb(svc_mod)
        else:
            # 연관된 Controller가 없으면 같은 네임스페이스의 Management로 후퇴
            pkg = _namespace(svc_mod)
            target = _find_management_in_ns(pkg, units)
            if target:
                target.absorb(svc_mod)
            else:
                continue
        absorbed_into = _find_unit_containing(svc_mod, units)
        if absorbed_into:
            for model_mod, svc in list(model_pending_service.items()):
                if svc == svc_mod:
                    absorbed_into.absorb(model_mod)
                    del model_pending_service[model_mod]

    # ---- Step 5: sort -----------------------------------------------
    # Priority: Controller > Management; within role by impact desc, then name asc
    def _sort_key(u: DisplayUnit) -> tuple:
        order = {ROLE_CONTROLLER: 0, ROLE_MANAGEMENT: 1}.get(u.role, 2)
        return (order, -u.total_impact(module_map), u.anchor_module.lower())

    return sorted(units.values(), key=_sort_key)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _find_controller_in_ns(ns: str, units: dict[str, "DisplayUnit"]) -> "DisplayUnit | None":
    """Find the best-matched controller display unit in the given namespace."""
    matches = [u for u in units.values() if u.role == ROLE_CONTROLLER and _namespace(u.anchor_module) == ns]
    if not matches:
        return None
    return max(matches, key=lambda u: len(u.members))


def _find_management_in_ns(ns: str, units: dict[str, "DisplayUnit"]) -> "DisplayUnit | None":
    """Find the best-matched management display unit in the given namespace."""
    matches = [u for u in units.values() if u.role == ROLE_MANAGEMENT and _namespace(u.anchor_module) == ns]
    if not matches:
        return None
    return max(matches, key=lambda u: len(u.members))


def _find_unit_containing(module_name: str, units: dict[str, "DisplayUnit"]) -> "DisplayUnit | None":
    """Return the display unit whose members list contains *module_name*."""
    for u in units.values():
        if module_name in u.members:
            return u
    return None


def _combined_entry(unit: "DisplayUnit", module_map: dict[str, Any]) -> dict[str, Any]:
    """Return a pseudo-entry with combined publishes/subscribes for all unit members."""
    pubs: set[str] = set()
    subs: set[str] = set()
    for m in unit.members:
        e = module_map.get(m) or {}
        pubs.update(e.get("publishes", []))
        subs.update(e.get("subscribes", []))
    return {"publishes": list(pubs), "subscribes": list(subs)}


__all__ = [
    "ROLE_CONTROLLER",
    "ROLE_MANAGEMENT",
    "ROLE_MODEL",
    "ROLE_OTHER",
    "ROLE_SERVICE",
    "ROLE_VIEW",
    "DisplayUnit",
    "build_display_units",
]
