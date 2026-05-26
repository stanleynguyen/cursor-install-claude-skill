"""Structured output: warnings, results, and human/JSON renderers."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Component:
    kind: str
    name: str
    source_path: str
    translated_path: str
    transform: str = "verbatim"  # verbatim | shaped | generated
    original_sha256: Optional[str] = None
    notes: List[str] = field(default_factory=list)


@dataclass
class Warning_:
    code: str
    message: str
    detail: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Result:
    plugin: str
    source: str
    ref: Optional[str]
    scope: str
    install_path: str
    original_kind: str
    components: List[Component] = field(default_factory=list)
    warnings: List[Warning_] = field(default_factory=list)
    renames: Dict[str, str] = field(default_factory=dict)
    mcp_entries: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    dry_run: bool = False
    notes_path: Optional[str] = None

    def add_warning(self, code: str, message: str, **detail: Any) -> None:
        self.warnings.append(Warning_(code=code, message=message, detail=detail))

    def add(self, c: Component) -> None:
        self.components.append(c)

    def count(self, kind: str) -> int:
        return sum(1 for c in self.components if c.kind == kind)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plugin": self.plugin,
            "source": self.source,
            "ref": self.ref,
            "scope": self.scope,
            "install_path": self.install_path,
            "original_kind": self.original_kind,
            "components": [c.__dict__ for c in self.components],
            "warnings": [
                {"code": w.code, "message": w.message, "detail": w.detail}
                for w in self.warnings
            ],
            "renames": self.renames,
            "mcp_entries": self.mcp_entries,
            "skipped": self.skipped,
            "dry_run": self.dry_run,
            "notes_path": self.notes_path,
        }


def render_human(result: Result) -> str:
    out: List[str] = []
    prefix = "DRY-RUN " if result.dry_run else ""
    out.append(
        f"{prefix}Installed '{result.plugin}' from {result.source}"
        + (f"@{result.ref}" if result.ref else "")
        + f" → {result.install_path}"
    )
    counts = {}
    for c in result.components:
        counts[c.kind] = counts.get(c.kind, 0) + 1
    for kind in ("skills", "commands", "agents", "hooks", "mcp_servers", "output_styles"):
        if kind in counts:
            out.append(f"  ✓ {counts[kind]} {kind}")
    if result.mcp_entries:
        out.append(f"  ✓ MCP entries merged: {', '.join(result.mcp_entries)}")
    if result.renames:
        for old, new in result.renames.items():
            out.append(f"  ✓ renamed /{old} → /{new}")
    for s in result.skipped:
        out.append(f"  ⚠ SKIPPED: {s}")
    for w in result.warnings:
        out.append(f"  ⚠ {w.code}: {w.message}")
    if result.notes_path:
        out.append(f"  See {result.notes_path} for manual steps.")
    if not result.dry_run:
        out.append("Reload the Cursor window (Cmd+Shift+P → Reload Window) to register new commands/skills.")
    return "\n".join(out)


def emit(result: Result, as_json: bool, stream=sys.stdout) -> None:
    if as_json:
        stream.write(json.dumps(result.to_dict(), indent=2))
        stream.write("\n")
    else:
        stream.write(render_human(result) + "\n")
