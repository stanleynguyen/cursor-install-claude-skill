"""Cross-process file lock for installed.json.

Uses ``fcntl.flock`` on Unix; this is a no-op fallback on platforms that lack
it. Holds an exclusive lock for the duration of every install/uninstall/update.

Stale-lock recovery: if the lock file's mtime is older than ``STALE_AFTER``
seconds and the lock cannot be acquired, the caller is told to use --force
to steal it (we never silently steal — the user has to opt in).
"""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path
from typing import Iterator, Optional

try:
    import fcntl  # type: ignore
    _HAS_FCNTL = True
except Exception:  # pragma: no cover - non-unix
    _HAS_FCNTL = False


STALE_AFTER = 300  # seconds


class LockBusy(RuntimeError):
    """Raised when the install lock is already held by another process."""


@contextlib.contextmanager
def exclusive(path: Path, *, steal_stale: bool = False, timeout: float = 0.0) -> Iterator[None]:
    """Acquire an exclusive lock on ``path``.

    - ``timeout`` of 0 = try once, then raise LockBusy.
    - ``steal_stale=True`` removes a lock file whose mtime is > STALE_AFTER s.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if not _HAS_FCNTL:
        # Best-effort: create-and-pray. Single-machine, non-Unix fallback.
        with open(path, "a"):
            pass
        try:
            yield
        finally:
            return

    fd: Optional[int] = None
    deadline = time.monotonic() + timeout
    while True:
        if steal_stale and path.exists():
            try:
                if (time.time() - path.stat().st_mtime) > STALE_AFTER:
                    path.unlink()
            except FileNotFoundError:
                pass
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            os.close(fd)
            fd = None
            if time.monotonic() >= deadline:
                raise LockBusy(
                    f"install lock at {path} is held by another process; "
                    "rerun later or pass --force to steal a stale lock"
                )
            time.sleep(0.25)
    try:
        # Refresh mtime so other waiters see a fresh lock.
        try:
            os.utime(str(path), None)
        except OSError:
            pass
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
