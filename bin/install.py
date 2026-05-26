#!/usr/bin/env python3
"""Cursor `/install` — install Claude / Cursor plugins into Cursor.

Stdlib-only Python 3.9+.

Modes:

    install.py <source> [flags]
    install.py --list
    install.py --uninstall <name>
    install.py --update <name>
    install.py --show-hooks <name>
    install.py --resolve <name>     # internal: helps install.md decide

Exit codes:
    0 success
    1 user error
    2 unresolved conflict (need --rename / --force / --allow-hooks)
    3 partial install with warnings the user must read
    4 internal bug
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Make the sibling ``lib`` importable regardless of cwd.
SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from lib import conflicts, detect, frontmatter, jsonl_log, lock, manifest, reporter, reserved, source, state  # noqa: E402
from lib.mappers import _io as mio  # noqa: E402
from lib.mappers import agent as m_agent  # noqa: E402
from lib.mappers import command as m_cmd  # noqa: E402
from lib.mappers import hook as m_hook  # noqa: E402
from lib.mappers import mcp as m_mcp  # noqa: E402
from lib.mappers import output_style as m_os  # noqa: E402
from lib.mappers import skill as m_skill  # noqa: E402
from lib.mappers import unsupported as m_un  # noqa: E402


DATA_DIR = PACKAGE_ROOT / "data"
USER_CURSOR = Path.home() / ".cursor"
INSTALLER_HOME = USER_CURSOR / "plugins" / "local" / "_installer"
STATE_PATH = INSTALLER_HOME / "state" / "installed.json"
LOCK_PATH = INSTALLER_HOME / "state" / ".lock"
LOG_DIR = INSTALLER_HOME / "logs"


# --------------------------- CLI ---------------------------

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="install", add_help=True)
    p.add_argument("source", nargs="?", help="GitHub shorthand, URL, or local path.")
    p.add_argument("--project", action="store_true",
                   help="Install into <cwd>/.cursor/plugins/local instead of ~/.cursor/...")
    p.add_argument("--user", action="store_true", help="Force user-global scope (default).")
    p.add_argument("--plugin", action="append", default=[],
                   help="For multi-plugin sources, pick one plugin (repeatable).")
    p.add_argument("--all", action="store_true",
                   help="For multi-plugin sources, install all without prompting.")
    p.add_argument("--rename", action="append", default=[],
                   help="Resolve a name collision: --rename old=new (repeatable).")
    p.add_argument("--no-commit", action="store_true",
                   help="With --project, also append the install dir to .gitignore.")
    p.add_argument("--no-mcp", action="store_true", help="Skip MCP server merge.")
    p.add_argument("--allow-hooks", action="store_true",
                   help="Required to install plugins that ship hook scripts.")
    p.add_argument("--dry-run", action="store_true",
                   help="Show what would change; no writes, no MCP merge.")
    p.add_argument("--force", action="store_true",
                   help="Overwrite conflicts, accept downgrades.")
    p.add_argument("--token", help="GitHub PAT (also reads GH_TOKEN env).")
    p.add_argument("--json", action="store_true",
                   help="Emit machine-readable JSON on stdout.")
    p.add_argument("--list", action="store_true",
                   help="List installed plugins and exit.")
    p.add_argument("--uninstall", help="Remove an installed plugin by name.")
    p.add_argument("--update", help="Re-fetch source and reinstall a plugin.")
    p.add_argument("--show-hooks", help="Print all hook scripts shipped by a plugin.")
    p.add_argument("--resolve", help="(internal) classify a bare name for install.md.")
    return p


def _scope_dir(project: bool) -> Path:
    if project:
        return Path.cwd() / ".cursor"
    return USER_CURSOR


def _plugins_dir(scope_root: Path) -> Path:
    return scope_root / "plugins" / "local"


def _mcp_path(scope_root: Path) -> Path:
    return scope_root / "mcp.json"


# --------------------------- modes ---------------------------

def cmd_list(args: argparse.Namespace) -> int:
    if not STATE_PATH.exists():
        if args.json:
            print(json.dumps({"plugins": []}))
        else:
            print("(no plugins installed)")
        return 0
    with lock.exclusive(LOCK_PATH, timeout=2.0):
        st = state.State(STATE_PATH)
    if args.json:
        print(json.dumps({"plugins": st.plugins}, indent=2))
        return 0
    if not st.plugins:
        print("(no plugins installed)")
        return 0
    rows = [["NAME", "SOURCE", "REF", "SCOPE", "INSTALLED"]]
    for name in st.names():
        info = st.get(name) or {}
        rows.append([
            name,
            info.get("source", "?"),
            (info.get("ref") or "")[:10],
            info.get("scope", "?"),
            info.get("installed_at", "?")[:19],
        ])
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for i, row in enumerate(rows):
        print("  ".join(cell.ljust(widths[j]) for j, cell in enumerate(row)))
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    name = args.uninstall
    with lock.exclusive(LOCK_PATH, timeout=5.0,
                        steal_stale=args.force):
        st = state.State(STATE_PATH)
        info = st.get(name)
        if not info:
            sys.stderr.write(f"plugin not installed: {name}\n")
            return 1
        scope_root = USER_CURSOR if info.get("scope") == "user" else (Path(info.get("install_path", "")).parents[2] if info.get("install_path") else USER_CURSOR)
        install_path = Path(info["install_path"])
        mcp_path = Path(info.get("mcp_path") or _mcp_path(scope_root))

        # MCP unmerge
        removed, kept = m_mcp.unmerge(mcp_path, info.get("mcp_entries", []))
        # Directory removal
        if install_path.exists():
            shutil.rmtree(install_path)
        st.remove(name)
        st.save()

    jsonl_log.log("uninstall", LOG_DIR, plugin=name,
                  removed_mcp=removed, kept_mcp=kept)
    print(f"Removed plugin '{name}' from {install_path}")
    if removed:
        print(f"  unmerged MCP entries: {', '.join(removed)}")
    if kept:
        print(f"  KEPT user-modified MCP entries: {', '.join(kept)} (remove manually if needed)")
    return 0


def cmd_show_hooks(args: argparse.Namespace) -> int:
    name = args.show_hooks
    with lock.exclusive(LOCK_PATH, timeout=2.0):
        st = state.State(STATE_PATH)
        info = st.get(name)
    if not info:
        sys.stderr.write(f"plugin not installed: {name}\n")
        return 1
    install_path = Path(info["install_path"])
    inv_path = install_path / ".installer" / "inverse_map.json"
    hooks_path = install_path / "hooks" / "hooks.json"
    if not hooks_path.exists():
        print(f"No hooks installed for '{name}'.")
        return 0
    print(f"# hooks/hooks.json for '{name}'\n")
    print(hooks_path.read_text(encoding="utf-8"))
    if inv_path.exists():
        inv = json.loads(inv_path.read_text(encoding="utf-8"))
        print("\n# Wrapper scripts → origin paths\n")
        for translated, meta in sorted(inv.items()):
            if translated.startswith("hooks/wrappers/"):
                print(f"  {translated}  ← {meta.get('origin_path') or '(generated)'}")
                wp = install_path / translated
                if wp.exists():
                    print("    --- script ---")
                    for line in wp.read_text(encoding="utf-8").splitlines():
                        print(f"    {line}")
                    print("    --- end ---")
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    """Tell the LLM in install.md whether a bare name is an installed plugin."""
    name = args.resolve
    out: Dict[str, Any] = {"name": name}
    if STATE_PATH.exists():
        with lock.exclusive(LOCK_PATH, timeout=2.0):
            st = state.State(STATE_PATH)
        info = st.get(name)
        if info:
            out["kind"] = "installed_plugin"
            out["info"] = info
            print(json.dumps(out, indent=2))
            return 0
    out["kind"] = "unknown"
    out["hint"] = (
        "Bare name with no slash and no install record. Likely a Cursor "
        "Marketplace name — direct the user to the IDE marketplace panel "
        "(Cmd+Shift+P → 'Marketplace')."
    )
    print(json.dumps(out, indent=2))
    return 1


def cmd_update(args: argparse.Namespace) -> int:
    name = args.update
    with lock.exclusive(LOCK_PATH, timeout=5.0):
        st = state.State(STATE_PATH)
        info = st.get(name)
        if not info:
            sys.stderr.write(f"plugin not installed: {name}\n")
            return 1
    new_args = argparse.Namespace(**vars(args))
    new_args.source = info["source"] + (f"@{info['ref']}" if info.get("ref") else "")
    new_args.plugin = [info["subdir"]] if info.get("subdir") else []
    new_args.update = None  # avoid recursion
    # Run uninstall first.
    un = argparse.Namespace(uninstall=name, force=False, json=args.json)
    cmd_uninstall(un)
    return cmd_install(new_args)


# --------------------------- install ---------------------------

def cmd_install(args: argparse.Namespace) -> int:
    if not args.source:
        sys.stderr.write("missing source. Usage: /install <owner/repo|url|path> [flags]\n")
        return 1

    token = args.token or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    rename_map = conflicts.parse_renames(args.rename)
    scope_root = _scope_dir(args.project)
    plugins_root = _plugins_dir(scope_root)
    mcp_target = _mcp_path(scope_root)

    jsonl_log.log("install_start", LOG_DIR, source=args.source,
                  scope=("project" if args.project else "user"),
                  dry_run=args.dry_run)

    # Acquire the global lock once for the whole install pass (including any
    # transitively-resolved dependencies).
    with lock.exclusive(LOCK_PATH, timeout=10.0, steal_stale=args.force):
        st = state.State(STATE_PATH)
        results, actions_accum, exit_code = _install_recursive(
            source_spec=args.source, args=args, st=st, scope_root=scope_root,
            plugins_root=plugins_root, mcp_target=mcp_target,
            rename_map=rename_map, token=token, visited=set(), depth=0,
        )
        if not args.dry_run:
            st.save()

    # Emit results
    for r in results:
        reporter.emit(r, as_json=args.json, stream=sys.stdout)
        if not args.json:
            print()
    if actions_accum:
        payload = {"requires_followup": actions_accum}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print("\nFollow-up required:")
            for a in actions_accum:
                kind = a.get("kind", "?")
                if kind == "ide_marketplace_dep":
                    print(f"  - dependency '{a['name']}' (for {a['for_plugin']}): "
                          f"install via the Cursor marketplace panel.")
                elif kind == "dependency_cycle":
                    print(f"  - dependency cycle: {a['spec']} (skipped)")
                elif kind == "userConfig":
                    print(f"  - userConfig required: see INSTALL_NOTES.md")
                else:
                    print(f"  - {kind}: see INSTALL_NOTES.md")
        exit_code = max(exit_code, 3)

    jsonl_log.log("install_done", LOG_DIR, source=args.source,
                  exit_code=exit_code, results=len(results))
    return exit_code


def _install_recursive(
    *,
    source_spec: str,
    args: argparse.Namespace,
    st: state.State,
    scope_root: Path,
    plugins_root: Path,
    mcp_target: Path,
    rename_map: Dict[str, str],
    token: Optional[str],
    visited: set,
    depth: int,
) -> Tuple[List[reporter.Result], List[Dict[str, Any]], int]:
    """Recursively install ``source_spec`` and any of its source-spec deps."""
    if source_spec in visited:
        return [], [{"kind": "dependency_cycle", "spec": source_spec}], 0
    if depth > 8:
        return [], [{"kind": "dependency_depth_exceeded", "spec": source_spec}], 3
    visited.add(source_spec)

    try:
        resolved = source.resolve(source_spec, token=token)
    except (ValueError, RuntimeError) as e:
        sys.stderr.write(f"{e}\n")
        jsonl_log.log("source_resolve_failed", LOG_DIR,
                      source=source_spec, error=str(e))
        return [], [], 1

    try:
        kind = detect.classify(resolved.path)
        plugins_to_install = _select_plugins(resolved.path, kind, args)
        if plugins_to_install is None:
            return [], [], 2

        results: List[reporter.Result] = []
        actions: List[Dict[str, Any]] = []
        exit_code = 0

        for sub_name, sub_root in plugins_to_install:
            sub_kind = detect.classify(sub_root)
            sub_manifest = manifest.load_source_manifest(sub_root)

            # Process dependencies BEFORE installing this plugin.
            dep_actions, dep_results, dep_code = _process_deps(
                sub_manifest=sub_manifest, parent_plugin=sub_name, args=args,
                st=st, scope_root=scope_root, plugins_root=plugins_root,
                mcp_target=mcp_target, token=token, visited=visited, depth=depth,
            )
            results.extend(dep_results)
            actions.extend(dep_actions)
            exit_code = max(exit_code, dep_code)

            try:
                r, sub_actions = _install_one(
                    st=st, sub_name=sub_name, sub_root=sub_root, sub_kind=sub_kind,
                    scope_root=scope_root, plugins_root=plugins_root,
                    mcp_target=mcp_target, args=args, rename_map=rename_map,
                    token=token, source_spec=source_spec, source_ref=resolved.ref,
                )
            except conflicts.CollisionError as ce:
                sys.stderr.write(str(ce) + "\n")
                jsonl_log.log("collision", LOG_DIR, plugin=sub_name,
                              source=source_spec,
                              collisions=[c.__dict__ for c in ce.collisions])
                exit_code = max(exit_code, 2)
                continue
            except Exception as e:
                sys.stderr.write(
                    f"failed to install {sub_name}: {e}\n{traceback.format_exc()}\n"
                )
                jsonl_log.log("install_error", LOG_DIR, plugin=sub_name,
                              source=source_spec, error=str(e),
                              traceback=traceback.format_exc())
                exit_code = max(exit_code, 4)
                continue
            results.append(r)
            actions.extend(sub_actions)
            if r.warnings or r.skipped:
                exit_code = max(exit_code, 3)

        return results, actions, exit_code

    finally:
        if resolved.cleanup:
            shutil.rmtree(resolved.cleanup, ignore_errors=True)


def _process_deps(
    *,
    sub_manifest: Dict[str, Any],
    parent_plugin: str,
    args: argparse.Namespace,
    st: state.State,
    scope_root: Path,
    plugins_root: Path,
    mcp_target: Path,
    token: Optional[str],
    visited: set,
    depth: int,
) -> Tuple[List[Dict[str, Any]], List[reporter.Result], int]:
    """Recurse on source-spec deps; surface bare-name deps as actions."""
    raw = sub_manifest.get("dependencies") or []
    if isinstance(raw, dict):
        deps = list(raw.keys())
    elif isinstance(raw, str):
        deps = [raw]
    elif isinstance(raw, list):
        deps = [str(d) for d in raw]
    else:
        deps = []

    actions: List[Dict[str, Any]] = []
    results: List[reporter.Result] = []
    exit_code = 0
    for dep in deps:
        if _looks_like_source(dep):
            dep_args = argparse.Namespace(**vars(args))
            # Don't apply parent's --plugin/--all to the dependency.
            dep_args.plugin = []
            dep_args.all = False
            dep_args.source = dep
            dep_results, dep_actions, dep_code = _install_recursive(
                source_spec=dep, args=dep_args, st=st, scope_root=scope_root,
                plugins_root=plugins_root, mcp_target=mcp_target,
                rename_map={}, token=token, visited=visited, depth=depth + 1,
            )
            results.extend(dep_results)
            actions.extend(dep_actions)
            exit_code = max(exit_code, dep_code)
        else:
            actions.append({
                "kind": "ide_marketplace_dep",
                "name": dep,
                "for_plugin": parent_plugin,
            })
    return actions, results, exit_code


def _looks_like_source(spec: str) -> bool:
    """Heuristic: is ``spec`` a source identifier or a bare marketplace name?"""
    if not spec:
        return False
    if spec.startswith(("http://", "https://", "git@", "ssh://", ".", "/", "~")):
        return True
    return "/" in spec


def _select_plugins(root: Path, kind: detect.Kind, args: argparse.Namespace) -> Optional[List[Tuple[str, Path]]]:
    if kind in (detect.Kind.MARKETPLACE_CURSOR, detect.Kind.MARKETPLACE_CLAUDE):
        items = detect.list_marketplace_plugins(root)
        if not items:
            sys.stderr.write("marketplace root has no plugins; aborting\n")
            return None
        if args.all:
            return items
        if args.plugin:
            chosen: List[Tuple[str, Path]] = []
            missing: List[str] = []
            for want in args.plugin:
                match = next((x for x in items if x[0] == want), None)
                if match is None:
                    missing.append(want)
                else:
                    chosen.append(match)
            if missing:
                sys.stderr.write(
                    "no such plugin in marketplace: " + ", ".join(missing) + "\n"
                    "Available: " + ", ".join(n for n, _ in items) + "\n"
                )
                return None
            return chosen
        # No --plugin / --all: structured prompt to stdout for the LLM.
        msg = {
            "needs_choice": True,
            "kind": "marketplace",
            "plugins": [n for n, _ in items],
            "hint": "Use --plugin <name> (repeatable) or --all to proceed.",
        }
        if args.json:
            print(json.dumps(msg, indent=2))
        else:
            print(f"Source contains {len(items)} plugins:")
            for n, _ in items:
                print(f"  • {n}")
            print("Pick with --plugin <name> (repeatable) or install everything with --all.")
        return None

    # Single plugin
    if kind in (detect.Kind.PLUGIN_CLAUDE, detect.Kind.PLUGIN_CURSOR,
                detect.Kind.HYBRID, detect.Kind.PLUGIN_INFERRED):
        name = detect.manifest_name(root)
        return [(name, root)]

    if kind == detect.Kind.UNKNOWN:
        sys.stderr.write(
            f"Unknown source layout at {root}. Expected a plugin manifest or "
            "marketplace.json.\n"
        )
        return None
    return None


def _install_one(
    *,
    st: state.State,
    sub_name: str,
    sub_root: Path,
    sub_kind: detect.Kind,
    scope_root: Path,
    plugins_root: Path,
    mcp_target: Path,
    args: argparse.Namespace,
    rename_map: Dict[str, str],
    token: Optional[str],
    source_spec: str,
    source_ref: Optional[str],
) -> Tuple[reporter.Result, List[Dict[str, Any]]]:

    final_plugin = sub_name
    install_path = plugins_root / final_plugin
    staging_path = plugins_root / f".staging-{final_plugin}-{os.getpid()}"

    result = reporter.Result(
        plugin=final_plugin,
        source=source_spec,
        ref=source_ref,
        scope="project" if args.project else "user",
        install_path=str(install_path),
        original_kind=sub_kind.value,
        dry_run=args.dry_run,
    )

    builtins = reserved.load_builtins(DATA_DIR)
    taken_cmds = st.all_taken_names("commands")
    taken_skills = st.all_taken_names("skills")
    taken_agents = st.all_taken_names("agents")

    # Native Cursor: pass through with shared state.
    if sub_kind == detect.Kind.PLUGIN_CURSOR:
        ctx = mio.Context(
            src_root=sub_root, dest_root=staging_path, plugin_name=final_plugin,
            allow_hooks=True, no_mcp=args.no_mcp, dry_run=args.dry_run,
            rename_commands={}, rename_skills={}, rename_agents={}, result=result,
        )
        ctx.copy_tree(sub_root, ".", origin_kind="verbatim")
        # MCP — same merging strategy.
        mcp_records = m_mcp.install(ctx, mcp_target) if not args.no_mcp else []
        _finalize(
            ctx=ctx, st=st, args=args, install_path=install_path,
            staging_path=staging_path, sub_kind=sub_kind, source_spec=source_spec,
            source_ref=source_ref, sub_name=sub_name, mcp_records=mcp_records,
            mcp_target=mcp_target, manifest_src={},
        )
        return result, []

    # Hybrid: install only the Cursor side; treat as cursor plugin.
    if sub_kind == detect.Kind.HYBRID:
        result.add_warning("hybrid_plugin",
                           "plugin ships both .claude-plugin and .cursor-plugin; "
                           "installing the Cursor side only.")
        # Reuse Cursor pass-through but strip the .claude-plugin/ dir from the
        # staged copy to keep things tidy.
        ctx = mio.Context(
            src_root=sub_root, dest_root=staging_path, plugin_name=final_plugin,
            allow_hooks=True, no_mcp=args.no_mcp, dry_run=args.dry_run,
            rename_commands={}, rename_skills={}, rename_agents={}, result=result,
        )
        ctx.copy_tree(sub_root, ".", origin_kind="verbatim")
        if not args.dry_run:
            claude_dir = staging_path / ".claude-plugin"
            if claude_dir.exists():
                shutil.rmtree(claude_dir)
        mcp_records = m_mcp.install(ctx, mcp_target) if not args.no_mcp else []
        _finalize(
            ctx=ctx, st=st, args=args, install_path=install_path,
            staging_path=staging_path, sub_kind=sub_kind, source_spec=source_spec,
            source_ref=source_ref, sub_name=sub_name, mcp_records=mcp_records,
            mcp_target=mcp_target, manifest_src={},
        )
        return result, []

    # Claude (or inferred) → run mappers
    manifest_src = manifest.load_source_manifest(sub_root)

    # Collect proposed names for conflict checking
    proposed_cmds = m_cmd.collect_command_names(sub_root)
    proposed_skills = m_skill.collect_names(sub_root)
    proposed_skills += [n for n in m_os.collect_names(sub_root)]
    proposed_agents = m_agent.collect_names(sub_root)

    # Commands that reference $ARGUMENTS/$N install AS skills, so add them to
    # the skill name pool for collision purposes and remove them from commands.
    cmd_dir = sub_root / "commands"
    arg_skill_names: List[str] = []
    flat_cmd_names: List[str] = []
    if cmd_dir.is_dir():
        for md in cmd_dir.glob("*.md"):
            try:
                kind, _, _ = m_cmd.classify_command(md)
            except Exception:
                kind = "flat"
            if kind == "argskill":
                arg_skill_names.append(md.stem)
            else:
                flat_cmd_names.append(md.stem)
    proposed_cmds = flat_cmd_names
    proposed_skills = list(dict.fromkeys(proposed_skills + arg_skill_names))

    cmd_renames, skill_renames, agent_renames = conflicts.resolve_names(
        proposed_commands=proposed_cmds,
        proposed_skills=proposed_skills,
        proposed_agents=proposed_agents,
        reserved=reserved.RESERVED_NAMES,
        builtins=builtins,
        taken_commands=taken_cmds,
        taken_skills=taken_skills,
        taken_agents=taken_agents,
        renames=rename_map,
        force=args.force,
        current_plugin=final_plugin,
    )
    # arg-skills also use the rename map under their original name
    for n in arg_skill_names:
        if n in cmd_renames:
            skill_renames[n] = cmd_renames[n]
    # Propagate user-supplied renames that the user expressed against /<cmd>
    # but which we map to a skill (because of $ARGUMENTS):
    for old, new in rename_map.items():
        if old in arg_skill_names:
            skill_renames[old] = new

    if cmd_renames:
        result.renames.update(cmd_renames)
    if skill_renames:
        # Record renames where original != final
        for o, f in skill_renames.items():
            if o != f and o not in result.renames:
                result.renames[o] = f
    if agent_renames:
        for o, f in agent_renames.items():
            if o != f and o not in result.renames:
                result.renames[o] = f

    ctx = mio.Context(
        src_root=sub_root,
        dest_root=staging_path,
        plugin_name=final_plugin,
        allow_hooks=args.allow_hooks,
        no_mcp=args.no_mcp,
        dry_run=args.dry_run,
        rename_commands=cmd_renames,
        rename_skills=skill_renames,
        rename_agents=agent_renames,
        result=result,
    )

    # Synthesize cursor manifest BEFORE writing other files so it lands in the stage.
    cursor_manifest = manifest.synthesize_cursor_manifest(
        name=final_plugin,
        src_manifest=manifest_src,
        source=source_spec,
        ref=source_ref,
        original_kind=sub_kind.value,
    )
    ctx.write(
        ".cursor-plugin/plugin.json",
        json.dumps(cursor_manifest, indent=2) + "\n",
        origin=None,
        transform="generated",
    )

    # Translate
    lifted_hooks = m_skill.collect_lifted_hooks(sub_root)
    m_skill.translate(ctx)
    m_os.translate(ctx)
    m_cmd.translate(ctx)
    m_agent.translate(ctx)
    m_hook.translate(ctx, DATA_DIR, lifted=lifted_hooks)
    actions = m_un.handle(ctx)

    # MCP merge
    mcp_records = m_mcp.install(ctx, mcp_target) if not args.no_mcp else []

    # INSTALL_NOTES.md
    notes_path = m_un.write_notes(ctx)
    if notes_path:
        result.notes_path = str(notes_path)

    _finalize(
        ctx=ctx, st=st, args=args, install_path=install_path,
        staging_path=staging_path, sub_kind=sub_kind, source_spec=source_spec,
        source_ref=source_ref, sub_name=sub_name, mcp_records=mcp_records,
        mcp_target=mcp_target, manifest_src=manifest_src,
    )
    return result, actions


def _finalize(
    *,
    ctx: mio.Context,
    st: state.State,
    args: argparse.Namespace,
    install_path: Path,
    staging_path: Path,
    sub_kind: detect.Kind,
    source_spec: str,
    source_ref: Optional[str],
    sub_name: str,
    mcp_records: List[Dict[str, str]],
    mcp_target: Path,
    manifest_src: Dict[str, Any],
) -> None:
    # Write inverse_map.json + source.json into staging.
    if not args.dry_run:
        meta_dir = staging_path / ".installer"
        meta_dir.mkdir(parents=True, exist_ok=True)
        with open(meta_dir / "inverse_map.json", "w", encoding="utf-8") as f:
            json.dump(ctx.inverse_map, f, indent=2, sort_keys=True)
            f.write("\n")
        with open(meta_dir / "source.json", "w", encoding="utf-8") as f:
            json.dump({
                "source": source_spec,
                "ref": source_ref,
                "installed_at": state.now_iso(),
                "original_kind": sub_kind.value,
                "version": manifest_src.get("version"),
            }, f, indent=2)
            f.write("\n")

        # Atomic swap: remove old install, rename staging into place.
        if install_path.exists():
            shutil.rmtree(install_path)
        install_path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staging_path, install_path)

        # --project + --no-commit: append to .gitignore
        if args.project and args.no_commit:
            _append_gitignore(install_path.parent / "plugins" / "local", install_path)

    # Update state
    record = {
        "source": source_spec,
        "subdir": sub_name if sub_name != ctx.plugin_name else None,
        "ref": source_ref,
        "version": manifest_src.get("version") or "",
        "scope": "project" if args.project else "user",
        "installed_at": state.now_iso(),
        "original_kind": sub_kind.value,
        "components": _component_counts(ctx.result.components),
        "mcp_entries": mcp_records,
        "renames": ctx.result.renames,
        "warnings": [w.message for w in ctx.result.warnings],
        "install_path": str(install_path),
        "mcp_path": str(mcp_target),
        "installed_names": ctx.installed_names,
    }
    if not args.dry_run:
        st.upsert(ctx.plugin_name, record)


def _append_gitignore(plugins_root: Path, install_path: Path) -> None:
    gi = plugins_root / ".gitignore"
    rel = install_path.relative_to(plugins_root).as_posix()
    existing = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if rel not in existing:
        existing.append(rel)
        gi.write_text("\n".join(existing) + "\n", encoding="utf-8")


def _component_counts(components: List[reporter.Component]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for c in components:
        counts[c.kind] = counts.get(c.kind, 0) + 1
    return counts


# --------------------------- dispatch ---------------------------

def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.list:
            return cmd_list(args)
        if args.uninstall:
            return cmd_uninstall(args)
        if args.update:
            return cmd_update(args)
        if args.show_hooks:
            return cmd_show_hooks(args)
        if args.resolve:
            return cmd_resolve(args)
        return cmd_install(args)
    except lock.LockBusy as e:
        sys.stderr.write(f"{e}\n")
        return 1
    except KeyboardInterrupt:
        sys.stderr.write("aborted\n")
        return 1
    except SystemExit:
        raise
    except Exception:
        tb = traceback.format_exc()
        sys.stderr.write("internal error:\n" + tb)
        jsonl_log.log("internal_error", LOG_DIR, traceback=tb)
        return 4


if __name__ == "__main__":
    sys.exit(main())
