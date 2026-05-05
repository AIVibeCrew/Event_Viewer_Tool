"""Unified classifier and display metadata helpers for Event_Workflow."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping
import fnmatch as _fnmatch

from ..settings_schema.workflow_settings import (
    SETTINGS_JSON_PATH,
    build_default_classify_script,
    classify_module_role,
    classify_script_available_types,
    load_classify_info,
    load_classify_script,
    load_settings_document,
    normalize_classify_info_payload,
    normalize_classify_script_payload,
    parse_classify_script_texts,
)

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
SETTINGS_FILE = SETTINGS_JSON_PATH


def _load_classify_script_from_settings(settings_file: Path | None = None) -> dict[str, Any]:
    return load_classify_script(settings_file)


def _load_classify_info_from_settings(settings_file: Path | None = None) -> dict[str, Any]:
    return load_classify_info(settings_file)


class Classifier:
    """Unified classifier for scanning and rendering metadata."""

    _ROLE_DEFAULTS: dict[str, str] = {
        "view": "View",
        "controller": "Controller",
        "model": "Model",
        "service": "Service",
        "management": "Management",
        "topic": "Topic",
        "event": "event",
        "other": "Other",
        "exclude": "exclude",
    }
    _STATE_DEFAULTS: dict[str, str] = {
        "issue": "issue",
        "plugin": "plugin",
        "selected": "selected",
    }
    _DEFAULT_NODE_SHAPES: dict[str, str] = {
        "view": "rect",
        "controller": "hexagon",
        "model": "subroutine",
        "service": "rect",
        "management": "rect",
        "topic": "rect",
        "event": "rect",
        "other": "rect",
    }

    def __init__(
        self,
        classify_script: dict[str, Any] | None = None,
        classify_info: dict[str, Any] | None = None,
        repo_root: Path | None = None,
    ) -> None:
        self.repo_root = Path(repo_root) if repo_root else Path(".")
        self.script_json = self._build_script_json(classify_script or {})
        self._classify_info: dict[str, Any] | None = classify_info

    @staticmethod
    def _clean_text(value: Any) -> str:
        return "" if value is None else str(value).strip()

    @staticmethod
    def _normalize_sep(value: str) -> str:
        return str(value).strip().replace("\\", "/")

    def _ensure_absolute_direct_path(self, raw_path: str) -> str:
        normalized = str(raw_path).strip().replace("/", "\\")
        candidate = Path(normalized)
        if candidate.is_absolute():
            return str(candidate)
        if any(token in normalized for token in ["*", "?", "["]):
            return normalized
        return str((self.repo_root / normalized).resolve())

    @classmethod
    def _split_role_variant(cls, role: Any) -> tuple[str, set[str]]:
        text = cls._clean_text(role)
        if not text:
            return "", set()
        base = text.split("(", 1)[0].strip()
        variants: set[str] = set()
        if "(" in text and text.endswith(")"):
            variant = text[text.index("(") + 1:-1].strip().lower()
            if variant:
                variants.add(variant)
        return base or text, variants

    @classmethod
    def _state_bucket_name(cls, settings_file: Path | None = None) -> str:
        payload = _load_classify_info_from_settings(settings_file)
        for key in payload.keys():
            if cls._clean_text(key).lower() == "state":
                return str(key)
        return "state"

    @classmethod
    def _hidden_role_names(cls, settings_file: Path | None = None) -> set[str]:
        # Use the class default directly to avoid the _role_names → type_name circular call.
        exclude_name = cls._ROLE_DEFAULTS.get("exclude", "exclude")
        return {exclude_name.lower(), cls._state_bucket_name(settings_file).lower()}

    @classmethod
    def _role_names(
        cls,
        *,
        settings_file: Path | None = None,
        include_hidden: bool = True,
    ) -> list[str]:
        script = _load_classify_script_from_settings(settings_file)
        info = _load_classify_info_from_settings(settings_file)
        hidden = cls._hidden_role_names(settings_file)
        ordered: list[str] = []
        seen: set[str] = set()

        def add(role: Any) -> None:
            base, _variants = cls._split_role_variant(role)
            if not base:
                return
            key = base.lower()
            if key in seen:
                return
            if not include_hidden and key in hidden:
                return
            seen.add(key)
            ordered.append(base)

        for role in list(script.get("types") or []):
            add(role)
        for section in ("defaults", "direct_paths", "name_keywords", "path_patterns"):
            for role in dict(script.get(section) or {}).values():
                add(role)
        state_bucket = cls._state_bucket_name(settings_file)
        for role in info.keys():
            if cls._clean_text(role) == state_bucket:
                continue
            add(role)
        add(cls._ROLE_DEFAULTS["other"])
        return ordered

    @classmethod
    def _state_names(cls, settings_file: Path | None = None) -> list[str]:
        state_bucket = cls._state_bucket_name(settings_file)
        payload = _load_classify_info_from_settings(settings_file)
        state_payload = payload.get(state_bucket) or {}
        ordered: list[str] = []
        seen: set[str] = set()
        for key in dict(state_payload).keys():
            text = cls._clean_text(key)
            if not text:
                continue
            lowered = text.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            ordered.append(text)
        for fallback in cls._STATE_DEFAULTS.values():
            if fallback.lower() not in seen:
                ordered.append(fallback)
                seen.add(fallback.lower())
        return ordered

    @classmethod
    def type_name(cls, kind: str, *, settings_file: Path | None = None) -> str:
        token = cls._clean_text(kind).lower()
        for role_name in cls._role_names(settings_file=settings_file, include_hidden=True):
            if role_name.lower() == token:
                return role_name
        return cls._ROLE_DEFAULTS.get(token, kind)

    @classmethod
    def state_name(cls, kind: str, *, settings_file: Path | None = None) -> str:
        token = cls._clean_text(kind).lower()
        for state_name in cls._state_names(settings_file=settings_file):
            if state_name.lower() == token:
                return state_name
        return cls._STATE_DEFAULTS.get(token, kind)

    @classmethod
    def normalize_role_text(cls, role: Any, *, settings_file: Path | None = None) -> str:
        base, _variants = cls._split_role_variant(role)
        if not base:
            return cls.type_name("other", settings_file=settings_file)
        aliases = {name.lower(): name for name in cls._role_names(settings_file=settings_file, include_hidden=True)}
        return aliases.get(base.lower(), base)

    @classmethod
    def _normalize_role_name(cls, role: Any, *, settings_file: Path | None = None) -> str:
        return cls.normalize_role_text(role, settings_file=settings_file)

    @classmethod
    def _visible_type_name(cls, role: Any, *, settings_file: Path | None = None) -> str | None:
        canonical_role = cls._normalize_role_name(role, settings_file=settings_file)
        if canonical_role.lower() in cls._hidden_role_names(settings_file):
            return None
        return canonical_role

    @classmethod
    def _has_plugin_variant(cls, role: Any, *, settings_file: Path | None = None) -> bool:
        _base, variants = cls._split_role_variant(role)
        return cls.state_name("plugin", settings_file=settings_file).lower() in variants

    def _build_script_json(self, data: dict[str, Any]) -> dict[str, Any]:
        normalized = normalize_classify_script_payload(data, self.build_default_classify_script())
        defaults = {
            str(suffix).strip(): str(role).strip()
            for suffix, role in dict(normalized.get("defaults") or {}).items()
            if str(suffix).strip() and str(role).strip()
        }
        name_keywords = {
            str(keyword).strip().lower(): str(role).strip()
            for keyword, role in dict(normalized.get("name_keywords") or {}).items()
            if str(keyword).strip() and str(role).strip()
        }
        return {
            "direct_paths": {
                self._normalize_sep(self._ensure_absolute_direct_path(str(path).strip())): str(role).strip()
                for path, role in dict(normalized.get("direct_paths") or {}).items()
                if str(path).strip() and str(role).strip()
            },
            "name_keywords": name_keywords,
            "path_patterns": {
                self._normalize_sep(str(pattern).strip()): str(role).strip()
                for pattern, role in dict(normalized.get("path_patterns") or {}).items()
                if str(pattern).strip() and str(role).strip()
            },
            "plugin_path_patterns": [
                self._normalize_sep(str(pattern).strip())
                for pattern in list(normalized.get("plugin_path_patterns") or [])
                if self._clean_text(pattern)
            ],
            "defaults": defaults,
            "types": list(normalized.get("types") or []),
        }

    def classify(self, module_name: str, module_path: str | None = None) -> str:
        rel_path = self._normalize_sep(module_path or "")
        abs_path = self._normalize_sep(str((self.repo_root / rel_path).resolve())) if rel_path else ""
        return classify_module_role(
            module_name,
            module_path=abs_path or rel_path,
            classify_script=self.script_json,
        )

    def available_types(self) -> list[str]:
        return classify_script_available_types(self.script_json)

    def load_script_json(self, script_json: dict[str, Any]) -> None:
        self.script_json = self._build_script_json(script_json)

    def normalize_script_json(self, script_json: dict[str, Any]) -> dict[str, Any]:
        return self._build_script_json(script_json)

    @classmethod
    def parse_script_texts(
        cls,
        classify_script_text: str,
        defaults_script_text: str,
    ) -> dict[str, Any]:
        return parse_classify_script_texts(
            classify_script_text,
            defaults_script_text,
            base_defaults=cls.build_default_classify_script().get("defaults") or {},
        )

    @classmethod
    def _default_role_payload(cls, role: str, *, settings_file: Path | None = None) -> dict[str, str]:
        default_label = cls._clean_text(role)
        return {
            "label": default_label,
            "nav_tag": default_label[:3] if default_label else "",
            "mermaid_class": default_label.lower() if default_label else "module",
            "node_shape": cls._DEFAULT_NODE_SHAPES.get(default_label.lower(), "rect"),
            "detail_css_class": default_label.lower(),
            "color": "",
            "stroke_color": "",
            "text_color": "",
            "font_size": DEFAULT_FONT_SIZE,
        }

    @classmethod
    def _finalize_info(
        cls,
        role: str,
        raw_info: Mapping[str, Any] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, str]:
        canonical_role = cls._normalize_role_name(role, settings_file=settings_file)
        default_payload = _load_classify_info_from_settings(settings_file)
        other_role = cls.type_name("other", settings_file=settings_file)
        base_info = dict(default_payload.get(canonical_role) or default_payload.get(other_role) or cls._default_role_payload(canonical_role, settings_file=settings_file))
        incoming = {
            key: cls._clean_text(value)
            for key, value in dict(raw_info or {}).items()
            if key in ROLE_INFO_FIELDS and cls._clean_text(value)
        }
        base_info.update(incoming)
        other_info = dict(default_payload.get(other_role) or cls._default_role_payload(other_role, settings_file=settings_file))
        return {
            "label": base_info.get("label") or canonical_role,
            "nav_tag": base_info.get("nav_tag", ""),
            "mermaid_class": base_info.get("mermaid_class") or canonical_role.lower() or "module",
            "node_shape": base_info.get("node_shape") or cls._DEFAULT_NODE_SHAPES.get(canonical_role.lower(), "rect"),
            "detail_css_class": base_info.get("detail_css_class", ""),
            "color": base_info.get("color") or other_info.get("color", ""),
            "stroke_color": base_info.get("stroke_color") or other_info.get("stroke_color", ""),
            "text_color": base_info.get("text_color") or other_info.get("text_color", ""),
            "font_size": base_info.get("font_size") or DEFAULT_FONT_SIZE,
        }

    @classmethod
    def _finalize_state_info(
        cls,
        raw_state: Mapping[str, Any] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, dict[str, str]]:
        defaults = dict(_load_classify_info_from_settings(settings_file).get(cls._state_bucket_name(settings_file)) or {})
        cleaned: dict[str, dict[str, str]] = {}
        for state_name in cls._state_names(settings_file=settings_file):
            merged = dict(defaults.get(state_name) or {})
            incoming = raw_state.get(state_name) if isinstance(raw_state, Mapping) else None
            if incoming is None and isinstance(raw_state, Mapping):
                for raw_key, raw_value in raw_state.items():
                    if cls._clean_text(raw_key).lower() == state_name.lower():
                        incoming = raw_value
                        break
            if isinstance(incoming, Mapping):
                for key in STATE_INFO_FIELDS:
                    value = cls._clean_text(incoming.get(key))
                    if value:
                        merged[key] = value
            cleaned[state_name] = {
                key: cls._clean_text(merged.get(key))
                for key in STATE_INFO_FIELDS
                if cls._clean_text(merged.get(key))
            }
        return cleaned

    @classmethod
    def build_default_classify_info(cls, settings_file: Path | None = None) -> dict[str, Any]:
        default_payload = _load_classify_info_from_settings(settings_file)
        state_bucket = cls._state_bucket_name(settings_file)
        cleaned = {
            role: cls._finalize_info(role, info, settings_file=settings_file)
            for role, info in default_payload.items()
            if role != state_bucket
        }
        other_role = cls.type_name("other", settings_file=settings_file)
        cleaned.setdefault(other_role, cls._finalize_info(other_role, settings_file=settings_file))
        cleaned[state_bucket] = cls._finalize_state_info(default_payload.get(state_bucket), settings_file=settings_file)
        return cleaned

    @classmethod
    def _normalize_existing_classify_info(
        cls,
        raw_info: Mapping[str, Any] | None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        state_bucket = cls._state_bucket_name(settings_file)
        base = cls.build_default_classify_info(settings_file=settings_file)
        if not isinstance(raw_info, Mapping):
            return base

        merged = {role: dict(info) for role, info in base.items() if role != state_bucket}
        for role, info in raw_info.items():
            if cls._clean_text(role).lower() == state_bucket.lower():
                continue
            canonical_role = cls._normalize_role_name(role, settings_file=settings_file)
            current = dict(merged.get(canonical_role) or cls._finalize_info(canonical_role, settings_file=settings_file))
            payload = info if isinstance(info, Mapping) else {"label": info}
            for key in ROLE_INFO_FIELDS:
                value = cls._clean_text(payload.get(key)) if isinstance(payload, Mapping) else ""
                if value:
                    current[key] = value
            merged[canonical_role] = cls._finalize_info(canonical_role, current, settings_file=settings_file)

        raw_state = raw_info.get(state_bucket) if isinstance(raw_info, Mapping) else None
        state_info = cls._finalize_state_info(raw_state, settings_file=settings_file)
        ordered_roles = sorted((role for role in merged if role != state_bucket), key=lambda item: item.lower())
        ordered = {role: merged[role] for role in ordered_roles}
        ordered[state_bucket] = state_info
        return ordered

    @classmethod
    def merge_classify_info(
        cls,
        base_info: Mapping[str, Any] | None,
        override_info: Mapping[str, Any] | None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        state_bucket = cls._state_bucket_name(settings_file)
        merged = cls._normalize_existing_classify_info(base_info, settings_file=settings_file)
        if not isinstance(override_info, Mapping):
            return merged

        for role, info in override_info.items():
            if cls._clean_text(role).lower() == state_bucket.lower():
                continue
            canonical_role = cls._normalize_role_name(role, settings_file=settings_file)
            current = dict(merged.get(canonical_role) or cls._finalize_info(canonical_role, settings_file=settings_file))
            payload = info if isinstance(info, Mapping) else {"label": info}
            for key in ROLE_INFO_FIELDS:
                value = cls._clean_text(payload.get(key)) if isinstance(payload, Mapping) else ""
                if value:
                    current[key] = value
            merged[canonical_role] = cls._finalize_info(canonical_role, current, settings_file=settings_file)

        raw_state = override_info.get(state_bucket) if isinstance(override_info, Mapping) else None
        state_info = dict(merged.get(state_bucket) or cls._finalize_state_info(settings_file=settings_file))
        if isinstance(raw_state, Mapping):
            for state_name, payload in raw_state.items():
                target_name = cls.state_name(state_name, settings_file=settings_file)
                if not isinstance(payload, Mapping):
                    continue
                current = dict(state_info.get(target_name) or {})
                for key in STATE_INFO_FIELDS:
                    value = cls._clean_text(payload.get(key))
                    if value:
                        current[key] = value
                state_info[target_name] = current
        merged[state_bucket] = cls._finalize_state_info(state_info, settings_file=settings_file)

        ordered_roles = sorted((role for role in merged if role != state_bucket), key=lambda item: item.lower())
        ordered = {role: merged[role] for role in ordered_roles}
        ordered[state_bucket] = merged[state_bucket]
        return ordered

    @classmethod
    def normalize_classify_info(cls, raw: Mapping[str, Any] | None, *, settings_file: Path | None = None) -> dict[str, Any]:
        return cls._normalize_existing_classify_info(raw, settings_file=settings_file)

    @staticmethod
    def _clean_role_map(raw: dict[str, Any] | None) -> dict[str, str]:
        return {
            str(suffix).strip(): str(role).strip()
            for suffix, role in dict(raw or {}).items()
            if str(suffix).strip() and str(role).strip()
        }

    @classmethod
    def _clean_classify_info(
        cls,
        raw: Mapping[str, Any] | None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        return cls.normalize_classify_info(raw, settings_file=settings_file)

    @classmethod
    def _load_settings_defaults(cls, settings_file: Path | None = None) -> dict[str, str]:
        payload = load_settings_document(settings_file)
        script = payload.get("classify_script") if isinstance(payload, dict) else {}
        normalized_script = normalize_classify_script_payload(script if isinstance(script, dict) else {})
        defaults = normalized_script.get("defaults") if isinstance(normalized_script, dict) else {}
        return cls._clean_role_map(defaults)

    @classmethod
    def _load_settings_classify_info(cls, settings_file: Path | None = None) -> dict[str, Any]:
        payload = load_settings_document(settings_file)
        classify_info = payload.get("classify_info") if isinstance(payload, dict) else {}
        return cls._clean_classify_info(
            normalize_classify_info_payload(classify_info if isinstance(classify_info, Mapping) else {}),
            settings_file=settings_file,
        )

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
        return dict(_load_classify_script_from_settings(settings_file).get("defaults") or {})

    @classmethod
    def effective_classify_info(
        cls,
        classify_info: Mapping[str, Any] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        merged = cls._load_settings_classify_info(settings_file=settings_file)
        if classify_info:
            merged = cls.merge_classify_info(merged, classify_info, settings_file=settings_file)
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
    def load_all_settings(cls, settings_file: Path) -> dict[str, Any]:
        payload = load_settings_document(settings_file)
        return {
            "defaults": cls.effective_defaults(settings_file=settings_file),
            "classify_info": cls.effective_classify_info(settings_file=settings_file),
            "path_rules": payload.get("path_rules", ""),
        }

    @classmethod
    def build_mermaid_classdefs(
        cls,
        classify_info: Mapping[str, Any] | None = None,
        *,
        settings_file: Path | None = None,
    ) -> list[str]:
        effective = cls.effective_classify_info(classify_info, settings_file=settings_file)
        state_bucket = cls._state_bucket_name(settings_file)
        state_info = dict(effective.get(state_bucket) or {})
        issue_state = cls.state_name("issue", settings_file=settings_file).lower()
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
            if role == state_bucket:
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
                if str(state_name).strip().lower() == issue_state:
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
    def build_default_classify_script(cls, settings_file: Path | None = None) -> dict[str, Any]:
        return build_default_classify_script(settings_file)

    @classmethod
    def normalize_classify_script(
        cls,
        raw_script: dict[str, Any] | None,
        base_script: dict[str, Any],
    ) -> dict[str, Any]:
        return normalize_classify_script_payload(raw_script, base_script)

    @classmethod
    def is_plugin_module(
        cls,
        module_name: str | None = None,
        module_path: str | None = None,
        *,
        settings_file: Path | None = None,
    ) -> bool:
        name_text = cls._clean_text(module_name).replace("\\", "/").lower()
        path_text = cls._clean_text(module_path).replace("\\", "/").lower()
        classify_script = _load_classify_script_from_settings(settings_file)
        for pattern in list(classify_script.get("plugin_path_patterns") or []):
            pat = str(pattern).replace("\\", "/").lower()
            if _fnmatch.fnmatch(name_text, pat) or _fnmatch.fnmatch(path_text, pat):
                return True
        return False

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
        raw_role = cls._clean_text(role) or cls.type_name("other", settings_file=settings_file)
        base_role = cls._normalize_role_name(raw_role, settings_file=settings_file)
        plugin_enabled = plugin or cls._has_plugin_variant(raw_role, settings_file=settings_file)
        topic_role = cls.type_name("topic", settings_file=settings_file)
        other_role = cls.type_name("other", settings_file=settings_file)
        event_role = cls.type_name("event", settings_file=settings_file)
        plugin_state = cls.state_name("plugin", settings_file=settings_file)
        state_bucket = cls._state_bucket_name(settings_file)
        effective_role = topic_role if entity_kind == "topic" else base_role
        if entity_kind == "module" and effective_role == other_role:
            effective_role = event_role
        effective_info = cls.effective_classify_info(settings_file=settings_file)
        info = dict(effective_info.get(effective_role) or cls.build_default_classify_info(settings_file=settings_file).get(other_role) or {})
        info.update(
            {
                "raw_role": raw_role,
                "base_role": base_role,
                "role": effective_role,
                "plugin": plugin_enabled,
                "display_type": f"{effective_role}({plugin_state})" if plugin_enabled else effective_role,
                "state_info": dict(effective_info.get(state_bucket) or {}),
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
        classify_script = _load_classify_script_from_settings(settings_file)
        if defaults:
            classify_script = dict(classify_script)
            classify_script["defaults"] = cls.effective_defaults(defaults, settings_file=settings_file)
        return classify_module_role(module_name, module_path=None, classify_script=classify_script)

    @classmethod
    def classify_module_info(
        cls,
        module_name: str,
        role: str | None = None,
        *,
        path: str | None = None,
        settings_file: Path | None = None,
    ) -> dict[str, Any]:
        if cls._clean_text(role):
            raw_role = cls._clean_text(role)
        else:
            raw_role = classify_module_role(
                module_name,
                module_path=path,
                classify_script=_load_classify_script_from_settings(settings_file),
            )
        return cls.classify_role_info(
            raw_role,
            entity_type="module",
            plugin=cls.is_plugin_module(module_name, path, settings_file=settings_file),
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
            return cls.classify_role_info(cls.type_name("topic", settings_file=settings_file), entity_type="topic", settings_file=settings_file)
        if entity_kind == "module":
            module_name = cls._clean_text(title) or cls._clean_text(payload.get("module"))
            module_path = cls._clean_text(path) or cls._clean_text(payload.get("path"))
            raw_role = cls._clean_text(role or payload.get("role")) or cls.classify_module(module_name, settings_file=settings_file)
            plugin_state = cls.state_name("plugin", settings_file=settings_file)
            return cls.classify_role_info(
                raw_role,
                entity_type="module",
                plugin=bool(payload.get(plugin_state)) or cls.is_plugin_module(module_name, module_path, settings_file=settings_file),
                settings_file=settings_file,
            )
        other_role = cls.type_name("other", settings_file=settings_file)
        return {
            **cls.build_default_classify_info(settings_file=settings_file).get(other_role, {}),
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
    def visible_type_name(cls, role: Any, *, settings_file: Path | None = None) -> str | None:
        return cls._visible_type_name(role, settings_file=settings_file)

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


__all__ = [
    "Classifier",
    "DEFAULT_FONT_SIZE",
    "ROLE_INFO_FIELDS",
    "SETTINGS_FILE",
    "STATE_INFO_FIELDS",
]
