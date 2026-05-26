---
name: install
description: Install a Claude or Cursor plugin into Cursor with naming and functional parity.
---

The user has invoked `/install`. Parse their message for a source identifier
and flags.

## Source resolution

- `owner/repo[@ref]` → github.com/owner/repo at that ref (default: main).
- Full URL (`https://...`, `git@...`, `ssh://...`) → use as-is.
- Local path (`./`, `../`, `/`, `~/`) → use as-is.
- Bare name with no slash → call `--resolve <name>` first to decide whether
  it's a known installed plugin (use for `--uninstall` / `--update` /
  `--show-hooks`) or an unknown name (likely a Cursor Marketplace name —
  direct the user to the IDE marketplace panel: Cmd+Shift+P → "Marketplace").

## Flags to recognize

| Phrase the user types               | Flag                                |
| ----------------------------------- | ----------------------------------- |
| `--project`, `in this project`      | `--project`                         |
| `--user`                            | `--user`                            |
| `--plugin <name>`, `only <name>`    | `--plugin <name>` (repeatable)      |
| `--all`, `install everything`       | `--all`                             |
| `--rename old=new`, `rename foo to bar` | `--rename foo=bar`              |
| `--no-mcp`, `skip mcp`              | `--no-mcp`                          |
| `--allow-hooks`, `allow hooks`      | `--allow-hooks`                     |
| `--dry-run`, `preview`, `what would happen` | `--dry-run`                  |
| `--force`, `force`, `overwrite`     | `--force`                           |
| `--token <pat>`                     | `--token <pat>`                     |
| `--no-commit`                       | `--no-commit`                       |
| `list`, `--list`, `what's installed`| `--list`                            |
| `uninstall <name>`, `remove <name>` | `--uninstall <name>`                |
| `update <name>`                     | `--update <name>`                   |
| `show hooks for <name>`             | `--show-hooks <name>`               |

## Then run

```
python3 ~/.cursor/plugins/local/_installer/bin/install.py <source> [flags…] --json
```

Pass all flags through verbatim. The `--json` flag makes the output
machine-readable so you can summarize it cleanly.

## After the script exits

- Read the JSON on stdout. Each plugin result has `components`, `warnings`,
  `skipped`, `renames`, `mcp_entries`, and `notes_path`.
- If exit code is **2**, the user must pick (marketplace) or resolve a
  collision (`--rename`). Surface the collision list and suggest concrete
  `--rename` flag values.
- If exit code is **3**, the install succeeded but warnings need attention.
  Surface every warning prominently. If `notes_path` is set, tell the user
  to read `INSTALL_NOTES.md`.
- If `requires_followup` is present in the JSON, surface its `userConfig` /
  `dependencies` payload and ask the user how to proceed (e.g. for
  `userConfig`, walk them through setting env vars in their shell or
  `mcp.json`).
- On any non-dry-run success, tell the user to **reload the Cursor window**
  (Cmd+Shift+P → "Reload Window") so new commands/skills register.

## Examples

User: "install anthropics/claude-plugins-official"
→ run: `... install.py anthropics/claude-plugins-official --json`
→ if marketplace, list plugins and ask `--plugin <name>` or `--all`.

User: "preview installing ./my-plugin"
→ run: `... install.py ./my-plugin --dry-run --json`

User: "uninstall frontend-design"
→ run: `... install.py --uninstall frontend-design --json`

User: "list"
→ run: `... install.py --list --json`
