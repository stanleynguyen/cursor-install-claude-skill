"""Read source manifests and synthesize the minimal Cursor manifest we install.

The installed plugin always carries a ``.cursor-plugin/plugin.json`` that is
generated from whatever the source provided. We do not ship MCP entries in
this file (those merge into the user-global ``mcp.json``); we keep only the
identifying metadata the IDE needs to recognize the plugin.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional


def read_json(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f) or {}


def write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=False)
        f.write("\n")


def load_source_manifest(folder: Path) -> Dict[str, Any]:
    """Return the source plugin manifest (Cursor first, then Claude, else {})."""
    for candidate in (
        folder / ".cursor-plugin" / "plugin.json",
        folder / ".claude-plugin" / "plugin.json",
    ):
        if candidate.exists():
            return read_json(candidate)
    return {}


def synthesize_cursor_manifest(
    *,
    name: str,
    src_manifest: Dict[str, Any],
    source: str,
    ref: Optional[str],
    original_kind: str,
) -> Dict[str, Any]:
    """Build a minimal Cursor manifest for the installed plugin."""
    out: Dict[str, Any] = {"name": name}
    for k in ("displayName", "version", "description", "author", "homepage", "repository", "license", "keywords"):
        if k in src_manifest:
            out[k] = src_manifest[k]
    # Drop translated-away keys: outputStyles, lspServers, experimental, channels,
    # userConfig, dependencies, bin, mcpServers (merged into global mcp.json).
    out["_installer"] = {
        "source": source,
        "ref": ref,
        "original_kind": original_kind,
    }
    return out
