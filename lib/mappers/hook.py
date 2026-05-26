"""Hooks mapper.

Translates Claude ``hooks/hooks.json`` → Cursor format:

- adds top-level ``"version": 1``
- maps PascalCase event keys → camelCase (per data/event-map.json)
- wraps hook types ``http`` and ``agent`` in generated bash command wrappers
- ``mcp_tool`` type → ``afterMCPExecution`` event with ``command`` type
- drops events with no Cursor analog and warns
- collects skill-scoped hooks lifted by the skill mapper

Generated wrapper scripts live in ``hooks/wrappers/<sha>.sh`` and are chmod +x.
They use ``$CLAUDE_PROJECT_DIR`` (Cursor alias).
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import _io


def _load_event_map(data_dir: Path) -> Dict[str, Any]:
    with open(data_dir / "event-map.json", "r", encoding="utf-8") as f:
        return json.load(f)


def _read_source_hooks(src_root: Path) -> Optional[Dict[str, Any]]:
    p = src_root / "hooks" / "hooks.json"
    if not p.exists():
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"invalid hooks.json: {e}") from e


def translate(ctx: _io.Context, data_dir: Path, lifted: Optional[List[Dict[str, Any]]] = None) -> None:
    src_hooks = _read_source_hooks(ctx.src_root)
    pending_dir = ctx.src_root / ".installer_pending_hooks"
    pending = []
    if pending_dir.is_dir():
        for f in sorted(pending_dir.glob("*.json")):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    pending.append(json.load(fh))
            except json.JSONDecodeError:
                continue

    if not src_hooks and not lifted and not pending:
        return

    if not ctx.allow_hooks:
        count = 0
        if src_hooks:
            count += sum(len(v) if isinstance(v, list) else 0
                         for v in (src_hooks.get("hooks") or src_hooks).values()
                         if isinstance(v, (list,)))
        ctx.result.skipped.append(
            f"hooks: plugin ships hook scripts (≈{count} entries); "
            f"re-run with --allow-hooks to install. Inspect: /install --show-hooks {ctx.plugin_name}"
        )
        ctx.add_note(
            "- Hooks were NOT installed (no --allow-hooks). Re-run "
            f"`/install {ctx.plugin_name} --allow-hooks` after reviewing them."
        )
        return

    event_map = _load_event_map(data_dir)
    out: Dict[str, Any] = {"version": 1}
    wrappers_rel_dir = "hooks/wrappers"

    # 1) Source hooks.json
    if src_hooks:
        events = src_hooks.get("hooks") or src_hooks
        for claude_event, scripts in events.items():
            if not isinstance(scripts, list):
                continue
            new_event = event_map["events"].get(claude_event)
            if new_event is None and claude_event in event_map.get("dropped", []):
                ctx.warn("hook_event_dropped",
                         f"hook event {claude_event!r} has no Cursor analog; skipped",
                         event=claude_event)
                continue
            if new_event is None:
                ctx.warn("hook_event_unknown",
                         f"hook event {claude_event!r} unknown; passing through unchanged",
                         event=claude_event)
                new_event = claude_event
            for entry in scripts:
                ev_key, translated = _translate_entry(
                    ctx=ctx, default_event=new_event, entry=entry,
                    wrappers_rel_dir=wrappers_rel_dir, event_map=event_map,
                )
                out.setdefault(ev_key, []).append(translated)

    # 2) Skill-scoped hooks lifted to top-level
    for item in lifted or []:
        skill = item["skill"]
        for claude_event, scripts in (item.get("hooks") or {}).items():
            if not isinstance(scripts, list):
                continue
            new_event = event_map["events"].get(claude_event, claude_event)
            for entry in scripts:
                entry = dict(entry)
                # Scope by matcher if the source did not set one.
                entry.setdefault("matcher", "")
                entry["_from_skill"] = skill
                ev_key, translated = _translate_entry(
                    ctx=ctx, default_event=new_event, entry=entry,
                    wrappers_rel_dir=wrappers_rel_dir, event_map=event_map,
                )
                out.setdefault(ev_key, []).append(translated)

    # 3) Pending hook specs emitted by other mappers (e.g. restricted-tools commands)
    for spec in pending:
        ev_key = spec.pop("event")
        out.setdefault(ev_key, []).append(spec)

    if not any(v for k, v in out.items() if k != "version"):
        return

    ctx.write(
        "hooks/hooks.json",
        json.dumps(out, indent=2) + "\n",
        origin=ctx.src_root / "hooks" / "hooks.json",
        transform="shaped",
        kind="hooks",
        name="hooks.json",
    )


def _translate_entry(
    *,
    ctx: _io.Context,
    default_event: str,
    entry: Dict[str, Any],
    wrappers_rel_dir: str,
    event_map: Dict[str, Any],
) -> tuple[str, Dict[str, Any]]:
    ev_key = default_event
    entry = dict(entry)
    t = entry.pop("type", "command")
    from_skill = entry.pop("_from_skill", None)
    if t == "mcp_tool":
        ev_key = event_map.get("mcp_tool_type_event", "afterMCPExecution")
        t = "command"
    if t in ("http", "agent"):
        wrapper_path = _emit_wrapper(ctx, wrapper_kind=t, entry=entry, rel_dir=wrappers_rel_dir,
                                     from_skill=from_skill)
        entry = {"type": "command", "command": wrapper_path}
    else:
        entry.setdefault("type", "command")
    if from_skill:
        entry["_origin"] = f"skill:{from_skill}"
    return ev_key, entry


def _emit_wrapper(
    *,
    ctx: _io.Context,
    wrapper_kind: str,
    entry: Dict[str, Any],
    rel_dir: str,
    from_skill: Optional[str],
) -> str:
    payload = json.dumps(entry, sort_keys=True).encode("utf-8")
    sha = hashlib.sha256(payload).hexdigest()[:12]
    fname = f"{wrapper_kind}-{sha}.sh"
    rel = f"{rel_dir}/{fname}"
    if wrapper_kind == "http":
        url = entry.get("url", "")
        method = entry.get("method", "POST").upper()
        body = entry.get("body", "")
        headers = entry.get("headers") or {}
        header_args = " ".join(f"-H {repr(f'{k}: {v}')}" for k, v in headers.items())
        script = textwrap.dedent(f"""\
            #!/usr/bin/env bash
            # Auto-generated by /install — wraps a Claude `http` hook.
            # Plugin: {ctx.plugin_name}
            set -euo pipefail
            payload=$(cat)
            curl -sS -X {method} {header_args} --data-binary "$payload" {repr(url)}
        """)
    else:
        # agent: invoke the Cursor agent CLI with the hook payload as input.
        agent_prompt = entry.get("prompt") or entry.get("command") or ""
        script = textwrap.dedent(f"""\
            #!/usr/bin/env bash
            # Auto-generated by /install — wraps a Claude `agent` hook.
            # Plugin: {ctx.plugin_name}
            set -euo pipefail
            payload=$(cat)
            cursor-agent --prompt {repr(agent_prompt)} <<< "$payload"
        """)
    ctx.write(rel, script, origin=None, transform="generated", kind="hooks",
              name=fname)
    if not ctx.dry_run:
        full = ctx.dest_root / rel
        mode = full.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        os.chmod(full, mode)
    return "${CLAUDE_PROJECT_DIR}/" + rel
