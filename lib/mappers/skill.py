"""Skills mapper.

Claude and Cursor both use ``skills/<name>/SKILL.md`` with shared YAML
frontmatter. The mapper:

- copies bundled resources (scripts/, references/, assets/, *) verbatim
- rewrites the SKILL.md frontmatter:
    * ``paths:`` → removed, appended to ``description``
    * ``hooks:`` → removed (lifted to top-level hooks/hooks.json by hook mapper)
    * ``allowed-tools`` passes through (experimental in Cursor)
    * ``disable-model-invocation`` passes through
- renames the folder if the rename map applied to this skill
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

from . import _io


def collect_lifted_hooks(src_root: Path) -> List[Dict[str, Any]]:
    """Return the list of ``hooks`` entries lifted from skill frontmatter.

    Each entry is a dict shaped ``{"skill": <name>, "hooks": <orig>}``.
    """
    lifted: List[Dict[str, Any]] = []
    skills_dir = src_root / "skills"
    if not skills_dir.is_dir():
        return lifted
    for skill_dir in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        md = skill_dir / "SKILL.md"
        if not md.exists():
            continue
        try:
            fm, _ = _io.parse_md(md)
        except Exception:
            continue
        if "hooks" in fm and fm["hooks"]:
            lifted.append({"skill": skill_dir.name, "hooks": fm["hooks"]})
    return lifted


def collect_names(src_root: Path) -> List[str]:
    skills_dir = src_root / "skills"
    if not skills_dir.is_dir():
        return []
    names: List[str] = []
    for d in sorted(skills_dir.iterdir()):
        if not d.is_dir():
            continue
        md = d / "SKILL.md"
        if not md.exists():
            continue
        try:
            fm, _ = _io.parse_md(md)
        except Exception:
            fm = {}
        names.append(str(fm.get("name") or d.name))
    return names


def translate(ctx: _io.Context) -> None:
    skills_dir = ctx.src_root / "skills"
    if not skills_dir.is_dir():
        return

    for skill_dir in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        md = skill_dir / "SKILL.md"
        if not md.exists():
            continue
        try:
            fm, body = _io.parse_md(md)
        except Exception as e:
            ctx.warn("skill_parse_error",
                     f"failed to parse {skill_dir.name}/SKILL.md: {e}",
                     skill=skill_dir.name)
            continue

        original_name = str(fm.get("name") or skill_dir.name)
        final_name = ctx.rename_skills.get(original_name, original_name)
        new_fm, transform = _rewrite_frontmatter(fm, final_name)

        # Copy bundled subdirs verbatim (scripts/, references/, assets/, etc.)
        rel_root = f"skills/{final_name}"
        for child in sorted(skill_dir.iterdir()):
            if child.name == "SKILL.md":
                continue
            if child.is_dir():
                ctx.copy_tree(child, f"{rel_root}/{child.name}")
            else:
                ctx.write(
                    f"{rel_root}/{child.name}",
                    child.read_bytes(),
                    origin=child,
                    transform="verbatim",
                )

        # Write the rewritten SKILL.md
        ctx.write(
            f"{rel_root}/SKILL.md",
            _io.render_md(new_fm, body),
            origin=md,
            transform=transform,
            kind="skills",
            name=final_name,
        )
        ctx.installed_names["skills"].append(final_name)


def _rewrite_frontmatter(fm: Dict[str, Any], final_name: str) -> Tuple[Dict[str, Any], str]:
    """Return (new_fm, transform_label). Transform is 'verbatim' if untouched."""
    new_fm: Dict[str, Any] = {}
    transform = "verbatim"
    description = fm.get("description")
    paths = fm.get("paths")
    if paths:
        # Append path-trigger sentence so the model knows when to activate.
        if isinstance(paths, list):
            patterns = ", ".join(f"`{p}`" for p in paths)
        else:
            patterns = f"`{paths}`"
        suffix = f" Use when working with files matching {patterns}."
        description = (description or "").rstrip()
        if not description.endswith("."):
            description += "."
        description = description + suffix
        transform = "shaped"

    for k, v in fm.items():
        if k == "paths":
            continue
        if k == "hooks":
            continue
        if k == "name":
            new_fm["name"] = final_name
            continue
        if k == "description":
            continue
        new_fm[k] = v
    # Ensure required fields
    new_fm["name"] = final_name
    if description is not None:
        new_fm["description"] = description
    elif "description" in fm:
        new_fm["description"] = fm["description"]
    # Move name + description to the top in a stable order
    ordered: Dict[str, Any] = {}
    for k in ("name", "description"):
        if k in new_fm:
            ordered[k] = new_fm.pop(k)
    ordered.update(new_fm)
    return ordered, transform
