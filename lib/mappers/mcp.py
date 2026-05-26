"""MCP servers mapper.

Reads ``.mcp.json`` (Claude) or inline ``mcpServers`` from the plugin manifest,
merges entries into ``~/.cursor/mcp.json`` (or the project-local file when
``--project`` is used). Name collisions auto-suffix with ``-<plugin-slug>``.

Uninstall is handled in install.py via inverse_map.json + installed.json:
each merged entry records its sha256 so the uninstaller can detect user edits
and leave them alone.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

from . import _io
from .. import manifest as _manifest


def _read_existing(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"mcpServers": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        return {"mcpServers": {}}
    data.setdefault("mcpServers", {})
    return data


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def gather_source_entries(src_root: Path) -> Dict[str, Any]:
    """Collect mcp servers from .mcp.json or inline plugin.json:mcpServers."""
    entries: Dict[str, Any] = {}
    for candidate in (src_root / ".mcp.json", src_root / "mcp.json"):
        if candidate.exists():
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    data = json.load(f)
                e = data.get("mcpServers") or data
                if isinstance(e, dict):
                    entries.update(e)
            except json.JSONDecodeError:
                continue
    # Inline in plugin.json
    manifest = _manifest.load_source_manifest(src_root)
    inline = manifest.get("mcpServers")
    if isinstance(inline, dict):
        entries.update(inline)
    elif isinstance(inline, str):
        ref = (src_root / inline).resolve()
        if ref.exists():
            try:
                with open(ref, "r", encoding="utf-8") as f:
                    data = json.load(f) or {}
                e = data.get("mcpServers") or data
                if isinstance(e, dict):
                    entries.update(e)
            except json.JSONDecodeError:
                pass
    return entries


def install(
    ctx: _io.Context,
    mcp_target: Path,
) -> List[Dict[str, str]]:
    """Merge MCP entries into ``mcp_target``. Returns list of records.

    Each record: ``{"name": <final-name>, "original_config_sha256": <hex>}``.
    """
    src_entries = gather_source_entries(ctx.src_root)
    if ctx.no_mcp:
        if src_entries:
            names = ", ".join(sorted(src_entries.keys()))
            ctx.warn("mcp_skipped",
                     f"--no-mcp set; {len(src_entries)} MCP server(s) not merged: {names}",
                     servers=list(src_entries.keys()))
            ctx.add_note(
                "## MCP servers (manual)\n\n"
                f"`--no-mcp` was set, so these servers were not merged into\n"
                f"`mcp.json`. To enable them, copy the relevant blocks from the\n"
                f"source into your `~/.cursor/mcp.json` (or the project's):\n\n"
                f"```\n{', '.join(sorted(src_entries.keys()))}\n```"
            )
        return []
    if not src_entries:
        return []
    target = _read_existing(mcp_target)
    target.setdefault("mcpServers", {})
    records: List[Dict[str, str]] = []

    for name, config in src_entries.items():
        final = name
        if name in target["mcpServers"]:
            # MCP names are tool-namespaced, so suffixing keeps cross-plugin
            # collisions silent rather than failing the install.
            suffix = ctx.plugin_name
            final = f"{name}-{suffix}"
            ctx.warn("mcp_renamed",
                     f"mcp server '{name}' already present; installed as '{final}'",
                     original=name, final=final)
        target["mcpServers"][final] = config
        records.append({"name": final, "original_config_sha256": _sha(config)})
        ctx.result.add(_io._reporter.Component(
            kind="mcp_servers",
            name=final,
            source_path="(.mcp.json or manifest mcpServers)",
            translated_path=str(mcp_target),
            transform="shaped" if final != name else "verbatim",
        ))
        ctx.result.mcp_entries.append(final)

    if not ctx.dry_run and records:
        mcp_target.parent.mkdir(parents=True, exist_ok=True)
        with open(mcp_target, "w", encoding="utf-8") as f:
            json.dump(target, f, indent=2)
            f.write("\n")
    return records


def unmerge(
    mcp_target: Path,
    records: List[Dict[str, str]],
) -> Tuple[List[str], List[str]]:
    """Remove ``records`` from ``mcp_target``. Returns (removed, kept_modified)."""
    if not mcp_target.exists() or not records:
        return [], []
    with open(mcp_target, "r", encoding="utf-8") as f:
        data = json.load(f) or {"mcpServers": {}}
    servers = data.setdefault("mcpServers", {})
    removed: List[str] = []
    kept: List[str] = []
    for r in records:
        name = r["name"]
        if name not in servers:
            continue
        current_sha = _sha(servers[name])
        if current_sha == r.get("original_config_sha256"):
            del servers[name]
            removed.append(name)
        else:
            kept.append(name)
    with open(mcp_target, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return removed, kept
