from __future__ import annotations

import json
import fnmatch
import re
from functools import lru_cache
from itertools import chain
from pathlib import Path
from typing import Any, Iterable, Mapping

DEFAULT_SCAN_ROOTS: tuple[str, ...] = ("client", "extended_features")
SETTINGS_JSON_PATH = Path(__file__).resolve().parents[2] / "settings.json"

_ASSIGN_RE = re.compile(r'^\s*"?([^"=]+?)"?\s*=\s*\[\s*([^\]]+?)\s*\]\s*$')
_KEY_RE = re.compile(r'^\s*key\s+"?([^"=]+?)"?\s*=\s*\[\s*([^\]]+?)\s*\]\s*$', re.IGNORECASE)
_KEY_PLAIN_RE = re.compile(r'^\s*key\s+"?([^"=]+?)"?\s*=\s*([^\s#]+)\s*$', re.IGNORECASE)


def load_settings_document(settings_file: Path | None = None) -> dict[str, Any]:
    path = Path(settings_file or SETTINGS_JSON_PATH)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings_document(payload: Mapping[str, Any], settings_file: Path | None = None) -> dict[str, Any]:
    path = Path(settings_file or SETTINGS_JSON_PATH)
    merged = dict(payload or {})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged


def _normalize_scan_path(raw_path: Any, repo_root: Path) -> Path | None:
    text = str(raw_path or "").strip()
    if not text:
        return None
    candidate = Path(text)
    if candidate.is_absolute():
        return candidate.resolve()
    return (repo_root / candidate).resolve()


def _to_repo_relative_or_abs(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except Exception:
        return path.resolve().as_posix()


def _unique_scan_paths(entries: Iterable[Any] | None, repo_root: Path) -> list[Path]:
    normalized: list[Path] = []
    seen: set[str] = set()
    for raw in list(entries or []):
        resolved = _normalize_scan_path(raw, repo_root)
        if resolved is None:
            continue
        key = resolved.as_posix()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(resolved)
    if normalized:
        return normalized
    return [(repo_root / rel).resolve() for rel in DEFAULT_SCAN_ROOTS]


def serialize_scan_paths(entries: Iterable[Any] | None, repo_root: Path) -> list[str]:
    paths = _unique_scan_paths(entries, repo_root)
    return [_to_repo_relative_or_abs(path, repo_root) for path in paths]


def _settings_cache_key(settings_file: Path | None = None) -> tuple[str, int | None]:
    path = Path(settings_file or SETTINGS_JSON_PATH).resolve()
    try:
        return str(path), path.stat().st_mtime_ns
    except FileNotFoundError:
        return str(path), None


@lru_cache(maxsize=32)
def _cached_classify_payloads(cache_path: str, _mtime_ns: int | None) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = load_settings_document(Path(cache_path))
    raw_script = payload.get("classify_script")
    raw_info = payload.get("classify_info")
    return (
        dict(raw_script or {}) if isinstance(raw_script, Mapping) else {},
        dict(raw_info or {}) if isinstance(raw_info, Mapping) else {},
    )


def _raw_classify_payloads(settings_file: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    raw_script, raw_info = _cached_classify_payloads(*_settings_cache_key(settings_file))
    return dict(raw_script), dict(raw_info)


def _clean_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _strip_role_variant(role: Any) -> str:
    """Return the role name without any trailing variant suffix."""
    text = _clean_text(role)
    if not text:
        return ""
    base = text.split("(", 1)[0].strip()
    return base or text


def _state_bucket_name(raw_info: Mapping[str, Any] | None = None) -> str:
    for key in dict(raw_info or {}).keys():
        text = _clean_text(key)
        if text.lower() == "state":
            return text
    return "state"


def _hidden_role_names(state_bucket: str) -> set[str]:
    return {"exclude", state_bucket.lower()}


def _collect_role_names(
    classify_script: Mapping[str, Any] | None,
    classify_info: Mapping[str, Any] | None = None,
) -> tuple[dict[str, str], set[str], str]:
    script = dict(classify_script or {})
    info = dict(classify_info or {})
    state_bucket = _state_bucket_name(info)
    aliases: dict[str, str] = {}
    visible_roles: set[str] = set()
    has_declared_types = bool(list(script.get("types") or []))

    def register(role: Any, *, visible: bool = False) -> None:
        base = _strip_role_variant(role)
        if not base:
            return
        lowered = base.lower()
        aliases.setdefault(lowered, base)
        if visible:
            visible_roles.add(lowered)

    for role in list(script.get("types") or []):
        register(role, visible=True)
    for section in ("defaults", "direct_paths", "name_keywords", "path_patterns"):
        for role in dict(script.get(section) or {}).values():
            register(role)
    for role in info.keys():
        role_name = _clean_text(role)
        if not role_name or role_name.lower() == state_bucket.lower():
            continue
        register(role_name)
        if not has_declared_types:
            visible_roles.add(role_name.lower())

    other_role = aliases.get("other") or "Other"
    return aliases, visible_roles, other_role


def _normalize_role_name_from_aliases(role: Any, aliases: Mapping[str, str], other_role: str) -> str:
    token = _strip_role_variant(role)
    if not token:
        return other_role
    return aliases.get(token.lower(), token)


@lru_cache(maxsize=32)
def _cached_role_contract(cache_path: str, cache_mtime_ns: int | None) -> tuple[dict[str, str], frozenset[str], str, str]:
    raw_script, raw_info = _cached_classify_payloads(cache_path, cache_mtime_ns)
    aliases, visible_roles, other_role = _collect_role_names(raw_script, raw_info)
    return aliases, frozenset(visible_roles), other_role, _state_bucket_name(raw_info)


def normalize_role_name(role: Any, settings_file: Path | None = None) -> str:
    """Normalize a role name using settings_file or the repository settings.json."""
    aliases, _visible_roles, other_role, _state_bucket = _cached_role_contract(*_settings_cache_key(settings_file))
    return _normalize_role_name_from_aliases(role, aliases, other_role)


def visible_type_name(role: Any, settings_file: Path | None = None) -> str | None:
    """Return the visible role from settings_file or the repository settings.json."""
    aliases, visible_roles, other_role, state_bucket = _cached_role_contract(*_settings_cache_key(settings_file))
    visible = _normalize_role_name_from_aliases(role, aliases, other_role)
    if visible.lower() in _hidden_role_names(state_bucket):
        return None
    if visible_roles and visible.lower() not in visible_roles:
        return None
    return visible


def build_default_classify_script(settings_file: Path | None = None) -> dict[str, Any]:
    """Load and normalize the classify_script payload declared in settings.json."""
    raw_script, _raw_info = _raw_classify_payloads(settings_file)
    return normalize_classify_script_payload(raw_script)


def _normalize_role_mapping(raw_map: Mapping[Any, Any] | None) -> dict[str, str]:
    return {
        str(key).strip().replace("\\", "/"): str(value).strip()
        for key, value in dict(raw_map or {}).items()
        if str(key).strip() and str(value).strip()
    }


def normalize_classify_script_payload(
    raw_script: Mapping[str, Any] | None,
    base_script: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    source = dict(raw_script or {})
    base = dict(base_script or {})
    hidden_roles = {"exclude"}

    defaults = {
        str(k).strip(): str(v).strip()
        for k, v in dict(base.get("defaults") or {}).items()
        if str(k).strip() and str(v).strip()
    }
    defaults.update(
        {
            str(k).strip(): str(v).strip()
            for k, v in dict(source.get("defaults") or {}).items()
            if str(k).strip() and str(v).strip()
        }
    )

    name_keywords = {
        str(k).strip().lower(): str(v).strip()
        for k, v in dict(base.get("name_keywords") or {}).items()
        if str(k).strip() and str(v).strip()
    }
    name_keywords.update(
        {
            str(k).strip().lower(): str(v).strip()
            for k, v in dict(source.get("name_keywords") or {}).items()
            if str(k).strip() and str(v).strip()
        }
    )

    direct_paths = _normalize_role_mapping(base.get("direct_paths"))
    direct_paths.update(_normalize_role_mapping(source.get("direct_paths")))
    path_patterns = _normalize_role_mapping(base.get("path_patterns"))
    path_patterns.update(_normalize_role_mapping(source.get("path_patterns")))

    # Preserve base-script ordering and only append new source patterns so the
    # normalized payload keeps deterministic glob priority across reloads.
    plugin_path_patterns = list(
        dict.fromkeys(
            str(raw_pattern).strip().replace("\\", "/")
            for raw_pattern in chain(base.get("plugin_path_patterns") or [], source.get("plugin_path_patterns") or [])
            if str(raw_pattern).strip()
        )
    )

    collected_types: set[str] = set()
    aliases, visible_roles, other_role = _collect_role_names(
        {
            "types": list(base.get("types") or []) + list(source.get("types") or []),
            "defaults": defaults,
            "name_keywords": name_keywords,
            "direct_paths": direct_paths,
            "path_patterns": path_patterns,
        }
    )
    for role in (
        list(defaults.values())
        + list(name_keywords.values())
        + list(direct_paths.values())
        + list(path_patterns.values())
        + list(base.get("types") or [])
        + list(source.get("types") or [])
    ):
        visible = _normalize_role_name_from_aliases(role, aliases, other_role)
        if (
            visible
            and visible.lower() not in hidden_roles
            and (not visible_roles or visible.lower() in visible_roles)
        ):
            collected_types.add(visible)

    return {
        "direct_paths": direct_paths,
        "name_keywords": name_keywords,
        "path_patterns": path_patterns,
        "plugin_path_patterns": plugin_path_patterns,
        "defaults": defaults,
        "types": sorted(collected_types),
    }


def normalize_classify_info_payload(raw_info: Mapping[str, Any] | None) -> dict[str, Any]:
    source = dict(raw_info or {})
    normalized: dict[str, Any] = {}
    for role, value in source.items():
        role_name = str(role).strip()
        if not role_name:
            continue
        if role_name == "state" and isinstance(value, Mapping):
            normalized[role_name] = {
                str(k).strip(): {
                    str(fk).strip(): str(fv).strip()
                    for fk, fv in dict(fv_map or {}).items()
                    if str(fk).strip() and str(fv).strip()
                }
                for k, fv_map in dict(value).items()
                if str(k).strip()
            }
            continue
        payload = dict(value or {}) if isinstance(value, Mapping) else {"label": str(value)}
        normalized[role_name] = {
            str(k).strip(): str(v).strip()
            for k, v in payload.items()
            if str(k).strip() and str(v).strip()
        }
    return normalized


def parse_classify_script_texts(
    classify_script_text: str,
    defaults_script_text: str,
    *,
    base_defaults: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    parsed: dict[str, Any] = {
        "direct_paths": {},
        "name_keywords": {},
        "path_patterns": {},
        "defaults": {
            str(k).strip(): str(v).strip()
            for k, v in dict(base_defaults or {}).items()
            if str(k).strip() and str(v).strip()
        },
        "types": [],
    }

    for raw_line in (classify_script_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        key_match = _KEY_RE.match(line)
        if key_match:
            keyword, role = key_match.groups()
            parsed["name_keywords"][keyword.strip().lower()] = role.strip()
            continue

        key_plain = _KEY_PLAIN_RE.match(line)
        if key_plain:
            keyword, role = key_plain.groups()
            parsed["name_keywords"][keyword.strip().lower()] = role.strip()
            continue

        assign_match = _ASSIGN_RE.match(line)
        if not assign_match:
            continue
        lhs, role = assign_match.groups()
        lhs = lhs.strip().replace("\\", "/")
        role = role.strip()
        if any(token in lhs for token in ["*", "?", "["]):
            parsed["path_patterns"][lhs] = role
        else:
            parsed["direct_paths"][lhs] = role

    for raw_line in (defaults_script_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        assign_match = _ASSIGN_RE.match(line)
        if not assign_match:
            continue
        suffix, role = assign_match.groups()
        parsed["defaults"][suffix.strip()] = role.strip()

    return normalize_classify_script_payload(parsed, {"defaults": dict(base_defaults or {})})


def classify_module_role(
    module_name: str,
    *,
    module_path: str | None = None,
    classify_script: Mapping[str, Any] | None = None,
) -> str:
    script = normalize_classify_script_payload(classify_script)
    stem = str(module_name or "").split(".")[-1].lower()
    file_name = Path(str(module_path or "")).name.lower()
    normalized_path = str(module_path or "").replace("\\", "/").strip()
    path_parts = [part.lower() for part in Path(normalized_path).parts] if normalized_path else []

    for rule_path, role in dict(script.get("direct_paths") or {}).items():
        normalized_rule = str(rule_path).replace("\\", "/").strip()
        if normalized_rule and (
            normalized_rule == normalized_path
            or normalized_path.endswith(normalized_rule)
        ):
            return str(role)

    for keyword, role in dict(script.get("name_keywords") or {}).items():
        token = str(keyword).strip().lower()
        if not token:
            continue
        if token in stem or token in file_name:
            return str(role)
        # Also check as a directory-component name for path-based exclusions
        # (e.g. ".venv", "__pycache__", "node_modules").
        if (
            "/" not in token
            and "*" not in token
            and "?" not in token
            and normalized_path
        ):
            if token in path_parts:
                return str(role)

    for pattern, role in dict(script.get("path_patterns") or {}).items():
        token = str(pattern).strip().replace("\\", "/")
        if token and fnmatch.fnmatch(normalized_path, token):
            return str(role)

    for suffix, role in dict(script.get("defaults") or {}).items():
        token = str(suffix).strip().lower()
        if token and stem.endswith(token):
            return str(role)
    return normalize_role_name("")


def classify_script_available_types(classify_script: Mapping[str, Any] | None) -> list[str]:
    script = normalize_classify_script_payload(classify_script)
    values: set[str] = set()
    for section in ("direct_paths", "name_keywords", "path_patterns", "defaults"):
        for role in dict(script.get(section) or {}).values():
            visible = visible_type_name(role)
            if visible:
                values.add(visible)
    for role in list(script.get("types") or []):
        visible = visible_type_name(role)
        if visible:
            values.add(visible)
    return sorted(values)


def build_settings_bundle(
    *,
    repo_root: Path,
    payload: dict[str, Any] | None = None,
) -> tuple[list[Path], dict[str, str], dict[str, Any], dict[str, Any], str]:
    source = dict(payload or {})
    scan_paths = _unique_scan_paths(source.get("scan_paths"), repo_root)
    module_role_overrides = {
        str(k): str(v)
        for k, v in dict(source.get("module_role_overrides") or {}).items()
        if str(k).strip()
    }
    classify_script = normalize_classify_script_payload(source.get("classify_script") or {})
    classify_info = normalize_classify_info_payload(source.get("classify_info") or {})
    path_rules = str(source.get("path_rules") or "")
    return scan_paths, module_role_overrides, classify_script, classify_info, path_rules


def build_settings_payload(
    *,
    repo_root: Path,
    scan_paths: Iterable[Any] | None,
    module_role_overrides: Mapping[str, Any] | None,
    classify_script: Mapping[str, Any] | None,
    classify_info: Mapping[str, Any] | None,
    path_rules: str | None,
) -> dict[str, Any]:
    return {
        "scan_paths": serialize_scan_paths(scan_paths, repo_root),
        "module_role_overrides": {
            str(k): str(v)
            for k, v in dict(module_role_overrides or {}).items()
            if str(k).strip()
        },
        "classify_script": normalize_classify_script_payload(classify_script),
        "classify_info": normalize_classify_info_payload(classify_info),
        "path_rules": str(path_rules or ""),
    }


def update_settings_document(
    *,
    repo_root: Path,
    scan_paths: Iterable[Any] | None = None,
    module_role_overrides: Mapping[str, Any] | None = None,
    classify_script: Mapping[str, Any] | None = None,
    classify_info: Mapping[str, Any] | None = None,
    path_rules: str | None = None,
    settings_file: Path | None = None,
) -> dict[str, Any]:
    current = load_settings_document(settings_file)
    payload = build_settings_payload(
        repo_root=repo_root,
        scan_paths=scan_paths if scan_paths is not None else current.get("scan_paths"),
        module_role_overrides=module_role_overrides if module_role_overrides is not None else current.get("module_role_overrides"),
        classify_script=classify_script if classify_script is not None else current.get("classify_script"),
        classify_info=classify_info if classify_info is not None else current.get("classify_info"),
        path_rules=path_rules if path_rules is not None else current.get("path_rules"),
    )
    return save_settings_document(payload, settings_file=settings_file)


def build_ui_scan_roots(
    *,
    repo_root: Path,
    payload: dict[str, Any] | None = None,
) -> list[str]:
    scan_paths, _overrides, _script, _info, _rules = build_settings_bundle(
        repo_root=repo_root,
        payload=payload,
    )
    roots: list[str] = []
    for path in scan_paths:
        try:
            roots.append(path.relative_to(repo_root).as_posix())
        except Exception:
            roots.append(path.as_posix())
    return roots


def resolve_scan_store_path(event_workflow_dir: Path) -> Path:
    return Path(event_workflow_dir) / "eda_scan_store.sqlite3"


def load_classify_script(settings_file: Path | None = None) -> dict[str, Any]:
    """Load and normalize classify_script from settings.json."""
    payload = load_settings_document(settings_file)
    return normalize_classify_script_payload(dict(payload.get("classify_script") or {})) if isinstance(payload, dict) else {}


def load_classify_info(settings_file: Path | None = None) -> dict[str, Any]:
    """Load and normalize classify_info from settings.json."""
    payload = load_settings_document(settings_file)
    return normalize_classify_info_payload(dict(payload.get("classify_info") or {})) if isinstance(payload, dict) else {}
