"""Classify a source folder as Claude vs Cursor vs hybrid vs marketplace.

The classifier looks at manifest files first, then falls back to directory
shape. Hybrid plugins (both ``.claude-plugin/`` and ``.cursor-plugin/``) are
flagged so the installer can prefer the Cursor side and skip Claude artifacts.
"""

from __future__ import annotations

import enum
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from . import manifest as _manifest


class Kind(str, enum.Enum):
    MARKETPLACE_CURSOR = "marketplace_cursor"
    MARKETPLACE_CLAUDE = "marketplace_claude"
    HYBRID = "hybrid"
    PLUGIN_CURSOR = "cursor"
    PLUGIN_CLAUDE = "claude"
    PLUGIN_INFERRED = "inferred"
    UNKNOWN = "unknown"


COMPONENT_DIRS = ("skills", "commands", "agents", "hooks", "outputStyles")


def classify(folder: Path) -> Kind:
    if (folder / ".cursor-plugin" / "marketplace.json").exists():
        return Kind.MARKETPLACE_CURSOR

    has_claude = (folder / ".claude-plugin" / "plugin.json").exists()
    has_cursor = (folder / ".cursor-plugin" / "plugin.json").exists()
    has_claude_market = (folder / ".claude-plugin" / "marketplace.json").exists()

    if has_claude_market:
        return Kind.MARKETPLACE_CLAUDE

    # Implicit Claude marketplace: subdirs each with .claude-plugin/plugin.json.
    if not has_claude and not has_cursor:
        subplugins = list(_iter_subplugins(folder))
        if len(subplugins) >= 1 and not _has_component_dirs(folder):
            return Kind.MARKETPLACE_CLAUDE

    if has_cursor and has_claude:
        return Kind.HYBRID
    if has_cursor:
        return Kind.PLUGIN_CURSOR
    if has_claude:
        return Kind.PLUGIN_CLAUDE
    if _has_component_dirs(folder):
        return Kind.PLUGIN_INFERRED
    return Kind.UNKNOWN


def _has_component_dirs(folder: Path) -> bool:
    return any((folder / d).is_dir() for d in COMPONENT_DIRS)


def _iter_subplugins(folder: Path):
    for sub in sorted(folder.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        if (sub / ".claude-plugin" / "plugin.json").exists() or (sub / ".cursor-plugin" / "plugin.json").exists():
            yield sub


def list_marketplace_plugins(folder: Path) -> List[Tuple[str, Path]]:
    """Return [(plugin name, plugin source dir), ...] for a marketplace root.

    For Cursor marketplaces, reads marketplace.json; otherwise enumerates
    subdirectories that contain a plugin manifest.
    """
    cursor_market = folder / ".cursor-plugin" / "marketplace.json"
    if cursor_market.exists():
        data = _manifest.read_json(cursor_market)
        root = data.get("metadata", {}).get("pluginRoot", "")
        items: List[Tuple[str, Path]] = []
        for entry in data.get("plugins", []):
            if isinstance(entry, str):
                name = entry
                sub = entry
            else:
                name = entry.get("name") or entry.get("path")
                sub = entry.get("path") or name
            if not name or not sub:
                continue
            items.append((name, folder / root / sub))
        return items

    claude_market = folder / ".claude-plugin" / "marketplace.json"
    if claude_market.exists():
        data = _manifest.read_json(claude_market)
        items = []
        for entry in data.get("plugins", []):
            if isinstance(entry, str):
                items.append((entry, folder / entry))
                continue
            name = entry.get("name")
            source = entry.get("source")
            if isinstance(source, dict):
                sys.stderr.write(
                    f"skipping plugin {name!r}: object-form 'source' "
                    f"(remote git ref) not yet supported; install that repo directly\n"
                )
                continue
            sub = source if isinstance(source, str) and source else (
                entry.get("path") or name
            )
            if not name or not sub:
                continue
            items.append((name, folder / sub))
        return items

    # Implicit Claude marketplace.
    return [(sub.name, sub) for sub in _iter_subplugins(folder)]


def manifest_name(folder: Path, fallback: Optional[str] = None) -> str:
    """Pick the most-trusted name for a plugin folder."""
    for candidate in (
        folder / ".cursor-plugin" / "plugin.json",
        folder / ".claude-plugin" / "plugin.json",
    ):
        if candidate.exists():
            data = _manifest.read_json(candidate)
            if data.get("name"):
                return str(data["name"])
    return fallback or folder.name
