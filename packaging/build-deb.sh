#!/usr/bin/env bash
# Build a Debian/Ubuntu .deb package for focus-guard in dist/.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
INIT_FILE="$REPO_ROOT/focus_guard/__init__.py"

if [ ! -f "$INIT_FILE" ]; then
    printf 'Error: cannot find %s\n' "$INIT_FILE" >&2
    exit 1
fi

VERSION="$(sed -nE 's/^__version__[[:space:]]*=[[:space:]]*["'\'']([^"'\'']+)["'\''].*/\1/p' "$INIT_FILE" | head -n 1)"
if [ -z "$VERSION" ]; then
    printf 'Error: could not extract __version__ from %s\n' "$INIT_FILE" >&2
    exit 1
fi

if ! command -v dpkg-deb >/dev/null 2>&1; then
    printf 'Error: dpkg-deb is required to build the .deb package.\n' >&2
    exit 1
fi

STAGE_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "$STAGE_DIR"
}
trap cleanup EXIT

PKG_NAME="focus-guard"
DIST_DIR="$REPO_ROOT/dist"
OUT_DEB="$DIST_DIR/${PKG_NAME}_${VERSION}_all.deb"

mkdir -p \
    "$DIST_DIR" \
    "$STAGE_DIR/DEBIAN" \
    "$STAGE_DIR/usr/lib/python3/dist-packages/focus_guard" \
    "$STAGE_DIR/usr/bin" \
    "$STAGE_DIR/usr/share/applications" \
    "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps"

# Copy Python package sources only (exclude __pycache__ / bytecode)
(
    cd "$REPO_ROOT/focus_guard"
    find . -type d -name '__pycache__' -prune -o -type f -name '*.py' -exec cp --parents -t "$STAGE_DIR/usr/lib/python3/dist-packages/focus_guard" {} +
)

# Install /usr/bin entrypoints
cat > "$STAGE_DIR/usr/bin/focus-guard" <<'EOF'
#!/usr/bin/env bash
exec python3 -m focus_guard.cli "$@"
EOF

cat > "$STAGE_DIR/usr/bin/focus-guard-gui" <<'EOF'
#!/usr/bin/env bash
exec python3 -m focus_guard.gui "$@"
EOF

chmod 0755 "$STAGE_DIR/usr/bin/focus-guard" "$STAGE_DIR/usr/bin/focus-guard-gui"

# Install .desktop launcher with system Exec and Icon
sed -e 's|^Exec=.*|Exec=/usr/bin/focus-guard-gui|' \
    -e 's|^Icon=.*|Icon=focus-guard|' \
    "$REPO_ROOT/focus-guard.desktop" > "$STAGE_DIR/usr/share/applications/focus-guard.desktop"

# Install SVG icon family (base shield + state badges)
cp "$REPO_ROOT/assets/focus-guard.svg" "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/focus-guard.svg"
if [ -d "$REPO_ROOT/assets/icons" ]; then
    cp "$REPO_ROOT"/assets/icons/*.svg "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/"
fi

# Set standard file permissions
find "$STAGE_DIR/usr" -type d -exec chmod 0755 {} +
find "$STAGE_DIR/usr/lib/python3/dist-packages/focus_guard" -type f -name '*.py' -exec chmod 0644 {} +
chmod 0644 "$STAGE_DIR/usr/share/applications/focus-guard.desktop"
chmod 0644 "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/"*.svg

# Compute Installed-Size in KiB
INSTALLED_SIZE="$(du -sk "$STAGE_DIR/usr" | awk '{print $1}')"

cat > "$STAGE_DIR/DEBIAN/control" <<EOF
Package: focus-guard
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Installed-Size: $INSTALLED_SIZE
Maintainer: Omar <omar1810.haddad@gmail.com>
Homepage: https://github.com/omar-m-h18/focus-guard
Depends: python3 (>= 3.12), python3-gi, gir1.2-gtk-3.0, gir1.2-notify-0.7, x11-utils, wmctrl, libnotify-bin, pulseaudio-utils, sound-theme-freedesktop, zenity, libxss1, procps
Recommends: gir1.2-ayatanaappindicator3-0.1
Description: Offline, privacy-first Linux/X11 task-drift monitor
 Focus Guard monitors active X11 windows locally with zero network access,
 zero telemetry, and no ML models. It matches windows against your current
 goal using deterministic rules and explains every verdict in plain English.
EOF

chmod 0755 "$STAGE_DIR"
chmod 0755 "$STAGE_DIR/DEBIAN"
chmod 0644 "$STAGE_DIR/DEBIAN/control"

dpkg-deb --root-owner-group --build "$STAGE_DIR" "$OUT_DEB"
printf 'Built %s\n' "$OUT_DEB"
