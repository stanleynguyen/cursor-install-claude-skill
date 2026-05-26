"""Installed-plugin state (``installed.json``).

Single source of truth for what has been installed, where it came from, what
its components are, and which MCP entries it owns. Written atomically via
tmp+rename and guarded by ``lib.lock`` for every mutation.

Schema (lib.state.SCHEMA_VERSION = 1):

    {
      "schema_version": 1,
      "plugins": {
        "<plugin-name>": {
          "source": "...",
          "subdir": "frontend-design" | null,
          "ref":    "...",
          "version": "...",
          "scope":   "user" | "project",
          "installed_at": "ISO-8601",
          "original_kind": "claude" | "cursor" | "hybrid" | "inferred",
          "components": {"skills": int, ...},
          "mcp_entries": [{"name": "...", "original_config_sha256": "..."}],
          "renames":  {"old": "new", ...},
          "warnings": ["...", ...],
          "install_path": "...",
          "mcp_path":     "..."
        }
      }
    }
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 1


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class State:
    """Wraps installed.json read/write. Always use under a ``lib.lock`` ctx."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._data: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"schema_version": SCHEMA_VERSION, "plugins": {}}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError:
            # Don't auto-recover: the user should see this.
            raise
        if data.get("schema_version") != SCHEMA_VERSION:
            # Forward-compatible: we keep the data and re-stamp on next save.
            data["schema_version"] = SCHEMA_VERSION
        data.setdefault("plugins", {})
        return data

    # -- queries -----------------------------------------------------

    @property
    def plugins(self) -> Dict[str, Dict[str, Any]]:
        return self._data["plugins"]

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        return self._data["plugins"].get(name)

    def names(self) -> List[str]:
        return sorted(self._data["plugins"].keys())

    def all_taken_names(self, kind: str) -> Dict[str, str]:
        """Return ``{name: plugin}`` for all names of a given kind across plugins.

        ``kind`` is one of: ``commands``, ``skills``, ``agents``.
        """
        out: Dict[str, str] = {}
        for plugin, info in self._data["plugins"].items():
            installed = info.get("installed_names", {}).get(kind, [])
            for n in installed:
                out[n] = plugin
        return out

    # -- mutations ---------------------------------------------------

    def upsert(self, name: str, record: Dict[str, Any]) -> None:
        self._data["plugins"][name] = record

    def remove(self, name: str) -> Optional[Dict[str, Any]]:
        return self._data["plugins"].pop(name, None)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            prefix=".installed.", suffix=".json.tmp", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, sort_keys=True)
                f.write("\n")
            os.replace(tmp_path, self.path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass
            raise
