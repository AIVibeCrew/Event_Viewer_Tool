from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from ..settings_schema.workflow_settings import (
    SETTINGS_JSON_PATH,
    build_settings_bundle,
    load_settings_document,
    update_settings_document,
)


@dataclass(frozen=True)
class SettingsBundle:
    scan_paths: list[Path]
    module_role_overrides: dict[str, str]
    classify_script: dict[str, Any]
    classify_info: dict[str, Any]
    path_rules: str


class SettingsRepository:
    """Facade for Event_Workflow settings.json storage."""

    def __init__(self, repo_root: Path, settings_file: Path | None = None) -> None:
        self.repo_root = Path(repo_root)
        self.settings_file = Path(settings_file or SETTINGS_JSON_PATH)

    def load_bundle(self) -> SettingsBundle:
        payload = load_settings_document(self.settings_file)
        scan_paths, overrides, classify_script, classify_info, path_rules = build_settings_bundle(
            repo_root=self.repo_root,
            payload=payload,
        )
        return SettingsBundle(
            scan_paths=scan_paths,
            module_role_overrides=overrides,
            classify_script=classify_script,
            classify_info=classify_info,
            path_rules=path_rules,
        )

    def save_bundle(
        self,
        *,
        scan_paths: list[Path],
        module_role_overrides: Mapping[str, Any] | None,
        classify_script: Mapping[str, Any] | None,
        classify_info: Mapping[str, Any] | None,
        path_rules: str | None,
    ) -> dict[str, Any]:
        return update_settings_document(
            repo_root=self.repo_root,
            scan_paths=scan_paths,
            module_role_overrides=module_role_overrides,
            classify_script=classify_script,
            classify_info=classify_info,
            path_rules=path_rules,
            settings_file=self.settings_file,
        )
