#!/usr/bin/env bash
# Install the Avatar V2 desktop launcher (.desktop entry + original heart icons) for the current user.
# Pass --icons-only to install/refresh all 8 heart icon sizes without modifying existing .desktop launchers.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ICON_DIR="$HOME/.local/share/icons/hicolor"
APPS_DIR="$HOME/.local/share/applications"
ICONS_ONLY=0
if [ "${1:-}" = "--icons-only" ]; then
    ICONS_ONLY=1
fi

for size in 16 24 32 48 64 128 256 512; do
    mkdir -p "$ICON_DIR/${size}x${size}/apps"
    cp -f "$APP_DIR/assets/icons/avatar_v2_${size}.png" "$ICON_DIR/${size}x${size}/apps/avatar-v2.png"
done
gtk-update-icon-cache -f -t "$ICON_DIR" 2>/dev/null || true

if [ "$ICONS_ONLY" -eq 1 ]; then
    echo "Icons installed (16..512px): $ICON_DIR"
    exit 0
fi

mkdir -p "$APPS_DIR"
sed "s|__APP_DIR__|$APP_DIR|g" "$APP_DIR/scripts/avatar-v2.desktop.in" > "$APPS_DIR/avatar-v2.desktop"
chmod +x "$APP_DIR/scripts/launch_avatar_v2.sh"

update-desktop-database "$APPS_DIR" 2>/dev/null || true

# Desktop shortcut when the desktop directory exists.
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$DESKTOP_DIR" ]; then
    cp -f "$APPS_DIR/avatar-v2.desktop" "$DESKTOP_DIR/avatar-v2.desktop"
    chmod +x "$DESKTOP_DIR/avatar-v2.desktop"
    gio set "$DESKTOP_DIR/avatar-v2.desktop" metadata::trusted true 2>/dev/null || true
    echo "Desktop shortcut: $DESKTOP_DIR/avatar-v2.desktop"
fi

echo "Launcher installed: $APPS_DIR/avatar-v2.desktop"
echo "Icons installed (16..512px): $ICON_DIR"
