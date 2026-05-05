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
from ..settings_schema.workflow_settings import classify_module_role
from ..settings_schema.workflow_settings import classify_script_available_types
from ..settings_schema.workflow_settings import normalize_classify_script_payload
from ..settings_schema.workflow_settings import parse_classify_script_texts

from .cach_helper import (
    CacheManager,
    Classifier,
    build_default_classify_script,
    classify_module,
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
    script_manager: Classifier | None = None,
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

    for mod_name, module_info in module_mapping.items():
        if not isinstance(module_info, dict):
            continue

        sub_locs = list(module_info.get("subscribe_locations") or [])
        pub_locs = list(module_info.get("publish_locations") or [])
        mod_path = module_info.get("path") or ""

        # v8 DB format has no location detail — synthesise minimal site dicts
        # from the module-level 'subscribes'/'publishes' topic lists so that
        # topic_index_cache stays populated even without call-site data.
        if not sub_locs:
            fallback_sub = (
                module_info.get("subscribes_resolved")
                or module_info.get("subscribes")
                or []
            )
            sub_locs = [
                {"topic": t, "resolved_topic": t, "module": mod_name, "path": mod_path}
                for t in fallback_sub
                if t
            ]

        if not pub_locs:
            fallback_pub = (
                module_info.get("publishes_resolved")
                or module_info.get("publishes")
                or []
            )
            pub_locs = [
                {"topic": t, "resolved_topic": t, "module": mod_name, "path": mod_path}
                for t in fallback_pub
                if t
            ]

        for site in sub_locs:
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

        for site in pub_locs:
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
        # Support both compact DB format (pub_count/sub_count) and full in-memory format (lists).
        if "pub_count" in info:
            publishers = int(info.get("pub_count") or 0)
            subscribers = int(info.get("sub_count") or 0)
        else:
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

    _EMPTY_EXCLUDE_PARTS = frozenset()

    def _iter_py_files(
        self,
        custom_roots: list[Path] | None = None,
        include_tests: bool = False,
        exclude_dir_parts: frozenset[str] | None = None,
    ):
        """반복자: Python 파일 순회"""
        skip = exclude_dir_parts if exclude_dir_parts is not None else self._EMPTY_EXCLUDE_PARTS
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
                if skip and any(part in skip for part in path.parts):
                    continue
                if not include_tests and {"test", "tests"}.intersection(path.parts):
                    continue
                if path in seen_paths:
                    continue
                seen_paths.add(path)
                yield path

    def iter_py_files(
        self,
        custom_roots: list[Path] | None = None,
        include_tests: bool = False,
        exclude_dir_parts: frozenset[str] | None = None,
    ):
        yield from self._iter_py_files(
            custom_roots=custom_roots,
            include_tests=include_tests,
            exclude_dir_parts=exclude_dir_parts,
        )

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

    def __init__(self, script_manager: Classifier | None = None) -> None:
        self._script_manager = script_manager

    def build_module_graph(
        self,
        module_mapping: dict[str, Any],
        runtime_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """모듈 그래프 구축 및 반환"""
        exclude_role = Classifier.type_name("exclude")
        other_role = Classifier.type_name("other")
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
                else other_role
            )
            if Classifier.normalize_role_text(role_name).lower() == exclude_role.lower():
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
                    else other_role
                )
                if Classifier.normalize_role_text(role_name).lower() == exclude_role.lower():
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
                    else other_role
                )
                if Classifier.normalize_role_text(role_name).lower() == exclude_role.lower():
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
        self.script_manager = Classifier(classify_script=classify_script_json, repo_root=repo_root)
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

    def _extract_exclude_dir_parts(self) -> frozenset[str]:
        """Build the set of directory-component names to skip during file iteration.

        Reads name_keywords from the loaded classify_script and treats any
        keyword that looks like a bare directory name (no wildcards or path
        separators, does not end with .py) with the configured exclude role as a skip token.
        """
        script = self.script_manager.script_json
        exclude_role = Classifier.type_name("exclude").lower()
        parts: set[str] = set()
        for keyword, role in dict(script.get("name_keywords") or {}).items():
            if Classifier.normalize_role_text(role).lower() != exclude_role:
                continue
            token = str(keyword).strip()
            if (
                token
                and "/" not in token
                and "*" not in token
                and "?" not in token
                and not token.endswith(".py")
            ):
                parts.add(token)
        return frozenset(parts)

    def _collect_scan_files(self, scan_roots: list[Path]) -> dict[str, dict[str, Any]]:
        inventory: dict[str, dict[str, Any]] = {}
        exclude_parts = self._extract_exclude_dir_parts()
        exclude_role = Classifier.type_name("exclude").lower()
        for path in self._topic_scanner.iter_py_files(
            custom_roots=scan_roots,
            include_tests=False,
            exclude_dir_parts=exclude_parts,
        ):
            rel_path = _repo_relative(path, self.repo_root)
            module_name = _module_from_path(path, self.repo_root)
            if Classifier.normalize_role_text(self.script_manager.classify(module_name, rel_path)).lower() == exclude_role:
                continue
            stat = path.stat()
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

    def _topic_declaration_rel_paths(self) -> set[str]:
        candidates: list[Path] = [self.topics_file]
        if self.extended_features_root.exists():
            candidates.extend(self.extended_features_root.rglob("*topics.py"))
            candidates.extend(self.extended_features_root.rglob("event/topics.py"))
        rel_paths: set[str] = set()
        for path in candidates:
            if not path.exists() or path.suffix != ".py":
                continue
            try:
                rel_paths.add(_repo_relative(path, self.repo_root))
            except Exception:
                continue
        return rel_paths

    @staticmethod
    def _module_topics(payload: dict[str, Any] | None) -> tuple[set[str], set[str]]:
        data = payload or {}
        topics = set(
            str(v)
            for v in (
                list(data.get("publishes") or [])
                + list(data.get("subscribes") or [])
            )
            if str(v).strip()
        )
        resolved = set(
            str(v)
            for v in (
                list(data.get("publishes_resolved") or [])
                + list(data.get("subscribes_resolved") or [])
            )
            if str(v).strip()
        )
        return topics, resolved

    def _integrity_checkpoint(self, *, scan_data: dict[str, Any] | None = None) -> dict[str, int]:
        if scan_data:
            return {
                "module_records": len(scan_data.get("module_mapping") or {}),
                "topic_index_keys": len(scan_data.get("topic_index") or {}),
            }
        return {
            "module_records": len(self.repository.load_module_mapping()),
            "topic_index_keys": len(self.repository.load_cache_table("topic_index_cache")),
        }

    @staticmethod
    def _relation_map(relations: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
        mapping: dict[tuple[str, str], dict[str, Any]] = {}
        for relation in relations:
            if not isinstance(relation, dict):
                continue
            src = str(relation.get("source") or "")
            dst = str(relation.get("target") or "")
            if src and dst:
                mapping[(src, dst)] = relation
        return mapping

    def _compute_delta(
        self,
        *,
        before_module_mapping: dict[str, dict[str, Any]],
        after_module_mapping: dict[str, dict[str, Any]],
        changed_rel_paths: list[str],
        deleted_rel_paths: list[str],
        changed_old_modules: list[str],
        changed_new_modules: list[str],
        mode: str,
    ) -> dict[str, Any]:
        candidates = set(changed_old_modules) | set(changed_new_modules)
        candidates.update(
            module_name
            for module_name in before_module_mapping
            if module_name not in after_module_mapping
        )
        candidates.update(
            module_name
            for module_name in after_module_mapping
            if module_name not in before_module_mapping and module_name in set(changed_new_modules)
        )

        affected_modules: set[str] = set()
        affected_topics: set[str] = set()
        affected_resolved_topics: set[str] = set()

        for module_name in candidates:
            before_payload = before_module_mapping.get(module_name)
            after_payload = after_module_mapping.get(module_name)
            if before_payload == after_payload:
                continue
            affected_modules.add(module_name)
            before_topics, before_resolved = self._module_topics(before_payload)
            after_topics, after_resolved = self._module_topics(after_payload)
            affected_topics.update(before_topics | after_topics)
            affected_resolved_topics.update(before_resolved | after_resolved)

        return {
            "mode": mode,
            "changed_rel_paths": sorted(set(changed_rel_paths)),
            "deleted_rel_paths": sorted(set(deleted_rel_paths)),
            "changed_file_count": len(changed_rel_paths),
            "deleted_file_count": len(deleted_rel_paths),
            "affected_modules": sorted(affected_modules),
            "affected_topics": sorted(affected_topics),
            "affected_resolved_topics": sorted(affected_resolved_topics),
            "impact_counts": {
                "modules": len(affected_modules),
                "topics": len(affected_topics),
                "resolved_topics": len(affected_resolved_topics),
            },
        }

    def _validate_incremental_result(self, scan_data: dict[str, Any]) -> None:
        module_mapping = scan_data.get("module_mapping") or {}
        topic_index = scan_data.get("topic_index") or {}
        module_graph = scan_data.get("module_graph") or {}
        relations = module_graph.get("relations") or []
        if not isinstance(module_mapping, dict):
            raise RuntimeError("incremental_validation_failed: invalid module mapping")
        if not isinstance(topic_index, dict):
            raise RuntimeError("incremental_validation_failed: invalid topic cache")
        if not isinstance(relations, list):
            raise RuntimeError("incremental_validation_failed: invalid relations")

        integrity = self._integrity_checkpoint(scan_data=scan_data)
        if integrity["module_records"] != len(module_mapping):
            raise RuntimeError("incremental_validation_failed: module count mismatch")

        cached_module_mapping = self.repository.load_module_mapping()
        if cached_module_mapping != module_mapping:
            raise RuntimeError("incremental_validation_failed: repository module mapping mismatch")

    def _run_incremental_with_fallback(
        self,
        operation,
        *,
        scan_roots: list[Path],
    ) -> tuple[dict[str, Any], bool]:
        try:
            scan_data = operation()
            self._validate_incremental_result(scan_data)
            return scan_data, False
        except Exception as exc:
            fallback_scan_data = self.run_full_scan(scan_roots)
            fallback_scan_data.setdefault("delta", {})
            fallback_scan_data["delta"].update(
                {
                    "mode": "full-fallback",
                    "fallback_reason": f"{type(exc).__name__}: {exc}",
                }
            )
            return fallback_scan_data, True

    def _rebuild_materialized_views(self, runtime_report: dict[str, Any]) -> dict[str, Any]:
        module_mapping = self.repository.load_module_mapping()
        topic_index, resolved_topic_index = _build_topic_indexes_from_module_mapping(module_mapping)
        topic_health = _build_topic_health_summary(topic_index)
        module_graph = self._module_scanner.build_module_graph(module_mapping, runtime_report)
        self.repository.write_summary_caches(
            topic_index=topic_index,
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
        topic_index, resolved_topic_index = _build_topic_indexes_from_module_mapping(module_mapping)
        topic_health = _build_topic_health_summary(topic_index)
        module_graph = self._module_scanner.build_module_graph(module_mapping, runtime_report)
        scan_data = {
            "module_mapping": module_mapping,
            "topic_index": topic_index,
            "resolved_topic_index": resolved_topic_index,
            "module_graph": module_graph,
            "runtime_report": runtime_report,
            "topic_health": topic_health,
            "scan_state": self.repository.load_scan_state(),
        }
        return scan_data

    def reload_from_repository(self) -> dict[str, Any]:
        """Return scan_data reconstructed from repository caches without file re-scan."""
        return self._load_from_repository(runtime_report={})

    def run_full_scan(self, custom_paths: list[Path] | None = None) -> dict[str, Any]:
        scan_roots = self._normalize_scan_roots(custom_paths)
        inventory = self._collect_scan_files(scan_roots)
        self.repository.reset()
        results = self._scan_files(sorted(inventory), inventory)
        self._persist_results(results, inventory)
        runtime_report: dict[str, Any] = {}
        scan_data = self._rebuild_materialized_views(runtime_report)
        integrity = self._integrity_checkpoint(scan_data=scan_data)
        scan_state = {
            "mode": "full",
            "execution_mode": "full",
            "db_file": self.cache_mgr.db_file.name,
            "last_scan_at": datetime.now().isoformat(timespec="seconds"),
            "last_incremental_scan_at": None,
            "changed_file_count": len(results),
            "deleted_file_count": 0,
            "tracked_file_count": len(inventory),
            "integrity": integrity,
        }
        self.repository.save_scan_state(scan_state)
        self.repository.set_metadata("rules_hash", hashlib.sha256(json.dumps(self.script_manager.script_json, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest())
        self.repository.set_metadata("scan_roots_signature", self._scan_roots_signature(scan_roots))
        scan_data["scan_state"] = scan_state
        scan_data["delta"] = {
            "mode": "full",
            "changed_file_count": len(results),
            "deleted_file_count": 0,
            "affected_modules": sorted((scan_data.get("module_mapping") or {}).keys()),
            "affected_topics": sorted((scan_data.get("topic_index") or {}).keys()),
            "affected_resolved_topics": sorted((scan_data.get("resolved_topic_index") or {}).keys()),
            "affected_relation_pairs": [
                {"source": rel.get("source"), "target": rel.get("target")}
                for rel in (scan_data.get("module_graph") or {}).get("relations") or []
            ],
            "integrity_before": integrity,
            "integrity_after": integrity,
        }
        self.cache_mgr.save_scan_summary(scan_state, scan_data, persist_caches=False)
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
        declaration_rel_paths = self._topic_declaration_rel_paths()
        tracked_count = max(1, len(stored_inventory) if stored_inventory else len(inventory) or 1)
        changed_ratio = (len(changed_rel_paths) + len(deleted_rel_paths)) / tracked_count
        requires_full_rebuild = force_full_rebuild or roots_changed or not stored_inventory
        if declaration_rel_paths.intersection(set(changed_rel_paths) | set(deleted_rel_paths)):
            requires_full_rebuild = True
        if changed_ratio >= 0.4:
            requires_full_rebuild = True

        if requires_full_rebuild:
            return self.run_full_scan(scan_roots)

        previous_state = self.repository.load_scan_state()
        integrity_before = self._integrity_checkpoint()

        if not changed_rel_paths and not deleted_rel_paths and not rules_changed:
            scan_data = self._load_from_repository(runtime_report)
            mode = "noop"
            delta = {
                "mode": "noop",
                "changed_file_count": 0,
                "deleted_file_count": 0,
                "affected_modules": [],
                "affected_topics": [],
                "affected_resolved_topics": [],
                "affected_relation_pairs": [],
                "integrity_before": integrity_before,
                "integrity_after": self._integrity_checkpoint(scan_data=scan_data),
            }
        elif rules_changed and not changed_rel_paths and not deleted_rel_paths:
            scan_data = self._rebuild_materialized_views(runtime_report)
            mode = "rules-only"
            delta = {
                "mode": "rules-only",
                "changed_file_count": 0,
                "deleted_file_count": 0,
                "affected_modules": sorted((scan_data.get("module_mapping") or {}).keys()),
                "affected_topics": sorted((scan_data.get("topic_index") or {}).keys()),
                "affected_resolved_topics": sorted((scan_data.get("resolved_topic_index") or {}).keys()),
                "affected_relation_pairs": [
                    {"source": rel.get("source"), "target": rel.get("target")}
                    for rel in (scan_data.get("module_graph") or {}).get("relations") or []
                ],
                "integrity_before": integrity_before,
                "integrity_after": self._integrity_checkpoint(scan_data=scan_data),
            }
        else:
            def _incremental_operation() -> dict[str, Any]:
                old_module_mapping = self.repository.load_module_mapping()

                changed_old_modules = [
                    str(stored_inventory.get(path, {}).get("module_name") or "")
                    for path in changed_rel_paths
                    if str(stored_inventory.get(path, {}).get("module_name") or "")
                ]

                stale_rel_paths = sorted(set(deleted_rel_paths) | set(changed_rel_paths))
                if stale_rel_paths:
                    self.repository.delete_paths(stale_rel_paths)

                file_results: list[FileScanResult] = []
                if changed_rel_paths:
                    file_results = self._scan_files(changed_rel_paths, inventory)
                    self._persist_results(file_results, inventory)

                changed_new_modules = [result.module for result in file_results]

                module_mapping = self.repository.load_module_mapping()
                topic_index, resolved_topic_index = _build_topic_indexes_from_module_mapping(module_mapping)
                module_graph = self._module_scanner.build_module_graph(module_mapping, runtime_report)

                delta_payload = self._compute_delta(
                    before_module_mapping=old_module_mapping,
                    after_module_mapping=module_mapping,
                    changed_rel_paths=changed_rel_paths,
                    deleted_rel_paths=deleted_rel_paths,
                    changed_old_modules=changed_old_modules,
                    changed_new_modules=changed_new_modules,
                    mode="incremental",
                )

                affected_topics = set(delta_payload.get("affected_topics") or [])
                affected_resolved_topics = set(delta_payload.get("affected_resolved_topics") or [])
                affected_modules = set(delta_payload.get("affected_modules") or [])

                topic_upserts = {
                    key: topic_index[key]
                    for key in affected_topics
                    if key in topic_index
                }
                topic_deletes = [
                    key
                    for key in affected_topics
                    if key not in topic_index
                ]
                resolved_upserts = {
                    key: resolved_topic_index[key]
                    for key in affected_resolved_topics
                    if key in resolved_topic_index
                }
                resolved_deletes = [
                    key
                    for key in affected_resolved_topics
                    if key not in resolved_topic_index
                ]

                role_updates = {
                    module_name: {
                        "role": (module_graph.get("modules") or {}).get(module_name, {}).get("role"),
                        "group": (module_graph.get("modules") or {}).get(module_name, {}).get("group"),
                    }
                    for module_name in affected_modules
                    if module_name in (module_graph.get("modules") or {})
                }

                self.repository.patch_summary_caches(
                    topic_index_upserts=topic_upserts,
                    topic_index_deletes=topic_deletes,
                    resolved_topic_index_upserts=resolved_upserts,
                    resolved_topic_index_deletes=resolved_deletes,
                    module_role_updates=role_updates,
                )

                topic_health = _build_topic_health_summary(topic_index)
                scan_data_local = {
                    "module_mapping": module_mapping,
                    "topic_index": topic_index,
                    "resolved_topic_index": resolved_topic_index,
                    "module_graph": module_graph,
                    "runtime_report": runtime_report,
                    "topic_health": topic_health,
                    "delta": delta_payload,
                }

                return scan_data_local

            scan_data, fallback_used = self._run_incremental_with_fallback(
                _incremental_operation,
                scan_roots=scan_roots,
            )
            if fallback_used:
                return scan_data
            mode = "incremental"
            delta = scan_data.get("delta") or {}

        integrity_after = self._integrity_checkpoint(scan_data=scan_data)
        delta["integrity_before"] = integrity_before
        delta["integrity_after"] = integrity_after
        scan_state = {
            "mode": mode,
            "execution_mode": mode,
            "db_file": self.cache_mgr.db_file.name,
            "last_scan_at": datetime.now().isoformat(timespec="seconds"),
            "last_incremental_scan_at": datetime.now().isoformat(timespec="seconds"),
            "changed_file_count": len(changed_rel_paths),
            "deleted_file_count": len(deleted_rel_paths),
            "tracked_file_count": len(inventory),
            "previous_mode": previous_state.get("mode"),
            "integrity": integrity_after,
            "delta": {
                "mode": delta.get("mode", mode),
                "changed_file_count": delta.get("changed_file_count", len(changed_rel_paths)),
                "deleted_file_count": delta.get("deleted_file_count", len(deleted_rel_paths)),
                "affected_modules": list(delta.get("affected_modules") or []),
                "affected_topics": list(delta.get("affected_topics") or []),
                "affected_resolved_topics": list(delta.get("affected_resolved_topics") or []),
                "impact_counts": dict(delta.get("impact_counts") or {}),
            },
        }
        if mode == "noop" and previous_state.get("last_incremental_scan_at"):
            scan_state["last_incremental_scan_at"] = previous_state.get("last_incremental_scan_at")
        scan_data["scan_state"] = scan_state
        scan_data["delta"] = delta
        if mode != "noop":
            self.repository.set_metadata("rules_hash", rules_hash)
            self.repository.set_metadata("scan_roots_signature", scan_roots_signature)
            self.cache_mgr.save_scan_summary(scan_state, scan_data, persist_caches=False)
        return scan_data


__all__ = [
    "ScanPipeline",
    "InternalTopicScanner",
    "InternalModuleScanner",
]
