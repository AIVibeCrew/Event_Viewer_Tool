# tools/user_interface_tool/Event_Workflow/settings_widget/setting/scan_pipeline.py
"""
Unified scan pipeline integrating TopicScanner and ModuleScanner.
Scans Python files for event_bus publish/subscribe sites and builds module-centric graphs.
"""
from __future__ import annotations

import ast
import fnmatch
import hashlib
import re
import json
from pathlib import Path
from typing import Any
from collections import defaultdict
from datetime import datetime
from dataclasses import asdict, dataclass

from .cach_helper import (
    CacheManager,
    Classifier,
    build_default_classify_script,
    classify_module,
    normalize_classify_script,
)
from .sqlite_repository import ScanRepository

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[5]  # Navigate up to repo root
CLIENT_ROOT = REPO_ROOT / "client"
EXTENDED_FEATURES_ROOT = REPO_ROOT / "extended_features"
TOPICS_FILE = CLIENT_ROOT / "event" / "topics.py"

TOPIC_EXPR_PATTERN = re.compile(r"Topics\.[A-Za-z0-9_.]+")


class ClassificationScriptManager:
    """Script-driven classifier with priority:
    direct path > keyword > path pattern > default suffix.
    """

    _ASSIGN_RE = re.compile(r'^\s*"?([^"=]+?)"?\s*=\s*\[\s*([^\]]+?)\s*\]\s*$')
    _KEY_RE = re.compile(r'^\s*key\s+"?([^"=]+?)"?\s*=\s*\[\s*([^\]]+?)\s*\]\s*$', re.IGNORECASE)
    _KEY_PLAIN_RE = re.compile(r'^\s*key\s+"?([^"=]+?)"?\s*=\s*([^\s#]+)\s*$', re.IGNORECASE)

    def __init__(self, repo_root: Path, script_json: dict[str, Any] | None = None) -> None:
        self.repo_root = repo_root
        self.script_json = self._normalize_script_json(script_json or {})

    @staticmethod
    def _normalize_sep(value: str) -> str:
        return str(value).strip().replace("\\", "/")

    def _normalize_script_json(self, data: dict[str, Any]) -> dict[str, Any]:
        normalized = normalize_classify_script(data)
        defaults = dict(normalized["defaults"])
        raw_defaults = normalized.get("defaults") or {}
        for suffix, role in raw_defaults.items():
            defaults[str(suffix).strip()] = str(role).strip()

        name_keywords = {"__init__.py": "exclude"}
        for k, v in dict(normalized.get("name_keywords") or {}).items():
            kk = str(k).strip().lower()
            vv = str(v).strip()
            if kk and vv:
                name_keywords[kk] = vv

        return {
            "direct_paths": {
                self._normalize_sep(self._ensure_absolute_direct_path(str(k).strip())): str(v).strip()
                for k, v in dict(normalized.get("direct_paths") or {}).items()
                if str(k).strip() and str(v).strip()
            },
            "name_keywords": name_keywords,
            "path_patterns": {
                self._normalize_sep(k): str(v).strip()
                for k, v in dict(normalized.get("path_patterns") or {}).items()
                if str(k).strip() and str(v).strip()
            },
            "defaults": defaults,
            "types": list(normalized.get("types") or []),
        }

    def _ensure_absolute_direct_path(self, raw_path: str) -> str:
        normalized = str(raw_path).strip().replace("/", "\\")
        candidate = Path(normalized)
        if candidate.is_absolute():
            return str(candidate)
        if any(token in normalized for token in ["*", "?", "["]):
            return normalized
        return str((self.repo_root / normalized).resolve())

    def load_script_json(self, script_json: dict[str, Any]) -> None:
        self.script_json = self._normalize_script_json(script_json)

    def normalize_script_json(self, script_json: dict[str, Any]) -> dict[str, Any]:
        return self._normalize_script_json(script_json)

    @classmethod
    def parse_script_texts(
        cls,
        classify_script_text: str,
        defaults_script_text: str,
    ) -> dict[str, Any]:
        parsed: dict[str, Any] = {
            "direct_paths": {},
            "name_keywords": {},
            "path_patterns": {},
            "defaults": dict(build_default_classify_script()["defaults"]),
            "types": [],
        }

        for raw_line in (classify_script_text or "").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue

            key_match = cls._KEY_RE.match(line)
            if key_match:
                keyword, role = key_match.groups()
                parsed["name_keywords"][keyword.strip().lower()] = role.strip()
                continue

            key_plain_match = cls._KEY_PLAIN_RE.match(line)
            if key_plain_match:
                keyword, role = key_plain_match.groups()
                parsed["name_keywords"][keyword.strip().lower()] = role.strip()
                continue

            assign_match = cls._ASSIGN_RE.match(line)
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
            assign_match = cls._ASSIGN_RE.match(line)
            if not assign_match:
                continue
            suffix, role = assign_match.groups()
            parsed["defaults"][suffix.strip()] = role.strip()

        auto_types: set[str] = set()
        for value in parsed["defaults"].values():
            visible = Classifier.visible_type_name(value)
            if visible:
                auto_types.add(visible)
        for value in parsed["direct_paths"].values():
            visible = Classifier.visible_type_name(value)
            if visible:
                auto_types.add(visible)
        for value in parsed["name_keywords"].values():
            visible = Classifier.visible_type_name(value)
            if visible:
                auto_types.add(visible)
        for value in parsed["path_patterns"].values():
            visible = Classifier.visible_type_name(value)
            if visible:
                auto_types.add(visible)
        parsed["types"] = sorted(auto_types)
        return parsed

    def classify(self, module_name: str, module_path: str | None = None) -> str:
        stem = module_name.split(".")[-1].lower() if module_name else ""
        file_name = Path(module_path).name.lower() if module_path else ""
        rel_path = self._normalize_sep(module_path or "")
        abs_path = self._normalize_sep(str((self.repo_root / rel_path).resolve())) if rel_path else ""

        for rule_path, role in self.script_json["direct_paths"].items():
            normalized_rule = self._normalize_sep(rule_path)
            if normalized_rule and (
                normalized_rule == rel_path
                or normalized_rule == abs_path
                or rel_path.endswith(normalized_rule)
            ):
                return role

        for keyword, role in self.script_json["name_keywords"].items():
            if keyword and (keyword in stem or keyword in file_name):
                return role

        for pattern, role in self.script_json["path_patterns"].items():
            normalized_pattern = self._normalize_sep(pattern)
            if normalized_pattern and (
                fnmatch.fnmatch(rel_path, normalized_pattern)
                or fnmatch.fnmatch(abs_path, normalized_pattern)
            ):
                return role

        for suffix, role in self.script_json["defaults"].items():
            if stem.endswith(str(suffix).lower()):
                return role
        return "Other"

    def available_types(self) -> list[str]:
        values: set[str] = set()
        for section in ("direct_paths", "name_keywords", "path_patterns", "defaults"):
            for raw_role in self.script_json.get(section, {}).values():
                visible = Classifier.visible_type_name(raw_role)
                if visible:
                    values.add(visible)
        for raw_role in self.script_json.get("types", []):
            visible = Classifier.visible_type_name(raw_role)
            if visible:
                values.add(visible)
        return sorted(values)


# ---------------------------------------------------------------------------
# Dataclasses (from TopicScanner)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PublishSite:
    topic: str
    topic_expr: str
    resolved_topic: str | None
    module: str
    path: str
    line: int
    text: str


@dataclass(frozen=True)
class SubscribeSite:
    topic: str
    topic_expr: str
    resolved_topic: str | None
    module: str
    path: str
    line: int
    handler: str
    wildcard: bool
    has_filter: bool
    text: str


@dataclass(frozen=True)
class FileScanResult:
    module: str
    path: str
    module_payload: dict[str, Any]
    publish_sites: tuple[PublishSite, ...]
    subscribe_sites: tuple[SubscribeSite, ...]


# ---------------------------------------------------------------------------
# Helper Functions (from TopicScanner)
# ---------------------------------------------------------------------------

def _repo_relative(path: Path, repo_root: Path = REPO_ROOT) -> str:
    return path.relative_to(repo_root).as_posix()


def _module_from_path(path: Path, repo_root: Path = REPO_ROOT) -> str:
    return ".".join(path.relative_to(repo_root).with_suffix("").parts)


def _expr_text(src: str, node: ast.AST | None) -> str:
    if node is None:
        return ""
    raw = ast.get_source_segment(src, node) or ""
    import textwrap
    return textwrap.dedent(raw.expandtabs(4)).strip()


def _dedupe(items: list) -> list:
    seen: set = set()
    result = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def _serialize_sites(items: list) -> list[dict[str, Any]]:
    ordered = sorted(
        _dedupe(items),
        key=lambda item: (
            item.module,
            item.path,
            item.line,
            getattr(item, "handler", ""),
            item.topic_expr,
        ),
    )
    return [asdict(item) for item in ordered]


def _call_name(func: ast.AST) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _unique_list(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _unique_dicts(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for value in values:
        key = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _module_group(module_name: str) -> str:
    parts = [p for p in str(module_name).split(".") if p]
    if len(parts) >= 3:
        return ".".join(parts[:3])
    return ".".join(parts) if parts else "other"


def _ensure_module(
    modules: dict[str, dict[str, Any]],
    module_name: str,
    *,
    path: str | None = None,
    script_manager: ClassificationScriptManager | None = None,
) -> dict[str, Any]:
    entry = modules.get(module_name)
    if entry is None:
        role = script_manager.classify(module_name, path) if script_manager else classify_module(module_name)
        entry = {
            "module": module_name,
            "path": path,
            "group": _module_group(module_name),
            "role": role,
            "publishes": [],
            "subscribes": [],
            "publish_locations": [],
            "subscribe_locations": [],
            "runtime_publishes": [],
            "runtime_subscribes": [],
            "runtime_issue_codes": [],
            "runtime_issue_count": 0,
            "upstream_modules": [],
            "upstream_topics": [],
            "downstream_modules": [],
            "downstream_topics": [],
            "impact_score": 0,
            "publish_count": 0,
            "subscribe_count": 0,
            "runtime_publish_count": 0,
            "runtime_subscribe_count": 0,
        }
        modules[module_name] = entry
    elif path and not entry.get("path"):
        entry["path"] = path
    return entry


def _resolved_topics(module_info: dict[str, Any], field: str, fallback: str) -> list[str]:
    values = module_info.get(field) or module_info.get(fallback) or []
    return _unique_list([str(v) for v in values if v])


def _serialize_site_dicts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        _unique_dicts(items),
        key=lambda item: (
            str(item.get("module") or ""),
            str(item.get("path") or ""),
            int(item.get("line") or 0),
            str(item.get("handler") or ""),
            str(item.get("topic_expr") or ""),
        ),
    )
    return ordered


def _build_topic_indexes_from_module_mapping(
    module_mapping: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    topic_index: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"resolved_topics": set(), "publishers": [], "subscribers": []}
    )
    resolved_index: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"topic_aliases": set(), "publishers": [], "subscribers": []}
    )

    for module_info in module_mapping.values():
        if not isinstance(module_info, dict):
            continue
        for site in module_info.get("subscribe_locations") or []:
            if not isinstance(site, dict):
                continue
            topic = str(site.get("topic") or site.get("resolved_topic") or "").strip()
            resolved = str(site.get("resolved_topic") or "").strip() or None
            if not topic:
                continue
            bucket = topic_index[topic]
            if resolved:
                bucket["resolved_topics"].add(resolved)
            bucket["subscribers"].append(site)
            if resolved:
                resolved_bucket = resolved_index[resolved]
                resolved_bucket["topic_aliases"].add(topic)
                resolved_bucket["subscribers"].append(site)

        for site in module_info.get("publish_locations") or []:
            if not isinstance(site, dict):
                continue
            topic = str(site.get("topic") or site.get("resolved_topic") or "").strip()
            resolved = str(site.get("resolved_topic") or "").strip() or None
            if not topic:
                continue
            bucket = topic_index[topic]
            if resolved:
                bucket["resolved_topics"].add(resolved)
            bucket["publishers"].append(site)
            if resolved:
                resolved_bucket = resolved_index[resolved]
                resolved_bucket["topic_aliases"].add(topic)
                resolved_bucket["publishers"].append(site)

    serialized_topic_index = {
        topic_name: {
            "resolved_topics": sorted(info["resolved_topics"]),
            "publishers": _serialize_site_dicts(info["publishers"]),
            "subscribers": _serialize_site_dicts(info["subscribers"]),
        }
        for topic_name, info in topic_index.items()
    }
    serialized_resolved_index = {
        topic_name: {
            "topic_aliases": sorted(info["topic_aliases"]),
            "publishers": _serialize_site_dicts(info["publishers"]),
            "subscribers": _serialize_site_dicts(info["subscribers"]),
        }
        for topic_name, info in resolved_index.items()
    }
    return serialized_topic_index, serialized_resolved_index


def _build_topic_health_summary(topic_index: dict[str, dict[str, Any]]) -> dict[str, Any]:
    issues_by_topic: dict[str, list[dict[str, Any]]] = {}
    incomplete = 0
    publisher_only = 0
    subscriber_only = 0

    for topic_name, info in sorted(topic_index.items()):
        publishers = len(info.get("publishers") or [])
        subscribers = len(info.get("subscribers") or [])
        topic_issues: list[dict[str, Any]] = []

        if publishers > 0 and subscribers == 0:
            publisher_only += 1
            incomplete += 1
            topic_issues.append(
                {
                    "kind": "incomplete_flow",
                    "direction": "publisher_only",
                    "pub_count": publishers,
                    "sub_count": subscribers,
                }
            )
        elif subscribers > 0 and publishers == 0:
            subscriber_only += 1
            incomplete += 1
            topic_issues.append(
                {
                    "kind": "incomplete_flow",
                    "direction": "subscriber_only",
                    "pub_count": publishers,
                    "sub_count": subscribers,
                }
            )

        if topic_issues:
            issues_by_topic[topic_name] = topic_issues

    return {
        "summary": {
            "counts": {
                "topic_count": len(topic_index),
                "incomplete_flow": incomplete,
                "publisher_only": publisher_only,
                "subscriber_only": subscriber_only,
            }
        },
        "issues_by_topic": issues_by_topic,
    }


# ---------------------------------------------------------------------------
# InternalTopicScanner (integrated from TopicScanner)
# ---------------------------------------------------------------------------

class InternalTopicScanner:
    """Scans Python files for publish/subscribe call sites (integrated TopicScanner)."""

    def __init__(
        self,
        repo_root: Path = REPO_ROOT,
        client_root: Path = CLIENT_ROOT,
        topics_file: Path = TOPICS_FILE,
        extra_scan_roots: list[Path] | None = None,
    ) -> None:
        self._repo_root = repo_root
        self._client_root = client_root
        self._topics_file = topics_file
        if extra_scan_roots is not None:
            self._extra_scan_roots: list[Path] = list(extra_scan_roots)
        else:
            ext_root = repo_root / "extended_features"
            self._extra_scan_roots = [ext_root] if ext_root.exists() else []

    def _iter_py_files(self, custom_roots: list[Path] | None = None, include_tests: bool = False):
        """반복자: Python 파일 순회"""
        roots = custom_roots or ([self._client_root] + self._extra_scan_roots)
        seen_paths: set[Path] = set()
        for root in roots:
            if not root.exists():
                continue
            if root.is_file():
                if root.suffix == ".py" and root not in seen_paths:
                    seen_paths.add(root)
                    yield root
                continue
            for path in root.rglob("*.py"):
                if "__pycache__" in path.parts:
                    continue
                if not include_tests and {"test", "tests"}.intersection(path.parts):
                    continue
                if path in seen_paths:
                    continue
                seen_paths.add(path)
                yield path

    def iter_py_files(self, custom_roots: list[Path] | None = None, include_tests: bool = False):
        yield from self._iter_py_files(custom_roots=custom_roots, include_tests=include_tests)

    def build_topics_map(self) -> dict[str, str]:
        """Topics.py에서 상수 맵 구축"""
        src = self._topics_file.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(src)
        mapping: dict[str, str] = {}

        def resolve_str(node: ast.AST) -> str | None:
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
            if isinstance(node, ast.Name):
                return mapping.get(f"Topics.{node.id}")
            if isinstance(node, ast.Attribute):
                text = _expr_text(src, node)
                if text.startswith("Topics."):
                    return mapping.get(text)
            return None

        class _Visitor(ast.NodeVisitor):
            def __init__(self) -> None:
                self.stack: list[str] = ["Topics"]

            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                self.stack.append(node.name)
                self.generic_visit(node)
                self.stack.pop()

            def visit_Assign(self, node: ast.Assign) -> None:
                if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                    return
                value = resolve_str(node.value)
                if value is None:
                    return
                key = ".".join(self.stack + [node.targets[0].id]).replace("Topics.Topics.", "Topics.")
                mapping[key] = value

        _Visitor().visit(tree)
        return mapping

    def _build_module_constants(
        self, tree: ast.AST, src: str, topic_constants: dict[str, str]
    ) -> dict[str, tuple[str | None, str]]:
        """모듈 수준의 상수 맵 구축"""
        constants: dict[str, tuple[str | None, str]] = {}
        for node in getattr(tree, "body", []):
            if not isinstance(node, ast.Assign):
                continue
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                continue
            name = node.targets[0].id
            if not (name.isupper() or name.endswith("_TOPIC") or name.endswith("_TOPICS")):
                continue
            resolved, expr = self._resolve_topic_ref(node.value, topic_constants, src, constants)
            if expr.startswith("Topics.") or resolved is not None:
                constants[name] = (resolved, expr)
        return constants

    def _resolve_topic_ref(
        self,
        node: ast.AST,
        topic_constants: dict[str, str],
        src: str,
        module_constants: dict[str, tuple[str | None, str]] | None = None,
    ) -> tuple[str | None, str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value, node.value
        text = _expr_text(src, node)
        if text.startswith("Topics."):
            return topic_constants.get(text), text
        if isinstance(node, ast.Name) and module_constants and node.id in module_constants:
            return module_constants[node.id]
        return None, text

    def _resolve_topic_refs(
        self,
        node: ast.AST,
        topic_constants: dict[str, str],
        src: str,
        module_constants: dict[str, tuple[str | None, str]] | None = None,
    ) -> list[tuple[str | None, str]]:
        resolved, expr = self._resolve_topic_ref(node, topic_constants, src, module_constants)
        matches = TOPIC_EXPR_PATTERN.findall(expr)
        if matches:
            return [(topic_constants.get(m), m) for m in _dedupe(matches)]
        return [(resolved, expr)]

    @staticmethod
    def _has_topic_ref(resolved: str | None, expr: str) -> bool:
        return expr.startswith("Topics.") or resolved is not None

    @staticmethod
    def _display_topic(expr: str, resolved: str | None) -> str:
        if expr.startswith("Topics."):
            return expr
        return resolved or expr

    def _iter_dict_topics(
        self, node: ast.Dict, topic_constants: dict[str, str], src: str,
        module_constants: dict[str, tuple[str | None, str]],
    ):
        for key_node, val_node in zip(node.keys, node.values):
            if isinstance(key_node, ast.Constant) and key_node.value == "topic":
                yield from self._resolve_topic_refs(val_node, topic_constants, src, module_constants)

    def _build_publish_sites(
        self, node: ast.Call, call_name: str, module: str, rel_path: str, src: str,
        topic_constants: dict[str, str], module_constants: dict[str, tuple[str | None, str]],
    ) -> list[PublishSite]:
        refs: list[tuple[str | None, str]] = []
        for arg in node.args:
            if isinstance(arg, ast.Dict):
                refs.extend(self._iter_dict_topics(arg, topic_constants, src, module_constants))
        for kw in node.keywords:
            if kw.arg == "topic":
                refs.extend(self._resolve_topic_refs(kw.value, topic_constants, src, module_constants))
        if call_name in {"publish", "_publish"} and node.args and not isinstance(node.args[0], ast.Dict):
            refs.extend(self._resolve_topic_refs(node.args[0], topic_constants, src, module_constants))

        sites: list[PublishSite] = []
        for resolved, expr in refs:
            if not self._has_topic_ref(resolved, expr):
                continue
            sites.append(
                PublishSite(
                    topic=self._display_topic(expr, resolved),
                    topic_expr=expr,
                    resolved_topic=resolved,
                    module=module,
                    path=rel_path,
                    line=getattr(node, "lineno", 0),
                    text=_expr_text(src, node),
                )
            )
        return _dedupe(sites)

    def _analyze_function_scope(self, func_node: ast.FunctionDef | ast.AsyncFunctionDef, src: str, topic_constants: dict[str, str]) -> dict[str, list[tuple[str | None, str]]]:
        """함수 내에서 Topics 상수 추적"""
        local_vars: dict[str, list[tuple[str | None, str]]] = defaultdict(list)
        for node in ast.walk(func_node):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        if isinstance(node.value, ast.List):
                            for elt in node.value.elts:
                                refs = self._resolve_topic_refs(elt, topic_constants, src)
                                local_vars[target.id].extend([r for r in refs if r[1].startswith("Topics.")])
                        else:
                            refs = self._resolve_topic_refs(node.value, topic_constants, src)
                            local_vars[target.id].extend([r for r in refs if r[1].startswith("Topics.")])
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "append":
                if isinstance(node.func.value, ast.Name):
                    var_name = node.func.value.id
                    for arg in node.args:
                        refs = self._resolve_topic_refs(arg, topic_constants, src)
                        local_vars[var_name].extend([r for r in refs if r[1].startswith("Topics.")])
            elif isinstance(node, ast.For) and isinstance(node.iter, ast.Name):
                iter_var = node.iter.id
                if iter_var in local_vars:
                    if isinstance(node.target, ast.Name):
                        local_vars[node.target.id].extend(local_vars[iter_var])
                    elif isinstance(node.target, ast.Tuple):
                        if len(node.target.elts) > 0 and isinstance(node.target.elts[0], ast.Name):
                            local_vars[node.target.elts[0].id].extend(local_vars[iter_var])
        return local_vars

    def _build_subscribe_sites(
        self, node: ast.Call, module: str, rel_path: str, src: str,
        topic_constants: dict[str, str], 
        module_constants: dict[str, tuple[str | None, str]],
        local_context: dict[str, list[tuple[str | None, str]]] | None = None
    ) -> list[SubscribeSite]:
        if len(node.args) < 1:
            return []
        
        sites: list[SubscribeSite] = []
        topic_node = node.args[0]
        refs = self._resolve_topic_refs(topic_node, topic_constants, src, module_constants)
        
        if isinstance(topic_node, ast.Name) and local_context and topic_node.id in local_context:
            refs.extend(local_context[topic_node.id])

        for resolved, expr in _dedupe(refs):
            if not self._has_topic_ref(resolved, expr):
                continue
            
            runtime_topic = resolved or expr
            handler_text = _expr_text(src, node.args[1]) if len(node.args) > 1 else "<unknown>"
            
            sites.append(
                SubscribeSite(
                    topic=self._display_topic(expr, resolved),
                    topic_expr=expr,
                    resolved_topic=resolved,
                    module=module,
                    path=rel_path,
                    line=getattr(node, "lineno", 0),
                    handler=handler_text,
                    wildcard="*" in runtime_topic,
                    has_filter=len(node.args) >= 3 or any(k.arg == "event_filter" for k in node.keywords),
                    text=_expr_text(src, node),
                )
            )
        return _dedupe(sites)

    def scan_file(
        self,
        path: Path,
        *,
        topic_constants: dict[str, str] | None = None,
    ) -> FileScanResult | None:
        topic_constants = topic_constants or self.build_topics_map()
        src = path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            return None

        module_constants = self._build_module_constants(tree, src, topic_constants)
        function_contexts = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function_contexts[node] = self._analyze_function_scope(node, src, topic_constants)

        module = _module_from_path(path, self._repo_root)
        rel_path = _repo_relative(path, self._repo_root)
        pub_sites: list[PublishSite] = []
        sub_sites: list[SubscribeSite] = []

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue

            current_ctx = None
            for func_node, ctx in function_contexts.items():
                if any(n == node for n in ast.walk(func_node)):
                    current_ctx = ctx
                    break

            name = _call_name(node.func)
            if name in {"subscribe", "_subscribe"}:
                sub_sites.extend(
                    self._build_subscribe_sites(node, module, rel_path, src, topic_constants, module_constants, current_ctx)
                )
            elif name in {"publish", "_publish"}:
                pub_sites.extend(
                    self._build_publish_sites(node, name, module, rel_path, src, topic_constants, module_constants)
                )

        pub_sites = _dedupe(pub_sites)
        sub_sites = _dedupe(sub_sites)
        module_payload = {
            "module": module,
            "path": rel_path,
            "subscribes": sorted({site.topic for site in sub_sites}),
            "subscribes_resolved": sorted({site.resolved_topic for site in sub_sites if site.resolved_topic}),
            "publishes": sorted({site.topic for site in pub_sites}),
            "publishes_resolved": sorted({site.resolved_topic for site in pub_sites if site.resolved_topic}),
            "subscribe_locations": _serialize_sites(sub_sites),
            "publish_locations": _serialize_sites(pub_sites),
        }
        return FileScanResult(
            module=module,
            path=rel_path,
            module_payload=module_payload,
            publish_sites=tuple(pub_sites),
            subscribe_sites=tuple(sub_sites),
        )

    def aggregate_scan_results(
        self,
        file_results: list[FileScanResult],
    ) -> tuple[
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
    ]:
        module_mapping = {
            result.module: result.module_payload
            for result in sorted(file_results, key=lambda item: item.module)
        }
        topic_index, resolved_index = _build_topic_indexes_from_module_mapping(module_mapping)
        return module_mapping, topic_index, resolved_index

    def scan(
        self, custom_roots: list[Path] | None = None, include_tests: bool = False
    ) -> tuple[
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
        dict[str, dict[str, Any]],
    ]:
        topic_constants = self.build_topics_map()
        file_results: list[FileScanResult] = []
        for path in self._iter_py_files(custom_roots=custom_roots, include_tests=include_tests):
            result = self.scan_file(path, topic_constants=topic_constants)
            if result is not None:
                file_results.append(result)
        return self.aggregate_scan_results(file_results)


# ---------------------------------------------------------------------------
# InternalModuleScanner (integrated from ModuleScanner)
# ---------------------------------------------------------------------------

class InternalModuleScanner:
    """Builds module-centric event graph (integrated ModuleScanner)."""

    def __init__(self, script_manager: ClassificationScriptManager | None = None) -> None:
        self._script_manager = script_manager

    def build_module_graph(
        self,
        module_mapping: dict[str, Any],
        runtime_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """모듈 그래프 구축 및 반환"""
        modules: dict[str, dict[str, Any]] = {}
        topic_to_publishers: dict[str, set[str]] = defaultdict(set)
        topic_to_subscribers: dict[str, set[str]] = defaultdict(set)
        topic_issue_codes: dict[str, list[str]] = {}

        # --- Static mapping ---
        for mod_name, mod_info in sorted(module_mapping.items()):
            if not isinstance(mod_info, dict):
                continue
            role_name = (
                self._script_manager.classify(mod_name, mod_info.get("path"))
                if self._script_manager
                else "Other"
            )
            if str(role_name).strip().lower() == "exclude":
                continue
            entry = _ensure_module(modules, mod_name, path=mod_info.get("path"), script_manager=self._script_manager)
            entry["publishes"] = _resolved_topics(mod_info, "publishes_resolved", "publishes")
            entry["subscribes"] = _resolved_topics(mod_info, "subscribes_resolved", "subscribes")
            entry["publish_locations"] = _unique_dicts(list(mod_info.get("publish_locations") or []))
            entry["subscribe_locations"] = _unique_dicts(list(mod_info.get("subscribe_locations") or []))
            for topic in entry["publishes"]:
                topic_to_publishers[topic].add(mod_name)
            for topic in entry["subscribes"]:
                topic_to_subscribers[topic].add(mod_name)

        # --- Runtime overlay ---
        for topic_entry in (runtime_report or {}).get("topics", []):
            if not isinstance(topic_entry, dict):
                continue
            topic_name = str(topic_entry.get("topic") or "").strip()
            if not topic_name:
                continue
            issue_codes = _unique_list(
                [str(i.get("code")) for i in (topic_entry.get("issues") or []) if isinstance(i, dict) and i.get("code")]
            )
            topic_issue_codes[topic_name] = issue_codes

            for publisher in topic_entry.get("publishers") or []:
                if not isinstance(publisher, dict) or not publisher.get("module"):
                    continue
                mod_name = str(publisher["module"])
                role_name = (
                    self._script_manager.classify(mod_name, publisher.get("path"))
                    if self._script_manager
                    else "Other"
                )
                if str(role_name).strip().lower() == "exclude":
                    continue
                entry = _ensure_module(modules, mod_name, path=publisher.get("path"), script_manager=self._script_manager)
                entry["runtime_publishes"] = _unique_list(entry["runtime_publishes"] + [topic_name])
                entry["runtime_issue_codes"] = _unique_list(entry["runtime_issue_codes"] + issue_codes)
                entry["runtime_issue_count"] += sum(
                    int(i.get("count", 0)) for i in (topic_entry.get("issues") or []) if isinstance(i, dict)
                )
                topic_to_publishers[topic_name].add(mod_name)

            raw_subs = topic_entry.get("subscribers") or {}
            runtime_subs: list[dict[str, Any]] = []
            if isinstance(raw_subs, dict):
                runtime_subs.extend(raw_subs.get("exact") or [])
                runtime_subs.extend(raw_subs.get("wildcard") or [])
            else:
                runtime_subs.extend(raw_subs)

            for subscriber in runtime_subs:
                if not isinstance(subscriber, dict) or not subscriber.get("module"):
                    continue
                mod_name = str(subscriber["module"])
                role_name = (
                    self._script_manager.classify(mod_name, subscriber.get("path"))
                    if self._script_manager
                    else "Other"
                )
                if str(role_name).strip().lower() == "exclude":
                    continue
                entry = _ensure_module(modules, mod_name, path=subscriber.get("path"), script_manager=self._script_manager)
                entry["runtime_subscribes"] = _unique_list(entry["runtime_subscribes"] + [topic_name])
                entry["runtime_issue_codes"] = _unique_list(entry["runtime_issue_codes"] + issue_codes)
                entry["runtime_issue_count"] += sum(
                    int(i.get("count", 0)) for i in (topic_entry.get("issues") or []) if isinstance(i, dict)
                )
                topic_to_subscribers[topic_name].add(mod_name)

        # --- Relations ---
        relation_topics: dict[tuple[str, str], set[str]] = defaultdict(set)
        relation_issue_codes: dict[tuple[str, str], set[str]] = defaultdict(set)
        for topic_name in sorted(set(topic_to_publishers) | set(topic_to_subscribers)):
            for source in sorted(topic_to_publishers.get(topic_name, set())):
                for target in sorted(topic_to_subscribers.get(topic_name, set())):
                    if source == target:
                        continue
                    key = (source, target)
                    relation_topics[key].add(topic_name)
                    relation_issue_codes[key].update(topic_issue_codes.get(topic_name, []))

        relations: list[dict[str, Any]] = []
        for (source, target), topics in sorted(relation_topics.items()):
            issues = sorted(relation_issue_codes.get((source, target), set()))
            relations.append(
                {
                    "source": source,
                    "target": target,
                    "topics": sorted(topics),
                    "weight": len(topics),
                    "issue_codes": issues,
                    "issue_count": len(issues),
                }
            )

        # --- Finalise module entries ---
        group_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"modules": 0, "publishes": 0, "subscribes": 0})
        for mod_name, entry in sorted(modules.items()):
            combined_pub = _unique_list(entry["publishes"] + entry["runtime_publishes"])
            combined_sub = _unique_list(entry["subscribes"] + entry["runtime_subscribes"])
            entry["publishes"] = combined_pub
            entry["subscribes"] = combined_sub
            entry["upstream_topics"] = list(combined_sub)
            entry["downstream_topics"] = list(combined_pub)
            up_mods: list[str] = []
            for topic in combined_sub:
                up_mods.extend(sorted(topic_to_publishers.get(topic, set()) - {mod_name}))
            dn_mods: list[str] = []
            for topic in combined_pub:
                dn_mods.extend(sorted(topic_to_subscribers.get(topic, set()) - {mod_name}))
            entry["upstream_modules"] = _unique_list(up_mods)
            entry["downstream_modules"] = _unique_list(dn_mods)
            entry["publish_count"] = len(combined_pub)
            entry["subscribe_count"] = len(combined_sub)
            entry["runtime_publish_count"] = len(entry["runtime_publishes"])
            entry["runtime_subscribe_count"] = len(entry["runtime_subscribes"])
            entry["runtime_issue_codes"] = _unique_list(entry["runtime_issue_codes"])
            entry["impact_score"] = (
                len(entry["downstream_topics"])
                + len(entry["downstream_modules"])
                + len(entry["upstream_topics"])
                + len(entry["upstream_modules"])
            )
            bucket = group_counts[entry["group"]]
            bucket["modules"] += 1
            bucket["publishes"] += entry["publish_count"]
            bucket["subscribes"] += entry["subscribe_count"]

        ranked = sorted(
            modules.values(),
            key=lambda e: (
                -int(e.get("impact_score", 0)),
                -(int(e.get("publish_count", 0)) + int(e.get("subscribe_count", 0))),
                e.get("module", ""),
            ),
        )
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "summary": {
                "module_count": len(modules),
                "relation_count": len(relations),
                "runtime_topic_count": len((runtime_report or {}).get("topics") or []),
                "issue_module_count": sum(1 for e in modules.values() if e.get("runtime_issue_codes")),
                "selection_hint_modules": [e["module"] for e in ranked[:8]],
                "module_groups": [
                    {"name": name, **counts}
                    for name, counts in sorted(
                        group_counts.items(), key=lambda kv: (-kv[1]["modules"], kv[0])
                    )
                ],
            },
            "modules": {name: modules[name] for name in sorted(modules)},
            "relations": relations,
        }


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------

class ScanPipeline:
    """통합 스캔 파이프라인"""

    def __init__(self, repo_root: Path, cache_mgr: CacheManager, classify_script_json: dict[str, Any] | None = None):
        self.repo_root = repo_root
        self.cache_mgr = cache_mgr
        self.script_manager = ClassificationScriptManager(repo_root, classify_script_json)
        self.client_root = repo_root / "client"
        self.extended_features_root = repo_root / "extended_features"
        self.topics_file = self.client_root / "event" / "topics.py"
        extra_roots = [self.extended_features_root] if self.extended_features_root.exists() else []
        self.repository = ScanRepository(self.cache_mgr.db_file, self.cache_mgr.schema_version)
        self._topic_scanner = InternalTopicScanner(
            repo_root=repo_root,
            client_root=self.client_root,
            topics_file=self.topics_file,
            extra_scan_roots=extra_roots,
        )
        self._module_scanner = InternalModuleScanner(self.script_manager)

    def update_classify_script(self, classify_script_json: dict[str, Any]) -> None:
        self.script_manager.load_script_json(classify_script_json)

    def _normalize_scan_roots(self, custom_paths: list[Path] | None) -> list[Path]:
        roots = custom_paths or [self.client_root, self.extended_features_root]
        normalized: list[Path] = []
        seen: set[str] = set()
        for raw in roots:
            path = Path(raw).resolve()
            key = path.as_posix()
            if key in seen:
                continue
            seen.add(key)
            normalized.append(path)
        return normalized

    def _scan_roots_signature(self, roots: list[Path]) -> str:
        payload = json.dumps([path.as_posix() for path in roots], ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _collect_scan_files(self, scan_roots: list[Path]) -> dict[str, dict[str, Any]]:
        inventory: dict[str, dict[str, Any]] = {}
        for path in self._topic_scanner.iter_py_files(custom_roots=scan_roots, include_tests=False):
            stat = path.stat()
            rel_path = _repo_relative(path, self.repo_root)
            inventory[rel_path] = {
                "path": path,
                "fingerprint": f"{stat.st_size}:{stat.st_mtime_ns}",
            }
        return inventory

    def _scan_files(self, rel_paths: list[str], inventory: dict[str, dict[str, Any]]) -> list[FileScanResult]:
        topic_constants = self._topic_scanner.build_topics_map()
        results: list[FileScanResult] = []
        for rel_path in sorted(rel_paths):
            path = inventory[rel_path]["path"]
            result = self._topic_scanner.scan_file(path, topic_constants=topic_constants)
            if result is not None:
                results.append(result)
        return results

    def _persist_results(self, file_results: list[FileScanResult], inventory: dict[str, dict[str, Any]]) -> None:
        for result in file_results:
            self.repository.upsert_file_scan(
                rel_path=result.path,
                fingerprint=inventory[result.path]["fingerprint"],
                module_name=result.module,
                module_payload=result.module_payload,
                publish_sites=list(result.module_payload.get("publish_locations") or []),
                subscribe_sites=list(result.module_payload.get("subscribe_locations") or []),
                role=self.script_manager.classify(result.module, result.path),
                group_name=_module_group(result.module),
            )

    def _rebuild_materialized_views(self, runtime_report: dict[str, Any]) -> dict[str, Any]:
        module_mapping = self.repository.load_module_mapping()
        topic_index, resolved_topic_index = _build_topic_indexes_from_module_mapping(module_mapping)
        topic_health = _build_topic_health_summary(topic_index)
        module_graph = self._module_scanner.build_module_graph(module_mapping, runtime_report)
        self.repository.write_summary_caches(
            topic_index=topic_index,
            resolved_topic_index=resolved_topic_index,
            module_graph=module_graph,
        )
        return {
            "module_mapping": module_mapping,
            "topic_index": topic_index,
            "resolved_topic_index": resolved_topic_index,
            "module_graph": module_graph,
            "runtime_report": runtime_report,
            "topic_health": topic_health,
        }

    def _load_from_repository(self, runtime_report: dict[str, Any]) -> dict[str, Any]:
        module_mapping = self.repository.load_module_mapping()
        topic_index = self.repository.load_cache_table("topic_index_cache")
        resolved_topic_index = self.repository.load_cache_table("resolved_topic_index_cache")
        topic_health = _build_topic_health_summary(topic_index)
        module_graph = self._module_scanner.build_module_graph(module_mapping, runtime_report)
        cached_relations = self.repository.load_module_relations()
        if cached_relations:
            module_graph["relations"] = cached_relations
        scan_data = {
            "module_mapping": module_mapping,
            "topic_index": topic_index,
            "resolved_topic_index": resolved_topic_index,
            "module_graph": module_graph,
            "runtime_report": runtime_report,
            "topic_health": topic_health,
            "scan_state": self.repository.load_scan_state(),
        }
        scan_data["scan_state"] = scan_state = self.repository.load_scan_state()
        self.cache_mgr.save_scan_summary(scan_state, scan_data)
        return scan_data

    def run_full_scan(self, custom_paths: list[Path] | None = None) -> dict[str, Any]:
        scan_roots = self._normalize_scan_roots(custom_paths)
        inventory = self._collect_scan_files(scan_roots)
        self.repository.reset()
        results = self._scan_files(sorted(inventory), inventory)
        self._persist_results(results, inventory)
        runtime_report: dict[str, Any] = {}
        scan_data = self._rebuild_materialized_views(runtime_report)
        scan_state = {
            "mode": "full",
            "db_file": self.cache_mgr.db_file.name,
            "last_scan_at": datetime.now().isoformat(timespec="seconds"),
            "last_incremental_scan_at": None,
            "changed_file_count": len(results),
            "deleted_file_count": 0,
            "tracked_file_count": len(inventory),
        }
        self.repository.save_scan_state(scan_state)
        self.repository.set_metadata("rules_hash", hashlib.sha256(json.dumps(self.script_manager.script_json, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest())
        self.repository.set_metadata("scan_roots_signature", self._scan_roots_signature(scan_roots))
        scan_data["scan_state"] = scan_state
        self.cache_mgr.save_scan_summary(scan_state, scan_data)
        return scan_data

    def load_or_scan(self, custom_paths: list[Path] | None = None, force_full_rebuild: bool = False) -> dict[str, Any]:
        scan_roots = self._normalize_scan_roots(custom_paths)
        inventory = self._collect_scan_files(scan_roots)
        stored_inventory = self.repository.load_inventory()
        runtime_report: dict[str, Any] = {}
        rules_hash = hashlib.sha256(
            json.dumps(self.script_manager.script_json, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        scan_roots_signature = self._scan_roots_signature(scan_roots)
        rules_changed = self.repository.get_metadata("rules_hash") != rules_hash
        roots_changed = self.repository.get_metadata("scan_roots_signature") != scan_roots_signature

        changed_rel_paths = sorted(
            rel_path
            for rel_path, info in inventory.items()
            if stored_inventory.get(rel_path, {}).get("fingerprint") != info["fingerprint"]
        )
        deleted_rel_paths = sorted(rel_path for rel_path in stored_inventory if rel_path not in inventory)
        topics_rel_path = _repo_relative(self.topics_file, self.repo_root) if self.topics_file.exists() else None
        requires_full_rebuild = force_full_rebuild or roots_changed or not stored_inventory
        if topics_rel_path and (topics_rel_path in changed_rel_paths or topics_rel_path in deleted_rel_paths):
            requires_full_rebuild = True

        if requires_full_rebuild:
            return self.run_full_scan(scan_roots)

        if deleted_rel_paths:
            self.repository.delete_paths(deleted_rel_paths)
        if changed_rel_paths:
            file_results = self._scan_files(changed_rel_paths, inventory)
            self._persist_results(file_results, inventory)

        if changed_rel_paths or deleted_rel_paths or rules_changed:
            scan_data = self._rebuild_materialized_views(runtime_report)
            mode = "incremental" if (changed_rel_paths or deleted_rel_paths) else "rules-only"
        else:
            scan_data = self._load_from_repository(runtime_report)
            mode = "noop"

        previous_state = self.repository.load_scan_state()
        scan_state = {
            "mode": mode,
            "db_file": self.cache_mgr.db_file.name,
            "last_scan_at": datetime.now().isoformat(timespec="seconds"),
            "last_incremental_scan_at": datetime.now().isoformat(timespec="seconds"),
            "changed_file_count": len(changed_rel_paths),
            "deleted_file_count": len(deleted_rel_paths),
            "tracked_file_count": len(inventory),
            "previous_mode": previous_state.get("mode"),
        }
        if mode == "noop" and previous_state.get("last_incremental_scan_at"):
            scan_state["last_incremental_scan_at"] = previous_state.get("last_incremental_scan_at")
        self.repository.save_scan_state(scan_state)
        self.repository.set_metadata("rules_hash", rules_hash)
        self.repository.set_metadata("scan_roots_signature", scan_roots_signature)
        scan_data["scan_state"] = scan_state
        self.cache_mgr.save_scan_summary(scan_state, None)
        return scan_data


__all__ = [
    "ScanPipeline",
    "InternalTopicScanner",
    "InternalModuleScanner",
    "ClassificationScriptManager",
]
