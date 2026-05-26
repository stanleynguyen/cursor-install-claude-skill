#!/usr/bin/env bash
# install-bootstrap.sh — install the /install command into a user's Cursor.
#
# Usage:
#   bash install-bootstrap.sh                  # install the latest pinned release
#   bash install-bootstrap.sh --dry-run        # show what would happen
#   bash install-bootstrap.sh --verify <sha>   # verify this script before running
#
# The recommended one-liner publishes both the SHA and the tag:
#
#   curl -fsSL https://raw.githubusercontent.com/<org>/cursor-installer/v1.0.0/install-bootstrap.sh \
#     -o /tmp/install-bootstrap.sh \
#     && echo "<published-sha>  /tmp/install-bootstrap.sh" | shasum -a 256 -c - \
#     && bash /tmp/install-bootstrap.sh

set -euo pipefail

REPO="${INSTALLER_REPO:-pixel8labs/cursor-install-claude-skill}"
REF="${INSTALLER_REF:-main}"
DRY_RUN=0
VERIFY_SHA=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run) DRY_RUN=1; shift ;;
        --verify) VERIFY_SHA="$2"; shift 2 ;;
        --repo) REPO="$2"; shift 2 ;;
        --ref)  REF="$2"; shift 2 ;;
        *) echo "unknown flag: $1" >&2; exit 1 ;;
    esac
done

if [[ -n "$VERIFY_SHA" ]]; then
    actual=$(shasum -a 256 "$0" | awk '{print $1}')
    if [[ "$actual" != "$VERIFY_SHA" ]]; then
        echo "bootstrap SHA mismatch:" >&2
        echo "  expected: $VERIFY_SHA" >&2
        echo "  actual:   $actual" >&2
        exit 1
    fi
    echo "✓ bootstrap SHA verified: $actual"
fi

CURSOR_HOME="${CURSOR_HOME:-$HOME/.cursor}"
INSTALLER_HOME="$CURSOR_HOME/plugins/local/_installer"
COMMANDS_DIR="$CURSOR_HOME/commands"

say() { echo "[install-bootstrap] $*"; }

if [[ $DRY_RUN -eq 1 ]]; then
    say "DRY RUN — would do:"
    echo "  mkdir -p $INSTALLER_HOME $COMMANDS_DIR"
    echo "  git clone --branch $REF https://github.com/$REPO.git $INSTALLER_HOME"
    echo "  cp $INSTALLER_HOME/install.md $COMMANDS_DIR/install.md"
    echo "  chmod +x $INSTALLER_HOME/bin/install.py"
    exit 0
fi

mkdir -p "$INSTALLER_HOME" "$COMMANDS_DIR"

if [[ -d "$INSTALLER_HOME/.git" ]]; then
    say "updating existing checkout in $INSTALLER_HOME"
    git -C "$INSTALLER_HOME" fetch --tags --quiet
    git -C "$INSTALLER_HOME" checkout --quiet "$REF"
    git -C "$INSTALLER_HOME" pull --ff-only --quiet || true
else
    say "cloning $REPO@$REF into $INSTALLER_HOME"
    tmp="$(mktemp -d)"
    if command -v git >/dev/null 2>&1; then
        git clone --branch "$REF" "https://github.com/$REPO.git" "$tmp"
    else
        say "git not on PATH; falling back to GitHub tarball"
        curl -fsSL "https://github.com/$REPO/archive/refs/heads/$REF.tar.gz" -o "$tmp/src.tar.gz"
        mkdir -p "$tmp/src"
        tar -xzf "$tmp/src.tar.gz" -C "$tmp/src" --strip-components 1
        mv "$tmp/src" "$tmp/repo"
        tmp="$tmp/repo"
    fi
    rsync -a --delete "$tmp/" "$INSTALLER_HOME/"
fi

chmod +x "$INSTALLER_HOME/bin/install.py"
cp "$INSTALLER_HOME/install.md" "$COMMANDS_DIR/install.md"

say "installed."
say "  installer:  $INSTALLER_HOME"
say "  command:    $COMMANDS_DIR/install.md"
say
say "Reload your Cursor window (Cmd+Shift+P → 'Reload Window'), then try:"
say "  /install anthropics/claude-plugins-official"
