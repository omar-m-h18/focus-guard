#!/usr/bin/env bash
# Non-sudo user uninstaller for focus-guard.
set -euo pipefail

SHARE_DIR="$HOME/.local/share/focus-guard"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
AUTOSTART_FILE="$HOME/.config/autostart/focus-guard.desktop"

rm -rf "$SHARE_DIR"
rm -f \
    "$BIN_DIR/focus-guard" \
    "$BIN_DIR/focus-guard-gui" \
    "$APP_DIR/focus-guard.desktop" \
    "$ICON_DIR/focus-guard.svg" \
    "$AUTOSTART_FILE"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

printf 'Uninstalled focus-guard from %s and %s.\n' "$SHARE_DIR" "$BIN_DIR"
printf 'User state and rules in %s were preserved.\n' "$HOME/.local/state/focus-guard"
printf 'To remove them too, run: rm -rf "%s"\n' "$HOME/.local/state/focus-guard"
