# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

`/install` for Cursor — a slash command that installs both native Cursor plugins and Claude Code plugins, translating Claude artifacts on the fly so the user's muscle memory transfers (`/foo` in Claude stays `/foo` in Cursor). Naming parity is the load-bearing design goal: every decision in `lib/conflicts.py` and `lib/mappers/command.py` flows from it.

## Commands

```bash
# Run all tests (unit + smoke)
python3 -m unittest discover -s tests -t .

# Run a single test file / case / method
python3 -m unittest tests.test_install_smoke
python3 -m unittest tests.test_install_smoke.SmokeTests
python3 -m unittest tests.test_install_smoke.SmokeTests.test_install_single_claude

# Exercise the installer manually against a local fixture
python3 bin/install.py tests/fixtures/single-claude --dry-run
python3 bin/install.py tests/fixtures/single-claude --allow-hooks --json
```

There is no build step, no linter, and no third-party dependencies. The whole installer is stdlib-only Python 3.9+; if you reach for PyYAML or another library, stop and use the existing helpers instead.

## Architecture

### Two-layer command: LLM + deterministic script

`install.md` is the user-facing Cursor command. It is a *prompt* — the LLM reads the user's message, extracts a source identifier + flags, and shells out to `bin/install.py`. The Python script does all deterministic work (cloning, classification, translation, file writes, state) and emits JSON when given `--json`. The LLM only handles natural-language argument extraction and post-install reporting. Keep this split: never put translation logic in the prompt, and never put argument parsing in the prompt that the script could do.

### Meta-plugin install layout

The installer ships as a self-installed "meta-plugin" living at `~/.cursor/plugins/local/_installer/`. It shows up in `--list` and is updated via `/install --update _installer`. State lives at `~/.cursor/plugins/local/_installer/state/installed.json` and is the **sole source of truth** for what is installed and which MCP entries each plugin owns.

### Mapper pattern (`lib/mappers/`)

Every Claude artifact type has a dedicated mapper. Each mapper consumes a `Context` (from `mappers/_io.py`) and appends `Component` / `Warning` records to the shared `reporter.Result`. The orchestrator (`bin/install.py:_install_one`) drives them in a fixed order:

1. `skill.translate` — copy bundled `scripts/`/`references/`/`assets/`; rewrite frontmatter (`paths:` → description sentence; `hooks:` → top-level lift).
2. `output_style.translate` — convert each `outputStyles/<n>.md` into a `skills/<n>/SKILL.md` with `disable-model-invocation: true`. **No `-style` suffix** — collisions with same-named skills go through the regular `--rename` flow rather than silently renaming.
3. `command.translate` — branches on body content:
   - body references `$ARGUMENTS` / `$N` → install as a skill with `disable-model-invocation: true` and the positional-arg prologue prepended. This is the only way to preserve `/<name> foo "bar baz"` parity in Cursor.
   - declares `allowed-tools` → install as a flat command *and* (if `--allow-hooks`) drop a sidecar spec under `.installer_pending_hooks/` so the hook mapper installs a `beforeSubmitPrompt` hook enforcing the restriction.
   - otherwise → install as a flat `commands/<n>.md`.
4. `agent.translate` — keep `name`/`description`/`model`/`background`; if `tools:` is a subset of `READ_ONLY_TOOLS`, emit `readonly: true` and preserve the original list as a comment in the body; drop everything else with a warning.
5. `hook.translate` — gated by `--allow-hooks`. Maps PascalCase events to camelCase via `data/event-map.json`. Wraps `http`/`agent` hook *types* in generated bash scripts under `hooks/wrappers/` (path goes through `${CLAUDE_PROJECT_DIR}`); rewrites `mcp_tool` type as `afterMCPExecution` event. Also picks up the sidecar specs from step 3 and the skill-scoped hooks lifted in step 1.
6. `unsupported.handle` — appends entries to `INSTALL_NOTES.md` for `lspServers`, `experimental.*`, `bin/`, `channels`, `userConfig`. Returns user-actionable items (e.g. `userConfig`) so the LLM can follow up. **Dependencies are NOT processed here** — the orchestrator owns them (see below).
7. `mcp.install` — merges entries into the user-global or project `mcp.json`. Collisions auto-suffix with the plugin slug. Each merged entry records a sha256 so `mcp.unmerge` on uninstall can detect user edits and leave them alone.

### Dependency recursion (`bin/install.py:_install_recursive`)

Plugins can declare `dependencies` in their manifest. The orchestrator handles them BEFORE installing the parent:

- A dep that looks like a source spec (contains `/`, or starts with `http://`, `https://`, `git@`, `ssh://`, `.`, `/`, `~`) → `_install_recursive` clones/copies it and installs it under the same lock + state.
- A bare-name dep (anything else) → emitted as a `requires_followup` action of kind `ide_marketplace_dep`; the LLM tells the user to install it via the Cursor marketplace panel.
- Cycles are detected via the `visited` set and emitted as `dependency_cycle` actions. The recursion depth is capped at 8.

If you add a new field that the orchestrator should pre-process before mappers run (like dependencies are now), add it to `_install_recursive` / `_process_deps` — **never** put it in `unsupported.handle`, which runs after staging has already started.

### Conflict resolution (`lib/conflicts.py`)

Resolution order is fixed: RESERVED_NAMES (`{install}`) → CURSOR_BUILTINS (from `data/cursor-builtins.json`) → cross-plugin (from `installed.json`) → within-plugin. Failures raise `CollisionError`, which the orchestrator prints with a `--rename <old>=<new>` suggestion and exits with code **2**. Auto-namespacing is explicitly rejected — naming parity (Goal G2) is the whole point of the project. `--force` exists only for users who explicitly want to shadow.

**Gotcha:** a user-supplied `--rename foo=bar` against a `/foo` command that uses `$ARGUMENTS` ends up installed as a *skill*. The rename map applies to skills, not commands, in that case — `command._install_as_arg_skill` looks in both `ctx.rename_skills` and `ctx.rename_commands` to find the final name. If you add a new mapper that can reroute artifact kinds, mirror that lookup.

### State + locking (`lib/state.py`, `lib/lock.py`)

Every mutation (install, uninstall, update) is wrapped in `lock.exclusive(LOCK_PATH)`, an `fcntl.flock` context manager. `--force` can steal a lock whose mtime is older than `STALE_AFTER` (300 s). Writes go through tmp-file + `os.replace` for atomicity. The schema is documented at the top of `lib/state.py`; bump `SCHEMA_VERSION` on incompatible changes.

### Atomic install via staging

`_install_one` writes every file into a per-pid staging dir (`<plugins_root>/.staging-<plugin>-<pid>/`) and only `os.replace`s it onto the final path at the end of `_finalize`. A failed mapper rolls back the whole plugin install by raising before the swap. **If you add a mapper that writes outside `ctx.dest_root`, you break atomicity.** Always route writes through `ctx.write` / `ctx.copy_tree`.

### Frontmatter parser (`lib/frontmatter.py`)

Stdlib-only YAML subset. Handles scalars, inline lists / maps, block lists, one-level block maps. PyYAML is used when available but never required. If a plugin's frontmatter triggers `ValueError`, the relevant mapper logs `*_parse_error` and skips that artifact rather than aborting the whole install.

### Inverse map (`.installer/inverse_map.json`)

Every installed file records `{origin_path, transform, original_sha256, plugin_version}`. This enables `--show-hooks` (enumerate generated wrappers + their origin), rename detection on `--update` (sha-match to find a moved file), and drift detection (warn if the user manually edited a generated file before an update overwrites it).

### JSONL event log (`~/.cursor/plugins/local/_installer/logs/<UTC-date>.jsonl`)

`lib/jsonl_log.py` appends a one-line JSON record per significant event (`install_start`, `install_done`, `collision`, `install_error`, `uninstall`, `internal_error`, `source_resolve_failed`). Logging is best-effort — `jsonl_log.log` swallows all exceptions, so a broken log directory will never break an install. Don't add log calls inside the mappers; keep them at the orchestrator + dispatcher level.

## Exit codes

| Code | Meaning |
| ---- | ------- |
| 0 | Success. `--list` with zero plugins also returns 0. |
| 1 | User error (bad source, missing flag, unknown plugin name). |
| 2 | Unresolved conflict — needs `--rename`, `--force`, or `--allow-hooks`. Also: marketplace source with no `--plugin` / `--all`. |
| 3 | Partial install with warnings the user must read. |
| 4 | Internal bug — stack trace logged. |

## Out of scope (don't add without explicit ask)

- Windows support — CI matrix is Linux + macOS only, and `lib/lock.py` falls back to a no-op without `fcntl`.
- Publishing converted plugins to the Cursor Marketplace.
- Two-way sync between installed files and source.
- Auto-namespacing on collision (violates G2; see `lib/conflicts.py` docstring).
- PyYAML or any third-party dependency.
