"""Reserved command names and Cursor built-ins."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Set

# Installer's own command and any other names we forbid.
RESERVED_NAMES: Set[str] = {"install"}


def load_builtins(data_dir: Path) -> Set[str]:
    """Load Cursor built-in command names from data/cursor-builtins.json."""
    path = data_dir / "cursor-builtins.json"
    if not path.exists():
        return set()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return set(data.get("names") or [])
