"""Headless Blender smoke-test validator for dual-mode cgi-studio-kit plugins."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from .plugin_discovery import PluginDiscoveryService


class PluginSmokeTestResult(BaseModel):
    plugin_id: str
    passed: bool
    manual_ui_registered: bool = False
    checked_operations: list[str] = Field(default_factory=list)
    output: str = ""
    error: str | None = None


def smoke_test_blender_plugin(
    plugin_id: str,
    kit_root: Path,
    blender_exe: str,
) -> PluginSmokeTestResult:
    """Validate manifest, required files, UI register/unregister, and every ops callable in Blender."""
    kit_root = Path(kit_root)
    addons_dir = kit_root / "blender_addons"
    plugin_dir = addons_dir / plugin_id

    if not plugin_dir.exists():
        return PluginSmokeTestResult(
            plugin_id=plugin_id,
            passed=False,
            error=f"Plugin directory not found: {plugin_dir}",
        )

    required = ("manifest.json", "ops.py", "__init__.py", "AGENT_API.md")
    missing = [name for name in required if not (plugin_dir / name).exists()]
    if missing:
        return PluginSmokeTestResult(
            plugin_id=plugin_id,
            passed=False,
            error=f"Missing required plugin file(s): {', '.join(missing)}",
        )

    discovery = PluginDiscoveryService(kit_root)
    manifest = discovery.get_plugin(plugin_id)
    if manifest is None:
        errs = [e["error"] for e in discovery.discover().errors if plugin_id in e["path"]]
        return PluginSmokeTestResult(
            plugin_id=plugin_id,
            passed=False,
            error="Manifest validation failed: " + ("; ".join(errs) or "unknown schema error"),
        )

    ops_payload = [
        {
            "id": op.id,
            "callable": op.callable,
            "defaults": {k: v.default for k, v in op.params.items()},
        }
        for op in manifest.operations
    ]

    expr = f"""
import importlib, inspect, json, sys, bpy

addons_dir = {str(addons_dir)!r}
plugin_id = {plugin_id!r}
ops_payload = json.loads({json.dumps(ops_payload)!r})
manual_ui = {bool(manifest.manual_ui_panel)!r}

if addons_dir not in sys.path:
    sys.path.insert(0, addons_dir)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
cam_data = bpy.data.cameras.new("SmokeCamData")
cam_obj = bpy.data.objects.new("SmokeCam", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

pkg = importlib.import_module(plugin_id)
assert hasattr(pkg, "bl_info"), f"{{plugin_id}} missing bl_info"
ui_registered = False
if manual_ui:
    pkg.register()
    pkg.unregister()
    ui_registered = True

ops_mod = importlib.import_module(f"{{plugin_id}}.ops")
checked = []
for op in ops_payload:
    fn = getattr(ops_mod, op["callable"])
    sig = inspect.signature(fn)
    pos = [p for p in sig.parameters.values() if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    if len(pos) >= 3:
        res = fn(scene, cam_obj, op["defaults"])
    else:
        res = fn(scene, op["defaults"])
    checked.append(op["id"])
    print("SMOKE_OP_OK:", op["id"], res)

print("SMOKE_RESULT_JSON:" + json.dumps({{"ui_registered": ui_registered, "checked": checked}}))
"""

    cmd = [blender_exe, "--background", "--python-exit-code", "1", "--python-expr", expr]
    proc = subprocess.run(cmd, shell=False, capture_output=True, text=True)
    combined = (proc.stdout + "\n" + proc.stderr).strip()

    if proc.returncode != 0:
        return PluginSmokeTestResult(
            plugin_id=plugin_id,
            passed=False,
            output=combined[-2000:],
            error=f"Blender smoke test exited with code {proc.returncode}.",
        )

    ui_registered = False
    checked: list[str] = []
    for line in combined.splitlines():
        if line.startswith("SMOKE_RESULT_JSON:"):
            payload = json.loads(line.split("SMOKE_RESULT_JSON:", 1)[1])
            ui_registered = bool(payload.get("ui_registered", False))
            checked = list(payload.get("checked", []))

    return PluginSmokeTestResult(
        plugin_id=plugin_id,
        passed=True,
        manual_ui_registered=ui_registered,
        checked_operations=checked,
        output=combined[-2000:],
    )
