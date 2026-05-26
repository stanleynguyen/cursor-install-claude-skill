# cursor-install-claude-skill

A unified `/install` slash command for Cursor that installs **both** native
Cursor plugins **and** Claude Code plugins, translating Claude artifacts on
the fly so that the user's muscle memory from Claude transfers.

## What it does

Given a source — GitHub shorthand, full URL, or local path — the installer:

1. **Clones / copies** the source into a temp directory.
2. **Classifies** the layout (Claude plugin, Cursor plugin, hybrid,
   marketplace, or inferred).
3. **Translates** Claude artifacts into the Cursor surface while preserving
   names so `/foo` in Claude stays `/foo` in Cursor:
   - **Skills** copy verbatim; `paths:` becomes a sentence in the description.
   - **Commands** that use `$ARGUMENTS` / `$1` / `$2` install as a skill with
     `disable-model-invocation: true` and a deterministic positional-arg
     prologue prepended, so `/<name> foo "bar baz"` works exactly as in
     Claude.
   - **Commands** without args install as flat `commands/<name>.md`.
   - **Subagents** keep `name`/`description`/`model`/`background`; read-only
     tool whitelists map to `readonly: true`; everything else drops with a
     warning.
   - **Hooks** map Claude PascalCase events to Cursor camelCase, wrap `http`
     and `agent` hook types in generated bash wrappers, and translate
     `mcp_tool` type → `afterMCPExecution` event. Gated by `--allow-hooks`.
   - **MCP servers** merge into the user-global or project `mcp.json`.
   - **Output styles** become skills with `disable-model-invocation: true`.
   - Anything else with no Cursor analog (`lspServers`, `experimental.*`,
     `channels`, `bin/`, `userConfig`) appends manual steps to
     `INSTALL_NOTES.md`.
4. **Writes** to `~/.cursor/plugins/local/<plugin>/` (or `<cwd>/.cursor/...`
   with `--project`).
5. **Records** the install in `~/.cursor/plugins/local/_installer/state/installed.json`
   under an `fcntl.flock` so concurrent installs are safe.

## Install the installer

### Recommended (one line, pinned + verifiable)

```bash
curl -fsSL https://raw.githubusercontent.com/pixel8labs/cursor-install-claude-skill/v1.0.0/install-bootstrap.sh \
  -o /tmp/install-bootstrap.sh \
  && echo "<published-sha>  /tmp/install-bootstrap.sh" | shasum -a 256 -c - \
  && bash /tmp/install-bootstrap.sh
```

### Manual (two commands, no curl|bash)

```bash
git clone --branch v1.0.0 https://github.com/pixel8labs/cursor-install-claude-skill.git \
  ~/.cursor/plugins/local/_installer
cp ~/.cursor/plugins/local/_installer/install.md ~/.cursor/commands/install.md
```

Reload your Cursor window. From now on `/install <source>` is available.

## Usage

```text
/install owner/repo                       Install from GitHub.
/install owner/repo@v1.2.3                Pin to a tag, branch, or commit.
/install https://github.com/...           Full URL.
/install ./path/to/local/plugin           Local filesystem path.
/install <marketplace-name>               Bare name → consult the IDE panel.

/install <source> --project               Install into <cwd>/.cursor/...
/install <source> --plugin foo --plugin bar
                                          Pick plugins from a marketplace.
/install <source> --all                   Install every plugin in a marketplace.
/install <source> --rename foo=bar        Resolve a name collision.
/install <source> --allow-hooks           Required for plugins that ship hooks.
/install <source> --no-mcp                Skip merging MCP servers.
/install <source> --dry-run               Show what would change.
/install <source> --force                 Overwrite collisions / accept downgrades.
/install <source> --token <gh_pat>        Auth for private repos / rate limits.

/install --list                           Show what is installed.
/install --uninstall <name>               Remove a plugin.
/install --update <name>                  Re-fetch + reinstall.
/install --show-hooks <name>              Print hook scripts shipped by a plugin.
```

## Exit codes

| Code | Meaning                                                      |
| ---- | ------------------------------------------------------------ |
| 0    | Success.                                                     |
| 1    | User error (bad source, unknown plugin name, missing flag).  |
| 2    | Collision needs `--rename` / `--force` (or `--allow-hooks`). |
| 3    | Partial install with warnings the user must read.            |
| 4    | Internal bug.                                                |

## Where things land

```
~/.cursor/
├── commands/install.md           ← User-facing Cursor command
├── mcp.json                      ← MCP entries from every installed plugin
└── plugins/local/
    └── <plugin>/
        ├── .cursor-plugin/plugin.json
        ├── skills/
        ├── commands/
        ├── agents/
        ├── hooks/                ← only if --allow-hooks
        ├── INSTALL_NOTES.md      ← manual follow-up steps, if any
        └── .installer/
            ├── source.json       ← source spec, ref, install time, kind
            └── inverse_map.json  ← translated path ↔ origin path
```

The installer itself sits at `~/.cursor/plugins/local/_installer/` and
appears in `--list`. Update it with `/install --update _installer`.

## Multi-machine sync

`installed.json` is machine-local. If you sync `~/.cursor/` across machines
(dotfiles, Dropbox, etc.), either:

- exclude `~/.cursor/plugins/local/_installer/state/` from the sync, or
- run `/install --update <name>` for each plugin after syncing to reconcile
  state with the on-disk files.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

Layer 3 (real Cursor) is a manual release gate — see [RELEASE_CHECKLIST](./tests/integration/RELEASE_CHECKLIST.md).
