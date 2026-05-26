"""Append-only JSONL event log.

Every install/uninstall/update writes structured events here so a debugger can
reconstruct what happened without re-running the installer. Logs land at
``~/.cursor/plugins/local/_installer/logs/<UTC-date>.jsonl``; one file per UTC
day. Each line is a self-contained JSON object with a ``ts`` (RFC 3339 UTC)
plus an ``event`` and arbitrary detail keys.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from pathlib import Path
from typing import Any


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def log(event: str, log_dir: Path, **detail: Any) -> None:
    """Append a single event. Never raises — logging must not break the install."""
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        date = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
        path = log_dir / f"{date}.jsonl"
        record = {"ts": _now(), "pid": os.getpid(), "event": event}
        record.update(detail)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, sort_keys=True))
            f.write("\n")
    except Exception:
        pass
