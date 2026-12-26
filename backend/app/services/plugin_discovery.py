"""Discovers and validates dual-mode plugin manifests from cgi-studio-kit."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
from pydantic import BaseModel, Field

from ..contracts import PluginManifest


class PluginDiscoveryResult(BaseModel):
    plugins: list[PluginManifest] = Field(default_factory=list)
    errors: list[dict[str, str]] = Field(default_factory=list)


class PluginDiscoveryService:
    """Scans cgi-studio-kit/blender_addons and godot_plugins for valid manifest.json files."""

    def __init__(self, kit_root: Path) -> None:
        self.kit_root = Path(kit_root)
        self.schema_path = self.kit_root / "schemas" / "plugin-manifest.schema.json"

    def _load_schema(self) -> dict[str, Any] | None:
        if not self.schema_path.exists():
            return None
        return json.loads(self.schema_path.read_text(encoding="utf-8"))

    def discover(self) -> PluginDiscoveryResult:
        plugins: list[PluginManifest] = []
        errors: list[dict[str, str]] = []
        schema = self._load_schema()

        search_dirs = [
            self.kit_root / "blender_addons",
            self.kit_root / "godot_plugins",
        ]

        manifest_paths: list[Path] = []
        for base in search_dirs:
            if not base.exists():
                continue
            manifest_paths.extend(sorted(base.glob("*/manifest.json")))

        for manifest_path in manifest_paths:
            rel_path = str(manifest_path)
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                if schema is not None:
                    jsonschema.validate(instance=raw, schema=schema)
                manifest = PluginManifest.model_validate(raw)
                if manifest.id != manifest_path.parent.name:
                    raise ValueError(
                        f"Manifest id '{manifest.id}' must match folder name '{manifest_path.parent.name}'."
                    )
                plugins.append(manifest)
            except Exception as exc:
                errors.append({"path": rel_path, "error": str(exc)})

        plugins.sort(key=lambda p: (p.engine, p.id))
        return PluginDiscoveryResult(plugins=plugins, errors=errors)

    def get_plugin(self, plugin_id: str) -> PluginManifest | None:
        for plugin in self.discover().plugins:
            if plugin.id == plugin_id:
                return plugin
        return None
