"""Shared helpers used by every mapper."""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .. import frontmatter as _fm
from .. import reporter as _reporter


@dataclass
class Context:
    src_root: Path
    dest_root: Path
    plugin_name: str
    allow_hooks: bool
    no_mcp: bool
    dry_run: bool
    rename_commands: Dict[str, str]  # original -> final
    rename_skills: Dict[str, str]
    rename_agents: Dict[str, str]
    result: _reporter.Result
    inverse_map: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    notes_lines: List[str] = field(default_factory=list)
    installed_names: Dict[str, List[str]] = field(
        default_factory=lambda: {"commands": [], "skills": [], "agents": []}
    )

    # ---- io ----

    def write(self, rel_path: str, content: str | bytes, *, origin: Optional[Path] = None,
              transform: str = "verbatim", kind: Optional[str] = None,
              name: Optional[str] = None) -> Path:
        dest = self.dest_root / rel_path
        if not self.dry_run:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, str):
                dest.write_text(content, encoding="utf-8")
            else:
                dest.write_bytes(content)
        sha = None
        if origin and origin.exists():
            sha = hashlib.sha256(origin.read_bytes()).hexdigest()
        self.inverse_map[rel_path] = {
            "origin_path": str(origin.relative_to(self.src_root)) if origin else None,
            "transform": transform,
            "original_sha256": sha,
        }
        if kind and name:
            self.result.add(_reporter.Component(
                kind=kind, name=name, source_path=str(origin) if origin else "",
                translated_path=rel_path, transform=transform, original_sha256=sha,
            ))
        return dest

    def copy_tree(self, src: Path, rel_dest: str, *, origin_kind: str = "verbatim") -> None:
        dest = self.dest_root / rel_dest
        if self.dry_run:
            for p in src.rglob("*"):
                if p.is_file():
                    rel = (Path(rel_dest) / p.relative_to(src)).as_posix()
                    self.inverse_map[rel] = {
                        "origin_path": str(p.relative_to(self.src_root)),
                        "transform": origin_kind,
                        "original_sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                    }
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        for p in src.rglob("*"):
            if p.is_file():
                rel = (Path(rel_dest) / p.relative_to(src)).as_posix()
                self.inverse_map[rel] = {
                    "origin_path": str(p.relative_to(self.src_root)),
                    "transform": origin_kind,
                    "original_sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                }

    def add_note(self, line: str) -> None:
        self.notes_lines.append(line)

    def warn(self, code: str, message: str, **detail: Any) -> None:
        self.result.add_warning(code, message, **detail)


# ---- frontmatter helpers ----

def parse_md(path: Path) -> tuple[Dict[str, Any], str]:
    return _fm.split(path.read_text(encoding="utf-8"))


def render_md(frontmatter: Dict[str, Any], body: str) -> str:
    return _fm.join(frontmatter, body)


def is_md(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() == ".md"
