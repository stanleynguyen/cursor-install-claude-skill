# Release smoke test (manual)

Before tagging a release, run through these checks against a real Cursor
window. Anything checked here is **not** automated in CI.

## Setup

1. Fresh user: a HOME dir with no existing `~/.cursor/` is ideal. If you
   already have one, snapshot `~/.cursor/` before running.
2. Bootstrap with the new tag:
   ```bash
   bash install-bootstrap.sh --ref vX.Y.Z
   ```
3. Reload Cursor (Cmd+Shift+P → "Reload Window").

## Tests

### 1. Single Claude plugin install

```text
/install anthropics/claude-plugins-official --plugin frontend-design
```

Verify:

- [ ] Exit code 3 (warnings expected: hooks/agent fields).
- [ ] Reload Cursor → every translated `/<name>` appears in the slash picker.
- [ ] Trigger a skill by typing its description phrase; it auto-invokes.
- [ ] Trigger a `disable-model-invocation` skill by typing `/<name> arg1 "arg two"`;
      the agent receives `$1=arg1`, `$2="arg two"`, `$ARGUMENTS=arg1 "arg two"`.

### 2. Hook fan-out (Risk R6)

```text
/install <plugin-with-PreToolUse-Edit-hook-a> --allow-hooks
/install <plugin-with-PreToolUse-Edit-hook-b> --allow-hooks
```

Use the Edit tool. Verify:

- [ ] Both hooks fire (Cursor does NOT short-circuit on first non-zero).
- [ ] If short-circuit behavior is observed, file an issue and adjust
      `lib/mappers/hook.py` to merge scripts within a single matcher entry.

### 3. MCP merge + unmerge

- [ ] Install a plugin that ships MCP entries; `~/.cursor/mcp.json` contains
      the merged entries.
- [ ] Edit one entry by hand (change a CLI arg).
- [ ] `/install --uninstall <plugin>` → unedited entries removed; edited
      entry kept and flagged in stdout.

### 4. Marketplace happy path

```text
/install anthropics/claude-plugins-official
```

- [ ] No `--plugin` / `--all` flag → script exits 2 and prints the plugin
      list for the LLM to surface.
- [ ] Re-run with `--all` → all plugins install (resolving any collisions
      with `--rename`).

### 5. Concurrent install (Risk C6)

In two terminals:

```bash
python3 ~/.cursor/plugins/local/_installer/bin/install.py owner/repo-a &
python3 ~/.cursor/plugins/local/_installer/bin/install.py owner/repo-b &
wait
```

Verify:

- [ ] No interleaved writes to `installed.json`.
- [ ] Both plugins appear in `--list` after both subprocesses exit.

### 6. Uninstall + reload

- [ ] `/install --uninstall <name>` removes the install dir, unmerges MCP
      entries, and the next reload removes the slash commands.

### 7. `--show-hooks` inspection

- [ ] `/install --show-hooks <name>` prints the full `hooks.json` plus the
      contents of every generated wrapper script.

## Sign-off

Tester: _________________________  Date: _____________

Tag pushed when all boxes above are checked.
