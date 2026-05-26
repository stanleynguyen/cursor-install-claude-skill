"""Subagents mapper.

Maps Claude subagent frontmatter to the Cursor subset. The plan rules (§6.3):

- pass through: ``name``, ``description``, ``model``, ``background``
- ``tools: [...]`` whitelist:
    * if all entries are in READ_ONLY_TOOLS → emit ``readonly: true`` and
      preserve the original whitelist as a comment in the body
    * otherwise drop with a loud warning
- drop with warning: ``disallowedTools``, ``effort``, ``maxTurns``,
  ``isolation``, ``memory``, ``skills``, ``permissionMode``
- body passes through verbatim
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

from . import _io


READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "BashOutput", "LS"}

CLAUDE_ONLY_FIELDS = (
    "disallowedTools", "effort", "maxTurns", "isolation",
    "memory", "skills", "permissionMode",
)


def collect_names(src_root: Path) -> List[str]:
    a_dir = src_root / "agents"
    if not a_dir.is_dir():
        return []
    names: List[str] = []
    for md in sorted(a_dir.glob("*.md")):
        try:
            fm, _ = _io.parse_md(md)
        except Exception:
            fm = {}
        names.append(str(fm.get("name") or md.stem))
    return names


def translate(ctx: _io.Context) -> None:
    a_dir = ctx.src_root / "agents"
    if not a_dir.is_dir():
        return

    for md in sorted(a_dir.glob("*.md")):
        try:
            fm, body = _io.parse_md(md)
        except Exception as e:
            ctx.warn("agent_parse_error",
                     f"failed to parse agents/{md.name}: {e}", agent=md.stem)
            continue
        original_name = str(fm.get("name") or md.stem)
        final_name = ctx.rename_agents.get(original_name, original_name)
        new_fm, dropped, body = _rewrite(fm, body, final_name)
        for f in dropped:
            ctx.warn("agent_field_dropped",
                     f"agent '{final_name}' declared `{f}`; dropped (Cursor has no equivalent)",
                     agent=final_name, field=f)
        transform = "shaped" if (dropped or final_name != original_name) else "verbatim"
        ctx.write(
            f"agents/{final_name}.md",
            _io.render_md(new_fm, body),
            origin=md,
            transform=transform,
            kind="agents",
            name=final_name,
        )
        ctx.installed_names["agents"].append(final_name)


def _rewrite(fm: Dict[str, Any], body: str, final_name: str) -> Tuple[Dict[str, Any], List[str], str]:
    out: Dict[str, Any] = {"name": final_name}
    dropped: List[str] = []
    if "description" in fm:
        out["description"] = fm["description"]
    if "model" in fm:
        out["model"] = fm["model"]
    if "background" in fm:
        out["background"] = fm["background"]

    tools = fm.get("tools")
    if tools:
        if isinstance(tools, list) and all(t in READ_ONLY_TOOLS for t in tools):
            out["readonly"] = True
            body = (
                f"<!-- original Claude tools whitelist (now readonly:true): "
                f"{', '.join(tools)} -->\n\n" + body
            )
        else:
            dropped.append("tools")

    for f in CLAUDE_ONLY_FIELDS:
        if f in fm:
            dropped.append(f)
    return out, dropped, body
