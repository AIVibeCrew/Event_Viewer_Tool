from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from Event_Workflow.settings_widget.settings_schema.workflow_settings import (
        build_ui_scan_roots,
        load_settings_document,
    )
except Exception:  # pragma: no cover
    build_ui_scan_roots = None
    load_settings_document = None


@dataclass(frozen=True)
class TopicRenameRule:
    old_expr: str
    new_expr: str
    pattern: re.Pattern[str]


def _normalize_topic_expr(value: str) -> str:
    text = str(value or "").strip().replace(" ", "")
    text = re.sub(r"\.+", ".", text).strip(".")
    if not text:
        return ""
    if not text.startswith("Topics."):
        text = f"Topics.{text}"
    return text


def _iter_python_files(root: Path) -> list[Path]:
    if not root.exists() or not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def _default_target_roots(repo_root: Path) -> list[str]:
    if build_ui_scan_roots and load_settings_document:
        try:
            roots = build_ui_scan_roots(
                repo_root=repo_root,
                payload=load_settings_document(),
            )
            if roots:
                return roots
        except Exception:
            pass
    return ["client", "extended_features"]


def _load_mapping_rules(mapping_path: Path) -> list[TopicRenameRule]:
    payload = json.loads(mapping_path.read_text(encoding="utf-8"))
    raw_rules: list[dict[str, Any]] = []

    if isinstance(payload, dict) and isinstance(payload.get("rules"), list):
        raw_rules = [r for r in payload["rules"] if isinstance(r, dict)]
    elif isinstance(payload, dict):
        # shorthand: {"Topics.A": "Topics.B", ...}
        raw_rules = [{"old": k, "new": v} for k, v in payload.items()]
    else:
        raise ValueError("mapping file must be an object or {rules:[...]} format")

    rules: list[TopicRenameRule] = []
    for rule in raw_rules:
        old_expr = _normalize_topic_expr(str(rule.get("old") or rule.get("from") or ""))
        new_expr = _normalize_topic_expr(str(rule.get("new") or rule.get("to") or ""))
        if not old_expr or not new_expr or old_expr == new_expr:
            continue
        pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(old_expr)}(?![A-Za-z0-9_])")
        rules.append(TopicRenameRule(old_expr=old_expr, new_expr=new_expr, pattern=pattern))

    dedup: dict[tuple[str, str], TopicRenameRule] = {}
    for r in rules:
        dedup[(r.old_expr, r.new_expr)] = r
    return sorted(dedup.values(), key=lambda x: (x.old_expr, x.new_expr))


def _replace_by_rules(source: str, rules: list[TopicRenameRule]) -> tuple[str, list[dict[str, Any]]]:
    updated = source
    replacements: list[dict[str, Any]] = []
    for rule in rules:
        count = len(rule.pattern.findall(updated))
        if count <= 0:
            continue
        updated = rule.pattern.sub(rule.new_expr, updated)
        replacements.append(
            {
                "old": rule.old_expr,
                "new": rule.new_expr,
                "count": count,
            }
        )
    return updated, replacements


def _node_contains_string_literal(node: ast.AST) -> list[str]:
    literals: list[str] = []

    class _Visitor(ast.NodeVisitor):
        def visit_Constant(self, n: ast.Constant) -> None:  # noqa: N802
            if isinstance(n.value, str):
                literals.append(n.value)

    _Visitor().visit(node)
    return literals


def _find_hardcoded_publish_topics(source: str, rel_path: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return findings

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr != "publish":
            continue

        line = int(getattr(node, "lineno", 0) or 0)

        # publish("string.topic")
        if node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                findings.append(
                    {
                        "path": rel_path,
                        "line": line,
                        "kind": "publish-first-arg-string",
                        "topic": first.value,
                    }
                )

            # publish({"topic": "string.topic", ...})
            if isinstance(first, ast.Dict):
                for key_node, value_node in zip(first.keys, first.values):
                    if isinstance(key_node, ast.Constant) and key_node.value == "topic":
                        if isinstance(value_node, ast.Constant) and isinstance(value_node.value, str):
                            findings.append(
                                {
                                    "path": rel_path,
                                    "line": line,
                                    "kind": "publish-dict-topic-string",
                                    "topic": value_node.value,
                                }
                            )

        # publish(topic="string.topic") style
        for kw in node.keywords:
            if kw.arg == "topic":
                if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    findings.append(
                        {
                            "path": rel_path,
                            "line": line,
                            "kind": "publish-kw-topic-string",
                            "topic": kw.value.value,
                        }
                    )

    return findings


def execute_batch_topic_refactor(
    *,
    repo_root: Path,
    mapping_file: Path,
    target_roots: list[str] | None = None,
    apply_changes: bool = False,
) -> dict[str, Any]:
    roots = target_roots or _default_target_roots(repo_root)
    rules = _load_mapping_rules(mapping_file)

    resolved_roots: list[Path] = []
    missing_roots: list[str] = []
    for root_text in roots:
        abs_root = (repo_root / str(root_text).replace("\\", "/")).resolve()
        if abs_root.exists() and abs_root.is_dir():
            resolved_roots.append(abs_root)
        else:
            missing_roots.append(str(root_text))

    target_files: list[Path] = []
    for root in resolved_roots:
        target_files.extend(_iter_python_files(root))

    changed_files: list[dict[str, Any]] = []
    hardcoded_publish_topics: list[dict[str, Any]] = []
    total_replacements = 0

    for abs_path in sorted(set(target_files)):
        rel_path = abs_path.relative_to(repo_root).as_posix()
        try:
            src = abs_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        hardcoded_publish_topics.extend(_find_hardcoded_publish_topics(src, rel_path))

        updated, replacements = _replace_by_rules(src, rules)
        if not replacements:
            continue

        total_replacements += sum(int(item.get("count") or 0) for item in replacements)
        if apply_changes:
            abs_path.write_text(updated, encoding="utf-8")

        changed_files.append(
            {
                "path": rel_path,
                "replacement_count": sum(int(item.get("count") or 0) for item in replacements),
                "rules": replacements,
            }
        )

    return {
        "ok": True,
        "mode": "apply" if apply_changes else "preview",
        "mapping_file": str(mapping_file),
        "rules_count": len(rules),
        "target_roots": roots,
        "missing_roots": missing_roots,
        "scanned_file_count": len(set(target_files)),
        "changed_file_count": len(changed_files),
        "total_replacements": total_replacements,
        "changed_files": changed_files,
        "hardcoded_publish_count": len(hardcoded_publish_topics),
        "hardcoded_publish_topics": sorted(
            hardcoded_publish_topics,
            key=lambda x: (str(x.get("path") or ""), int(x.get("line") or 0)),
        ),
    }


def execute_topic_rename_direct(
    *,
    repo_root: Path,
    rules: list[dict[str, str]],
    target_roots: list[str] | None = None,
    apply_changes: bool = False,
) -> dict[str, Any]:
    """Execute topic rename using in-memory rules (no temp mapping file required).

    Parameters
    ----------
    rules:
        List of dicts with ``"old"`` and ``"new"`` keys, e.g.
        ``[{"old": "Topics.A.B", "new": "Topics.A.C"}]``.
    target_roots, apply_changes:
        Same semantics as :func:`execute_batch_topic_refactor`.
    """
    roots = target_roots or _default_target_roots(repo_root)

    rename_rules: list[TopicRenameRule] = []
    for rule in rules:
        old_expr = _normalize_topic_expr(str(rule.get("old") or ""))
        new_expr = _normalize_topic_expr(str(rule.get("new") or ""))
        if not old_expr or not new_expr or old_expr == new_expr:
            continue
        pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(old_expr)}(?![A-Za-z0-9_])")
        rename_rules.append(TopicRenameRule(old_expr=old_expr, new_expr=new_expr, pattern=pattern))

    if not rename_rules:
        return {
            "ok": False,
            "error": "No valid rules provided",
            "changed_file_count": 0,
            "total_replacements": 0,
            "changed_files": [],
        }

    resolved_roots: list[Path] = []
    missing_roots: list[str] = []
    for root_text in roots:
        abs_root = (repo_root / str(root_text).replace("\\", "/")).resolve()
        if abs_root.exists() and abs_root.is_dir():
            resolved_roots.append(abs_root)
        else:
            missing_roots.append(str(root_text))

    target_files: list[Path] = []
    for root in resolved_roots:
        target_files.extend(_iter_python_files(root))

    changed_files: list[dict[str, Any]] = []
    total_replacements = 0

    for abs_path in sorted(set(target_files)):
        rel_path = abs_path.relative_to(repo_root).as_posix()
        try:
            src = abs_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        updated, replacements = _replace_by_rules(src, rename_rules)
        if not replacements:
            continue

        total_replacements += sum(int(item.get("count") or 0) for item in replacements)
        if apply_changes:
            abs_path.write_text(updated, encoding="utf-8")

        changed_files.append(
            {
                "path": rel_path,
                "replacement_count": sum(int(item.get("count") or 0) for item in replacements),
                "rules": replacements,
            }
        )

    return {
        "ok": True,
        "mode": "apply" if apply_changes else "preview",
        "rules_count": len(rename_rules),
        "target_roots": roots,
        "missing_roots": missing_roots,
        "scanned_file_count": len(set(target_files)),
        "changed_file_count": len(changed_files),
        "total_replacements": total_replacements,
        "changed_files": changed_files,
    }


def write_json_report(report: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Batch rename Topics constants in selected roots")
    parser.add_argument("--repo-root", default=".", help="repository root path")
    parser.add_argument("--mapping-file", required=True, help="json file containing rename rules")
    parser.add_argument(
        "--target-root",
        action="append",
        dest="target_roots",
        default=None,
        help="scan target root relative to repo root (repeatable)",
    )
    parser.add_argument("--apply", action="store_true", help="apply edits instead of preview")
    parser.add_argument("--report", default="", help="optional JSON report output path")
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    mapping_file = Path(args.mapping_file)
    if not mapping_file.is_absolute():
        mapping_file = (repo_root / mapping_file).resolve()

    report = execute_batch_topic_refactor(
        repo_root=repo_root,
        mapping_file=mapping_file,
        target_roots=args.target_roots,
        apply_changes=bool(args.apply),
    )

    if args.report:
        report_path = Path(args.report)
        if not report_path.is_absolute():
            report_path = (repo_root / report_path).resolve()
        write_json_report(report, report_path)

    print(json.dumps({
        "ok": report.get("ok"),
        "mode": report.get("mode"),
        "rules_count": report.get("rules_count"),
        "scanned_file_count": report.get("scanned_file_count"),
        "changed_file_count": report.get("changed_file_count"),
        "total_replacements": report.get("total_replacements"),
        "hardcoded_publish_count": report.get("hardcoded_publish_count"),
        "missing_roots": report.get("missing_roots"),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
