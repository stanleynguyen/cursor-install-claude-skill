"""Name-collision detection and resolution.

Resolution order on every install:
1. RESERVED_NAMES  (hard fail unless --rename or --force)
2. CURSOR_BUILTINS (hard fail unless --rename or --force)
3. cross-plugin    (hard fail unless --rename or --force)
4. within-plugin   (always fails — source plugin bug)

The output of ``resolve_names`` is a mapping ``original -> final`` that the
mappers consult when writing files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple


@dataclass
class Collision:
    kind: str  # "command" | "skill" | "agent"
    name: str
    reason: str  # "reserved" | "builtin" | "cross-plugin" | "within-plugin"
    detail: str = ""

    def __str__(self) -> str:
        return f"/{self.name} [{self.kind}]: {self.reason} — {self.detail}"


@dataclass
class CollisionError(Exception):
    collisions: List[Collision]
    renames: Dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        lines = ["Cannot install: name collisions detected."]
        for c in self.collisions:
            lines.append(f"  /{c.name} [{c.kind}]")
            if c.detail:
                lines.append(f"     {c.detail}")
            lines.append(f"     fix: --rename {c.name}=<new>")
        lines.append("Re-run with --rename <old>=<new> (repeatable) or --force to overwrite.")
        return "\n".join(lines)


def resolve_names(
    *,
    proposed_commands: List[str],
    proposed_skills: List[str],
    proposed_agents: List[str],
    reserved: Set[str],
    builtins: Set[str],
    taken_commands: Dict[str, str],  # name -> plugin
    taken_skills: Dict[str, str],
    taken_agents: Dict[str, str],
    renames: Dict[str, str],
    force: bool,
    current_plugin: str,
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    """Returns three (original -> final) maps for commands, skills, agents.

    Raises CollisionError when unresolved collisions exist and --force is off.
    """
    collisions: List[Collision] = []

    def _check(kind: str, names: List[str], reserved_set: Set[str], builtins_set: Set[str],
               taken: Dict[str, str], applied_renames: Dict[str, str]) -> Dict[str, str]:
        final_map: Dict[str, str] = {}
        seen_finals: Set[str] = set()
        for original in names:
            final = renames.get(original, original)
            # Within-plugin collisions (always fail; not user-fixable)
            if final in seen_finals:
                collisions.append(Collision(
                    kind=kind, name=original, reason="within-plugin",
                    detail=f"plugin '{current_plugin}' ships two {kind}s with the same final name '{final}'",
                ))
                continue
            # Reserved
            if final in reserved_set and not force:
                collisions.append(Collision(
                    kind=kind, name=original, reason="reserved",
                    detail=f"'{final}' is reserved by the installer",
                ))
                continue
            # Builtin
            if final in builtins_set and not force:
                collisions.append(Collision(
                    kind=kind, name=original, reason="builtin",
                    detail=f"'{final}' is a Cursor built-in",
                ))
                continue
            # Already-installed (other plugin)
            taker = taken.get(final)
            if taker and taker != current_plugin and not force:
                collisions.append(Collision(
                    kind=kind, name=original, reason="cross-plugin",
                    detail=f"'{final}' already installed by plugin '{taker}'",
                ))
                continue
            final_map[original] = final
            seen_finals.add(final)
            if original != final:
                applied_renames[original] = final
        return final_map

    applied: Dict[str, str] = {}
    cmd_map = _check("command", proposed_commands, reserved, builtins, taken_commands, applied)
    skill_map = _check("skill", proposed_skills, reserved, builtins, taken_skills, applied)
    agent_map = _check("agent", proposed_agents, reserved, builtins, taken_agents, applied)

    if collisions:
        raise CollisionError(collisions=collisions, renames=applied)
    return cmd_map, skill_map, agent_map


def parse_renames(items: List[str]) -> Dict[str, str]:
    """Parse repeatable ``--rename old=new`` flag values."""
    out: Dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--rename expects old=new, got {item!r}")
        old, _, new = item.partition("=")
        old = old.strip().lstrip("/")
        new = new.strip().lstrip("/")
        if not old or not new:
            raise ValueError(f"--rename old=new requires both sides: {item!r}")
        out[old] = new
    return out
