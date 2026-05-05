# tools/user_interface_tool/Event_Workflow/settings_widget/setting/cach_helper.py
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Mapping, Optional

from .sqlite_repository import ScanRepository

# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

ROLE_VIEW = "View"
ROLE_CONTROLLER = "Controller"
ROLE_MODEL = "Model"
ROLE_SERVICE = "Service"
ROLE_MANAGEMENT = "Management"
ROLE_TOPIC = "Topic"
ROLE_EVENT = "event"
ROLE_OTHER = "Other"
ROLE_EXCLUDE = "exclude"
ROLE_STATE = "state"

STATE_ISSUE = "issue"
STATE_PLUGIN = "plugin"
STATE_SELECTED = "selected"

ROLE_INFO_FIELDS = (
    "label",
    "nav_tag",
    "mermaid_class",
    "node_shape",
    "detail_css_class",
    "color",
    "stroke_color",
    "text_color",
    "font_size",
)
STATE_INFO_FIELDS = ("color", "stroke_color", "text_color", "font_size")
DEFAULT_FONT_SIZE = "14px"

DEFAULT_SCHEMA_VERSION = "6.0.0"

DEFAULT_CLASSIFY_SETTINGS_FILE = Path(__file__).resolve().parents[2] / "settings.json"


def _default_classify_script_payload() -> dict[str, Any]:
    payload = {
        "direct_paths": {},
        "name_keywords": {
            "__init__.py": ROLE_EXCLUDE,
            "*.history.py": ROLE_EXCLUDE,
            "service": ROLE_SERVICE,
            "sub_dialog_": ROLE_VIEW,
            "servic_*.py": ROLE_SERVICE,
        },
        "path_patterns": {
            "extended_features/**/event/*": f"{ROLE_EVENT}({STATE_PLUGIN})",
            "extended_features/**/event/*_topics.py": f"{ROLE_TOPIC}({STATE_PLUGIN})",
            "extended_features/**/services/*.py": f"{ROLE_SERVICE}({STATE_PLUGIN})",
        },
        "defaults": {
            "_dialog": ROLE_VIEW,
            "_view": ROLE_VIEW,
            "_controller": ROLE_CONTROLLER,
            "topics": ROLE_TOPIC,
            "_model": ROLE_MODEL,
            "_service": ROLE_SERVICE,
            "_manager": ROLE_MANAGEMENT,
            "_management": ROLE_MANAGEMENT,
        },
    }
    visible_types = {
        ROLE_CONTROLLER,
        ROLE_EVENT,
        ROLE_MANAGEMENT,
        ROLE_MODEL,
        ROLE_OTHER,
        ROLE_SERVICE,
        ROLE_TOPIC,
        ROLE_VIEW,
    }
    payload["types"] = sorted(visible_types)
    return payload


def _default_classify_info_payload() -> dict[str, Any]:
    return {
        ROLE_CONTROLLER: {
            "label": ROLE_CONTROLLER,
            "nav_tag": "C",
            "mermaid_class": "controller",
            "node_shape": "hexagon",
            "detail_css_class": "",
            "color": "#f5a910",
            "stroke_color": "#ffeecd",
            "text_color": "#ffffff",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_MANAGEMENT: {
            "label": ROLE_MANAGEMENT,
            "nav_tag": "Mgr",
            "mermaid_class": "management",
            "node_shape": "rect",
            "detail_css_class": "",
            "color": "#2e518e",
            "stroke_color": "#2e518e",
            "text_color": "#ffffff",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_MODEL: {
            "label": ROLE_MODEL,
            "nav_tag": "M",
            "mermaid_class": "model",
            "node_shape": "subroutine",
            "detail_css_class": "model",
            "color": "#c50d2b",
            "stroke_color": "#ff9bb0",
            "text_color": "#ffffff",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_SERVICE: {
            "label": ROLE_SERVICE,
            "nav_tag": "S",
            "mermaid_class": "service",
            "node_shape": "rect",
            "detail_css_class": "service",
            "color": "#cad71c",
            "stroke_color": "#ffffba",
            "text_color": "#000000",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_TOPIC: {
            "label": ROLE_TOPIC,
            "nav_tag": "T",
            "mermaid_class": "topic",
            "node_shape": "rect",
            "detail_css_class": "topic",
            "color": "#2f6b3a",
            "stroke_color": "#9be59e",
            "text_color": "#ffffff",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_VIEW: {
            "label": ROLE_VIEW,
            "nav_tag": "V",
            "mermaid_class": "view",
            "node_shape": "rect",
            "detail_css_class": "view",
            "color": "#6a4c93",
            "stroke_color": "#6a4c93",
            "text_color": "#ffffff",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_EVENT: {
            "label": ROLE_EVENT,
            "nav_tag": "Evt",
            "mermaid_class": "event",
            "node_shape": "rect",
            "detail_css_class": "event",
            "color": "#1e1e1e",
            "stroke_color": "#d4d4d4",
            "text_color": "#d4d4d4",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_OTHER: {
            "label": ROLE_OTHER,
            "nav_tag": "?",
            "mermaid_class": "module",
            "node_shape": "rect",
            "detail_css_class": "",
            "color": "#1f4b99",
            "stroke_color": "#8ab4ff",
            "text_color": "#ffffff",
            "font_size": DEFAULT_FONT_SIZE,
        },
        ROLE_STATE: {
            STATE_ISSUE: {
                "text_color": "#c50d2b",
                "font_size": DEFAULT_FONT_SIZE,
            },
            STATE_PLUGIN: {
                "stroke_color": "#361169",
                "font_size": DEFAULT_FONT_SIZE,
            },
            STATE_SELECTED: {
                "color": "#ffd700",
                "stroke_color": "#ffff00",
                "font_size": DEFAULT_FONT_SIZE,
            },
        },
    }


class Classifier:
    """Single source of truth for classification and display metadata."""

    _ROLE_ALIASES = {
        ROLE_VIEW.lower(): ROLE_VIEW,
        ROLE_CONTROLLER.lower(): ROLE_CONTROLLER,
        ROLE_MODEL.lower(): ROLE_MODEL,
        ROLE_SERVICE.lower(): ROLE_SERVICE,
        ROLE_MANAGEMENT.lower(): ROLE_MANAGEMENT,
        ROLE_TOPIC.lower(): ROLE_TOPIC,
        ROLE_EVENT.lower(): ROLE_EVENT,
        ROLE_OTHER.lower(): ROLE_OTHER,
        ROLE_EXCLUDE.lower(): ROLE_EXCLUDE,
    }

    @staticmethod
    def _clean_text(value: Any) -> str:
        return "" if value is None else str(value).strip()

    @classmethod
    def _split_role_variant(cls, role: Any) -> tuple[str, set[str]]:
        text = cls._clean_text(role)
        if not text:
            return "", set()
        base = text.split("(", 1)[0].strip()
        variants: set[str] = set()
        if "(" in text and text.endswith(")"):
            variant = text[text.index("(") + 1 : -1].strip().lower()
            if variant:
                variants.add(variant)
        return base or text, variants

    @classmethod
    def _normalize_role_name(cls, role: Any) -> str:
        base, _variants = cls._split_role_variant(role)
        if not base:
            return ROLE_OTHER
        return cls._ROLE_ALIASES.get(base.lower(), base or ROLE_OTHER)

    @classmethod
    def _visible_type_name(cls, role: Any) -> str | None:
        canonical_role = cls._normalize_role_name(role)
        if canonical_role in {ROLE_EXCLUDE, ROLE_STATE}:
            return None
        return canonical_role

    @classmethod
    def _is_plugin_role(cls, role: Any) -> bool:
        _base, variants = cls._split_role_variant(role)
        return STATE_PLUGIN in variants

    @classmethod
    def _finalize_info(
        cls,
        role: str,
        raw_info: Mapping[str, Any] | None = None,
    ) -> dict[str, str]:
        canonical_role = cls._normalize_role_name(role)
        default_payload = _default_classify_info_payload()
        base_info = dict(default_payload.get(canonical_role) or default_payload[ROLE_OTHER])
        incoming = {
            key: cls._clean_text(value)
            for key, value in dict(raw_info or {}).items()
            if key in ROLE_INFO_FIELDS and cls._clean_text(value)
        }
        base_info.update(incoming)
        return {
            "label": base_info.get("label") or canonical_role,
            "nav_tag": base_info.get("nav_tag", ""),
            "mermaid_class": base_info.get("mermaid_class") or "module",
            "node_shape": base_info.get("node_shape") or "rect",
            "detail_css_class": base_info.get("detail_css_class", ""),
            "color": base_info.get("color") or default_payload[ROLE_OTHER]["color"],
            "stroke_color": base_info.get("stroke_color") or default_payload[ROLE_OTHER]["stroke_color"],
            "text_color": base_info.get("text_color") or default_payload[ROLE_OTHER]["text_color"],
            "font_size": base_info.get("font_size") or DEFAULT_FONT_SIZE,
        }

    @classmethod
    def _finalize_state_info(
        cls,
        raw_state: Mapping[str, Any] | None = None,
    ) -> dict[str, dict[str, str]]:
        defaults = dict(_default_classify_info_payload().get(ROLE_STATE) or {})
        cleaned: dict[str, dict[str, str]] = {}
        for state_name, default_info in defaults.items():
            merged = dict(default_info)
            incoming = raw_state.get(state_name) if isinstance(raw_state, Mapping) else None
            if isinstance(incoming, Mapping):
                for key in STATE_INFO_FIELDS:
                    value = cls._clean_text(incoming.get(key))
                    if value:
                        merged[key] = value
            cleaned[state_name] = {
                key: merged[key]
                for key in STATE_INFO_FIELDS
                if cls._clean_text(merged.get(key))
            }
        return cleaned

    @classmethod
    def build_default_classify_info(cls) -> dict[str, Any]:
        default_payload = _default_classify_info_payload()
        cleaned = {
            role: cls._finalize_info(role, info)
            for role, info in default_payload.items()
            if role != ROLE_STATE
        }
        cleaned[ROLE_STATE] = cls._finalize_state_info(default_payload.get(ROLE_STATE))
        return cleaned

    @classmethod
    def _normalize_existing_classify_info(
        cls,
        raw_info: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        base = cls.build_default_classify_info()
        if not isinstance(raw_info, Mapping):
            return base

        merged = {role: dict(info) for role, info in base.items() if role != ROLE_STATE}
        for role, info in raw_info.items():
            if cls._clean_text(role).lower() == ROLE_STATE:
                continue
            canonical_role = cls._normalize_role_name(role)
            if not canonical_role:
                continue
            current = dict(merged.get(canonical_role) or cls._finalize_info(canonical_role))
            payload = info if isinstance(info, Mapping) else {"label": info}
            for key in ROLE_INFO_FIELDS:
                value = cls._clean_text(payload.get(key)) if isinstance(payload, Mapping) else ""
                if value:
                    current[key] = value
            merged[canonical_role] = cls._finalize_info(canonical_role, current)

        raw_state = raw_info.get(ROLE_STATE) if isinstance(raw_info, Mapping) else None
        state_info = cls._finalize_state_info(raw_state)
        ordered_roles = sorted(
            (role for role in merged if role != ROLE_STATE), key=lambda item: item.lower()
        )
        ordered = {role: merged[role] for role in ordered_roles}
        ordered[ROLE_STATE] = state_info
        return ordered

    @classmethod
    def merge_classify_info(
        cls,
        base_info: Mapping[str, Any] | None,
        override_info: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        merged = cls._normalize_existing_classify_info(base_info)
        if not isinstance(override_info, Mapping):
            return merged

        for role, info in override_info.items():
            if cls._clean_text(role).lower() == ROLE_STATE:
                continue
            canonical_role = cls._normalize_role_name(role)
            if not canonical_role:
                continue
            current = dict(merged.get(canonical_role) or cls._finalize_info(canonical_role))
            payload = info if isinstance(info, Mapping) else {"label": info}
            for key in ROLE_INFO_FIELDS:
                value = cls._clean_text(payload.get(key)) if isinstance(payload, Mapping) else ""
                if value:
                    current[key] = value
            merged[canonical_role] = cls._finalize_info(canonical_role, current)

        raw_state = override_info.get(ROLE_STATE) if isinstance(override_info, Mapping) else None
        state_info = dict(merged.get(ROLE_STATE) or cls._finalize_state_info())
        if isinstance(raw_state, Mapping):
            for state_name, payload in raw_state.items():
                if state_name not in state_info or not isinstance(payload, Mapping):
                    continue
                current = dict(state_info.get(state_name) or {})
                for key in STATE_INFO_FIELDS:
                    value = cls._clean_text(payload.get(key))
                    if value:
                        current[key] = value
                state_info[state_name] = current
        merged[ROLE_STATE] = cls._finalize_state_info(state_info)

        ordered_roles = sorted(
            (role for role in merged if role != ROLE_STATE), key=lambda item: item.lower()
        )
        ordered = {role: merged[role] for role in ordered_roles}
        ordered[ROLE_STATE] = merged[ROLE_STATE]
        return ordered

    @classmethod
    def normalize_classify_info(cls, raw: Mapping[str, Any] | None) -> dict[str, Any]:
        return cls._normalize_existing_classify_info(raw)

    @staticmethod
    def _clean_role_map(raw: dict[str, Any] | None) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for suffix, role in dict(raw or {}).items():
            suffix_text = str(suffix).strip()
            role_text = str(role).strip()
            if suffix_text and role_text:
                cleaned[suffix_text] = role_text
        return cleaned

    @classmethod
    def _clean_classify_info(
        cls,
        raw: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        return cls.normalize_classify_info(raw)

    @classmethod
    def _load_settings_defaults(
        cls,
        settings_file: Path | None = None,
    ) -> dict[str, str]:
        target = Path(settings_file) if settings_file else DEFAULT_CLASSIFY_SETTINGS_FILE
        try:
            payload = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
        except Exception:
            payload = {}
        script = payload.get("classify_script") if isinstance(payload, dict) else {}
        defaults = (script or {}).get("defaults") if isinstance(script, dict) else {}
        return cls._clean_role_map(defaults)

    @classmethod
    def _load_settings_classify_info(
        cls,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        target = Path(settings_file) if settings_file else DEFAULT_CLASSIFY_SETTINGS_FILE
        try:
            payload = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
        except Exception:
            payload = {}
        classify_info = payload.get("classify_info") if isinstance(payload, dict) else {}
        return cls._clean_classify_info(classify_info)

    @classmethod
    def effective_defaults(
        cls,
        defaults: dict[str, str] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, str]:
        if defaults:
            return cls._clean_role_map(defaults)
        from_settings = cls._load_settings_defaults(settings_file=settings_file)
        if from_settings:
            return from_settings
        return dict(_default_classify_script_payload()["defaults"])

    @classmethod
    def effective_classify_info(
        cls,
        classify_info: Mapping[str, Any] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        merged = cls._load_settings_classify_info(settings_file=settings_file)
        if classify_info:
            merged = cls.merge_classify_info(merged, classify_info)
        return merged

    @classmethod
    def resolve_mermaid_node_class(
        cls,
        classify_info: Mapping[str, Any],
        *,
        state_name: str | None = None,
    ) -> str:
        base_class = cls._clean_text(classify_info.get("mermaid_class")) or "module"
        if state_name:
            return f"{base_class}__{state_name}"
        return base_class

    @classmethod
    def build_mermaid_classdefs(
        cls,
        classify_info: Mapping[str, Any] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> list[str]:
        effective = cls.effective_classify_info(classify_info, settings_file=settings_file)
        state_info = dict(effective.get(ROLE_STATE) or {})
        classdefs: list[str] = []
        emitted: set[str] = set()

        def _format_classdef(class_name: str, style_map: Mapping[str, str]) -> str:
            ordered = []
            if cls._clean_text(style_map.get("fill")):
                ordered.append(f"fill:{style_map['fill']}")
            if cls._clean_text(style_map.get("stroke")):
                ordered.append(f"stroke:{style_map['stroke']}")
            if cls._clean_text(style_map.get("color")):
                ordered.append(f"color:{style_map['color']}")
            if cls._clean_text(style_map.get("font-size")):
                ordered.append(f"font-size:{style_map['font-size']}")
            return f"classDef {class_name} {','.join(ordered)};"

        for role, info in effective.items():
            if role == ROLE_STATE:
                continue
            base_class = cls._clean_text(info.get("mermaid_class")) or role.lower()
            base_style = {
                "fill": cls._clean_text(info.get("color")),
                "stroke": cls._clean_text(info.get("stroke_color")),
                "color": cls._clean_text(info.get("text_color")),
                "font-size": cls._clean_text(info.get("font_size")),
            }
            if base_class not in emitted:
                classdefs.append(_format_classdef(base_class, base_style))
                emitted.add(base_class)

            for state_name, override in state_info.items():
                combined_class = f"{base_class}__{state_name}"
                if combined_class in emitted:
                    continue
                merged_style = dict(base_style)
                # ``issue`` state is text-emphasis only: preserve base fill/stroke/font-size.
                if str(state_name).strip().lower() == STATE_ISSUE:
                    if cls._clean_text(override.get("text_color")):
                        merged_style["color"] = cls._clean_text(override.get("text_color"))
                else:
                    if cls._clean_text(override.get("color")):
                        merged_style["fill"] = cls._clean_text(override.get("color"))
                    if cls._clean_text(override.get("stroke_color")):
                        merged_style["stroke"] = cls._clean_text(override.get("stroke_color"))
                    if cls._clean_text(override.get("text_color")):
                        merged_style["color"] = cls._clean_text(override.get("text_color"))
                    if cls._clean_text(override.get("font_size")):
                        merged_style["font-size"] = cls._clean_text(override.get("font_size"))
                classdefs.append(_format_classdef(combined_class, merged_style))
                emitted.add(combined_class)

        return classdefs

    @classmethod
    def build_default_classify_script(cls) -> dict[str, Any]:
        return _default_classify_script_payload()

    @classmethod
    def normalize_classify_script(cls, raw_script: dict[str, Any] | None) -> dict[str, Any]:
        base = cls.build_default_classify_script()
        if not isinstance(raw_script, dict):
            return base

        defaults = dict(base["defaults"])
        defaults.update(cls._clean_role_map(dict(raw_script.get("defaults") or {})))

        name_keywords = dict(base["name_keywords"])
        name_keywords.update(cls._clean_role_map(dict(raw_script.get("name_keywords") or {})))

        direct_paths = {
            str(path).strip(): str(role).strip()
            for path, role in dict(raw_script.get("direct_paths") or {}).items()
            if str(path).strip() and str(role).strip()
        }
        path_patterns = {
            str(pattern).strip(): str(role).strip()
            for pattern, role in dict(raw_script.get("path_patterns") or {}).items()
            if str(pattern).strip() and str(role).strip()
        }

        types = set(base["types"])
        for value in defaults.values():
            visible = cls._visible_type_name(value)
            if visible:
                types.add(visible)
        for value in name_keywords.values():
            visible = cls._visible_type_name(value)
            if visible:
                types.add(visible)
        for value in direct_paths.values():
            visible = cls._visible_type_name(value)
            if visible:
                types.add(visible)
        for value in path_patterns.values():
            visible = cls._visible_type_name(value)
            if visible:
                types.add(visible)
        for value in list(raw_script.get("types") or []):
            visible = cls._visible_type_name(value)
            if visible:
                types.add(visible)

        return {
            "direct_paths": direct_paths,
            "name_keywords": name_keywords,
            "path_patterns": path_patterns,
            "defaults": defaults,
            "types": sorted(types),
        }

    @classmethod
    def is_plugin_module(
        cls,
        module_name: str | None = None,
        module_path: str | None = None,
    ) -> bool:
        name_text = cls._clean_text(module_name).replace("\\", "/").lower()
        path_text = cls._clean_text(module_path).replace("\\", "/").lower()
        return (
            name_text.startswith("extended_features.")
            or path_text.startswith("extended_features/")
            or "/extended_features/" in path_text
        )

    @classmethod
    def classify_role_info(
        cls,
        role: str,
        *,
        entity_type: str = "module",
        plugin: bool = False,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        entity_kind = cls._clean_text(entity_type).lower() or "module"
        raw_role = cls._clean_text(role) or ROLE_OTHER
        base_role = cls._normalize_role_name(raw_role)
        plugin_enabled = plugin or cls._is_plugin_role(raw_role)
        effective_role = ROLE_TOPIC if entity_kind == "topic" else base_role
        if entity_kind == "module" and effective_role == ROLE_OTHER:
            effective_role = ROLE_EVENT
        info = dict(
            cls.effective_classify_info(settings_file=settings_file).get(effective_role)
            or cls.build_default_classify_info()[ROLE_OTHER]
        )
        info.update(
            {
                "raw_role": raw_role,
                "base_role": base_role,
                "role": effective_role,
                "plugin": plugin_enabled,
                "display_type": f"{effective_role}({STATE_PLUGIN})" if plugin_enabled else effective_role,
                "state_info": dict(
                    (cls.effective_classify_info(settings_file=settings_file).get(ROLE_STATE) or {})
                ),
            }
        )
        return info

    @classmethod
    def classify_module(
        cls,
        module_name: str,
        defaults: dict[str, str] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> str:
        """모듈 이름의 마지막 세그먼트를 기준으로 역할을 분류합니다."""
        stem = module_name.split(".")[-1].lower() if module_name else ""
        for suffix, role in cls.effective_defaults(defaults, settings_file=settings_file).items():
            if stem.endswith(suffix):
                return role
        return ROLE_OTHER

    @classmethod
    def classify_module_info(
        cls,
        module_name: str,
        role: str | None = None,
        *,
        path: str | None = None,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        raw_role = cls._clean_text(role) or cls.classify_module(module_name, settings_file=settings_file)
        return cls.classify_role_info(
            raw_role,
            entity_type="module",
            plugin=cls.is_plugin_module(module_name, path),
            settings_file=settings_file,
        )

    @classmethod
    def classify_entity(
        cls,
        entity_type: str,
        *,
        title: str | None = None,
        meta: Mapping[str, Any] | None = None,
        role: str | None = None,
        path: str | None = None,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        payload = dict(meta or {})
        entity_kind = cls._clean_text(entity_type).lower() or "node"
        if entity_kind == "topic":
            return cls.classify_role_info(ROLE_TOPIC, entity_type="topic", settings_file=settings_file)
        if entity_kind == "module":
            module_name = cls._clean_text(title) or cls._clean_text(payload.get("module"))
            module_path = cls._clean_text(path) or cls._clean_text(payload.get("path"))
            raw_role = cls._clean_text(role or payload.get("role")) or cls.classify_module(
                module_name,
                settings_file=settings_file,
            )
            return cls.classify_role_info(
                raw_role,
                entity_type="module",
                plugin=bool(payload.get(STATE_PLUGIN)) or cls.is_plugin_module(module_name, module_path),
                settings_file=settings_file,
            )
        return {
            **cls.build_default_classify_info()[ROLE_OTHER],
            "raw_role": entity_kind,
            "base_role": entity_kind,
            "role": entity_kind,
            "plugin": False,
            "display_type": entity_kind,
        }

    @classmethod
    def display_label(
        cls,
        module_name: str,
        role: str,
        *,
        path: str | None = None,
        settings_file: Path | None = None,
    ) -> str:
        info = cls.classify_module_info(module_name, role, path=path, settings_file=settings_file)
        stem = cls._clean_text(module_name).split(".")[-1]
        nav_tag = cls._clean_text(info.get("nav_tag"))
        return f"[{nav_tag}] {stem}" if nav_tag else stem

    @classmethod
    def visible_type_name(cls, role: Any) -> str | None:
        return cls._visible_type_name(role)

    @classmethod
    def render_module_node(
        cls,
        module_id: str,
        content: str,
        module_name: str,
        *,
        role: str | None = None,
        path: str | None = None,
        settings_file: Path | None = None,
    ) -> str:
        info = cls.classify_module_info(module_name, role, path=path, settings_file=settings_file)
        node_shape = cls._clean_text(info.get("node_shape")).lower() or "rect"
        if node_shape == "subroutine":
            return f'{module_id}[["{content}"]]'
        if node_shape == "hexagon":
            return f'{module_id}{{{{"{content}"}}}}'
        return f'{module_id}["{content}"]'


def build_default_classify_script() -> dict[str, Any]:
    return Classifier.build_default_classify_script()


def build_default_classify_info() -> dict[str, Any]:
    return Classifier.build_default_classify_info()


def normalize_classify_script(raw_script: dict[str, Any] | None) -> dict[str, Any]:
    return Classifier.normalize_classify_script(raw_script)


def normalize_classify_info(raw_info: Mapping[str, Any] | None) -> dict[str, Any]:
    return Classifier.normalize_classify_info(raw_info)


def visible_type_name(role: Any) -> str | None:
    return Classifier.visible_type_name(role)


def build_mermaid_classdefs(
    classify_info: Mapping[str, Any] | None = None,
    *,
    settings_file: Path | None = None,
) -> list[str]:
    return Classifier.build_mermaid_classdefs(classify_info, settings_file=settings_file)


def resolve_mermaid_node_class(
    classify_info: Mapping[str, Any],
    *,
    state_name: str | None = None,
) -> str:
    return Classifier.resolve_mermaid_node_class(classify_info, state_name=state_name)


def classify_module(module_name: str, defaults: dict[str, str] | None = None) -> str:
    return Classifier.classify_module(module_name, defaults)


def classify_entity(
    entity_type: str,
    *,
    title: str | None = None,
    meta: Mapping[str, Any] | None = None,
    role: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    return Classifier.classify_entity(
        entity_type,
        title=title,
        meta=meta,
        role=role,
        path=path,
    )


def display_label(module_name: str, role: str, *, path: str | None = None) -> str:
    return Classifier.display_label(module_name, role, path=path)


def render_module_node(
    module_id: str,
    content: str,
    module_name: str,
    *,
    role: str | None = None,
    path: str | None = None,
) -> str:
    return Classifier.render_module_node(
        module_id,
        content,
        module_name,
        role=role,
        path=path,
    )


# ---------------------------------------------------------------------------
# CacheManager
# ---------------------------------------------------------------------------

class CacheManager:
    def __init__(
        self,
        ew_dir: Path,
        repo_root: Path,
        schema_version: str = DEFAULT_SCHEMA_VERSION,
    ):
        self.ew_dir = Path(ew_dir)
        self.repo_root = Path(repo_root)
        self.schema_version = schema_version
        self.settings_file = self.ew_dir / "settings.json"
        self.db_file = self.ew_dir / "eda_scan_store.sqlite3"
        self.repository = ScanRepository(self.db_file, self.schema_version)

    def _default_scan_paths(self) -> list[Path]:
        return [self.repo_root / "client", self.repo_root / "extended_features"]

    def _load_settings_payload(self) -> dict[str, Any]:
        if not self.settings_file.exists():
            return {}
        try:
            return json.loads(self.settings_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def load_scan_data(self, repository: Optional["ScanRepository"] = None) -> dict[str, Any] | None:
        repository = repository or self.repository
        state = repository.load_scan_state()
        if not state or state.get("cache_schema_version") != self.schema_version:
            return None
        module_mapping = repository.load_module_mapping()
        module_relations = repository.load_module_relations()
        return {
            "module_graph": {
                "modules": module_mapping,
                "relations": module_relations,
            },
            "topic_index": repository.load_cache_table("topic_index_cache"),
            "resolved_topic_index": repository.load_cache_table("resolved_topic_index_cache"),
            "summary": state.get("summary") or {},
        }

    def save_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_settings(self) -> tuple[list[Path], dict[str, str], dict[str, Any], dict[str, Any], str]:
        """settings.json에서 스캔 경로, 오버라이드, 분류 스크립트를 로드합니다."""
        payload = self._load_settings_payload()
        paths = [Path(p) for p in payload.get("scan_paths") or [] if str(p).strip()]
        overrides = dict(payload.get("module_role_overrides") or {})
        classify_script = normalize_classify_script(payload.get("classify_script"))
        classify_info = normalize_classify_info(payload.get("classify_info"))
        path_rules = str(payload.get("path_rules") or "")

        if not paths:
            paths = self._default_scan_paths()

        return paths, overrides, classify_script, classify_info, path_rules

    def save_settings(
        self,
        scan_paths: list[Path],
        module_role_overrides: dict[str, str] | None = None,
        classify_script: dict[str, Any] | None = None,
        classify_info: Mapping[str, Any] | None = None,
        path_rules: str | None = None,
    ) -> None:
        settings_payload = {
            "scan_paths": [str(p) for p in scan_paths],
            "module_role_overrides": dict(module_role_overrides or {}),
            "classify_script": normalize_classify_script(classify_script),
            "classify_info": normalize_classify_info(classify_info),
            "path_rules": str(path_rules or ""),
        }
        self.save_json(self.settings_file, settings_payload)
    
    def hash_scan_inputs(self, custom_roots: list[Path] = None) -> str:
        digest = hashlib.sha256()
        scan_roots = custom_roots or self._default_scan_paths()
        for root in scan_roots:
            if not root.exists():
                continue
            if root.is_file() and root.suffix == ".py":
                try:
                    stat = root.stat()
                    digest.update(f"{root.as_posix()}:{stat.st_size}:{stat.st_mtime_ns}".encode())
                except Exception:
                    pass
                continue
            for path in sorted(root.rglob("*.py")):
                try:
                    stat = path.stat()
                    digest.update(f"{path.as_posix()}:{stat.st_size}:{stat.st_mtime_ns}".encode())
                except Exception:
                    pass
        return digest.hexdigest()

    def save_scan_summary(self, scan_state: dict[str, Any], scan_data: dict[str, Any] = None) -> None:
        module_graph = dict((scan_data or {}).get("module_graph") or {})
        topic_index = dict((scan_data or {}).get("topic_index") or {})
        resolved_topic_index = dict((scan_data or {}).get("resolved_topic_index") or {})

        if scan_data:
            self.repository.write_summary_caches(
                topic_index=topic_index,
                resolved_topic_index=resolved_topic_index,
                module_graph=module_graph,
            )

        enriched_state = scan_state.copy()
        enriched_state.update({
            "cache_schema_version": self.schema_version,
            "generated_at": int(time.time()),
            "summary": {
                "module_count": len(module_graph.get("modules") or {}),
                "relation_count": len(module_graph.get("relations") or []),
                "topic_count": len(resolved_topic_index or topic_index),
            }
        })
        self.repository.save_scan_state(enriched_state)
        self.repository.set_metadata("last_generated_at", str(int(time.time())))

