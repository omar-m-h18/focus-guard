#!/usr/bin/env bash
# One-click launcher for focus-guard.
# Starts the GUI if it is not running; otherwise activates the existing window.
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$DIR" || exit 1

_gui_error() {
    local msg="$1"
    printf 'focus-guard: %s\n' "$msg" >&2
    if [ -n "${DISPLAY:-}" ]; then
        if command -v zenity >/dev/null 2>&1; then
            zenity --error --title="Focus Guard" --text="$msg" >/dev/null 2>&1 || true
        elif command -v notify-send >/dev/null 2>&1; then
            notify-send -u normal -- "Focus Guard" "$msg" >/dev/null 2>&1 || true
        fi
    fi
}

if pgrep -f '(python3(\.[0-9]+)? -m focus_guard[.]gui|focus-guard-gui)' >/dev/null 2>&1; then
    # already running: try to bring its window to the front
    if command -v wmctrl >/dev/null 2>&1 && wmctrl -a "focus-guard" 2>/dev/null; then
        exit 0
    fi
    _gui_error "Focus Guard is already running (unable to focus existing window)."
    exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
    _gui_error "python3 is missing. Please install python3."
    exit 1
fi

if ! python3 -c 'import gi' 2>/dev/null; then
    _gui_error "python3-gi is missing. Install python3-gi (gir1.2-gtk-3.0)."
    exit 1
fi

exec python3 -m focus_guard.gui "$@"
