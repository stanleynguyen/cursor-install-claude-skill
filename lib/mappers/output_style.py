"""Output styles → manually-invoked skills.

Each ``outputStyles/<name>.md`` becomes ``skills/<name>/SKILL.md`` (no
``-style`` suffix — collisions with same-named skills go through the regular
``--rename`` flow) with:

    name: <name>
    description: <orig description>. Apply the <name> output style.
    disable-model-invocation: true
"""

from __future__ import annotations

from pathlib import Path
from typing import List

from . import _io


def collect_names(src_root: Path) -> List[str]:
    d = src_root / "outputStyles"
    if not d.is_dir():
        return []
    out: List[str] = []
    for md in sorted(d.glob("*.md")):
        try:
            fm, _ = _io.parse_md(md)
        except Exception:
            fm = {}
        out.append(str(fm.get("name") or md.stem))
    return out


def translate(ctx: _io.Context) -> None:
    d = ctx.src_root / "outputStyles"
    if not d.is_dir():
        return
    for md in sorted(d.glob("*.md")):
        try:
            fm, body = _io.parse_md(md)
        except Exception as e:
            ctx.warn("output_style_parse_error",
                     f"failed to parse outputStyles/{md.name}: {e}",
                     output_style=md.stem)
            continue
        original = str(fm.get("name") or md.stem)
        final = ctx.rename_skills.get(original, original)
        description = (fm.get("description") or "").rstrip()
        if description and not description.endswith("."):
            description += "."
        description = f"{description} Apply the {final} output style." if description else f"Apply the {final} output style."
        new_fm = {
            "name": final,
            "description": description,
            "disable-model-invocation": True,
        }
        ctx.write(
            f"skills/{final}/SKILL.md",
            _io.render_md(new_fm, body),
            origin=md,
            transform="shaped",
            kind="output_styles",
            name=final,
        )
        ctx.installed_names["skills"].append(final)
