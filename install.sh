#!/usr/bin/env bash
# Non-sudo user installer for focus-guard.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

SHARE_DIR="$HOME/.local/share/focus-guard"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
AUTOSTART_FILE="$HOME/.config/autostart/focus-guard.desktop"

usage() {
    printf 'Usage: %s [--autostart]\n' "$0"
    printf '  --autostart  Start Focus Guard minimized in the tray when you sign in\n'
}

AUTOSTART=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --autostart)
            AUTOSTART=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            printf 'Unknown option: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

missing_names=()
apt_pkgs=()
pacman_pkgs=()
dnf_pkgs=()

has_python3=0
if command -v python3 >/dev/null 2>&1; then
    has_python3=1
else
    missing_names+=("python3")
    apt_pkgs+=("python3")
    pacman_pkgs+=("python")
    dnf_pkgs+=("python3")
fi

if [ "$has_python3" -eq 1 ]; then
    if ! python3 -c 'import gi; gi.require_version("Gtk", "3.0")' >/dev/null 2>&1; then
        missing_names+=("gi (GTK 3 PyGObject)")
        apt_pkgs+=("python3-gi" "gir1.2-gtk-3.0" "gir1.2-notify-0.7")
        pacman_pkgs+=("python-gobject" "gtk3" "libnotify")
        dnf_pkgs+=("python3-gobject" "gtk3" "libnotify")
    fi
else
    missing_names+=("gi (GTK 3 PyGObject)")
    apt_pkgs+=("python3-gi" "gir1.2-gtk-3.0" "gir1.2-notify-0.7")
    pacman_pkgs+=("python-gobject" "gtk3" "libnotify")
    dnf_pkgs+=("python3-gobject" "gtk3" "libnotify")
fi

if ! command -v xprop >/dev/null 2>&1; then
    missing_names+=("xprop")
    apt_pkgs+=("x11-utils")
    pacman_pkgs+=("xorg-xprop")
    dnf_pkgs+=("xprop")
fi

if ! command -v wmctrl >/dev/null 2>&1; then
    missing_names+=("wmctrl")
    apt_pkgs+=("wmctrl")
    pacman_pkgs+=("wmctrl")
    dnf_pkgs+=("wmctrl")
fi

has_libxss=0
if [ "$has_python3" -eq 1 ]; then
    if python3 -c 'import ctypes, ctypes.util, sys; lib = ctypes.util.find_library("Xss") or "libXss.so.1"; ctypes.CDLL(lib)' >/dev/null 2>&1; then
        has_libxss=1
    fi
elif command -v ldconfig >/dev/null 2>&1 && ldconfig -p 2>/dev/null | grep -q 'libXss\.so'; then
    has_libxss=1
fi

if [ "$has_libxss" -eq 0 ]; then
    missing_names+=("libXss")
    apt_pkgs+=("libxss1")
    pacman_pkgs+=("libxss")
    dnf_pkgs+=("libXScrnSaver")
fi

if [ "${#missing_names[@]}" -gt 0 ]; then
    printf 'Warning: missing required runtime dependencies: %s\n' "${missing_names[*]}" >&2
    printf '\nInstall missing dependencies using your package manager:\n' >&2
    printf '  Debian / Ubuntu: sudo apt update && sudo apt install -y %s\n' "${apt_pkgs[*]}" >&2
    printf '  Arch / CachyOS:  sudo pacman -S --needed %s\n' "${pacman_pkgs[*]}" >&2
    printf '  Fedora:          sudo dnf install -y %s\n\n' "${dnf_pkgs[*]}" >&2
    if [ "$has_python3" -eq 0 ]; then
        printf 'Error: python3 is required to continue.\n' >&2
        exit 1
    fi
fi

mkdir -p "$SHARE_DIR/focus_guard" "$BIN_DIR" "$APP_DIR" "$ICON_DIR"

# Install Python package cleanly without __pycache__
rm -rf "$SHARE_DIR/focus_guard"
mkdir -p "$SHARE_DIR/focus_guard"
(
    cd "$REPO_ROOT/focus_guard"
    find . -type d -name '__pycache__' -prune -o -type f -name '*.py' -exec cp --parents -t "$SHARE_DIR/focus_guard" {} +
)

# Install CLI and GUI launchers
cat > "$BIN_DIR/focus-guard" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="$SHARE_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m focus_guard.cli "\$@"
EOF

cat > "$BIN_DIR/focus-guard-gui" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="$SHARE_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m focus_guard.gui "\$@"
EOF

chmod 0755 "$BIN_DIR/focus-guard" "$BIN_DIR/focus-guard-gui"

# Install .desktop entry with dynamic Exec path and SVG icon
sed -e "s|^Exec=.*|Exec=$BIN_DIR/focus-guard-gui|" \
    -e "s|^Icon=.*|Icon=focus-guard|" \
    "$REPO_ROOT/focus-guard.desktop" > "$APP_DIR/focus-guard.desktop"
chmod 0644 "$APP_DIR/focus-guard.desktop"

cp "$REPO_ROOT/assets/focus-guard.svg" "$ICON_DIR/focus-guard.svg"
chmod 0644 "$ICON_DIR/focus-guard.svg"
if [ -d "$REPO_ROOT/assets/icons" ]; then
    cp "$REPO_ROOT"/assets/icons/*.svg "$ICON_DIR/"
    chmod 0644 "$ICON_DIR"/focus-guard-*.svg
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

printf 'Installed focus-guard to:\n'
printf '  Package: %s\n' "$SHARE_DIR/focus_guard"
printf '  CLI:     %s\n' "$BIN_DIR/focus-guard"
printf '  GUI:     %s\n' "$BIN_DIR/focus-guard-gui"
printf '  Desktop: %s\n' "$APP_DIR/focus-guard.desktop"
printf '  Icon:    %s\n' "$ICON_DIR/focus-guard.svg"

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
        printf '\nNote: %s is not in your PATH. Add it with:\n' "$BIN_DIR"
        printf '  export PATH="%s:$PATH"\n' "$BIN_DIR"
        ;;
esac

if [ "$AUTOSTART" -eq 1 ]; then
    mkdir -p "$(dirname "$AUTOSTART_FILE")"
    cat > "$AUTOSTART_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Focus Guard
Comment=Start Focus Guard minimized in the system tray
Exec=$BIN_DIR/focus-guard-gui --minimized
Icon=focus-guard
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
    chmod 0644 "$AUTOSTART_FILE"
    printf 'Autostart: %s (starts minimized in the tray)\n' "$AUTOSTART_FILE"
else
    printf 'Tip: re-run with --autostart to start Focus Guard minimized when signing in.\n'
fi
