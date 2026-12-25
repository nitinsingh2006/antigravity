#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Require running from inside the cloned repository
if [ ! -f "$SCRIPT_DIR/launcher.py" ] || [ ! -f "$SCRIPT_DIR/core.py" ] || [ ! -d "$SCRIPT_DIR/.git" ]; then
  echo "Error: Please clone the repository first and run setup.sh from inside it:"
  echo "  git clone https://github.com/nitinsingh2006/antigravity-multi.git && cd antigravity-multi && bash setup.sh"
  exit 1
fi

echo "==> Checking Python 3 and Tkinter..."
if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is not installed. Please install Python 3.9+ and re-run setup.sh."
  exit 1
fi

if ! python3 -c "import tkinter" >/dev/null 2>&1; then
  echo "Error: Tkinter is missing."
  echo "  Ubuntu/Debian: sudo apt install python3-tk"
  echo "  Fedora:        sudo dnf install python3-tkinter"
  echo "  Arch:          sudo pacman -S tk"
  echo "  macOS:         brew install python-tk"
  exit 1
fi

chmod +x "$SCRIPT_DIR/run.sh" "$SCRIPT_DIR/launcher.py" "$SCRIPT_DIR/setup.sh"

OS_NAME="$(uname -s)"
ICON_SRC="$SCRIPT_DIR/assets/icon.png"

if [ "$OS_NAME" = "Linux" ]; then
  echo "==> Creating Linux desktop and app menu shortcuts..."
  ICON_DIR="$HOME/.local/share/icons"
  APP_DIR="$HOME/.local/share/applications"
  DESKTOP_DIR="${XDG_DESKTOP_DIR:-$HOME/Desktop}"
  mkdir -p "$ICON_DIR" "$APP_DIR" "$DESKTOP_DIR"

  if [ -f "$ICON_SRC" ]; then
    cp "$ICON_SRC" "$ICON_DIR/antigravity-multi-logo.png"
  fi

  DESKTOP_CONTENT="[Desktop Entry]
Version=1.0
Type=Application
Name=Antigravity Multi
Comment=Multi-account isolated Antigravity launcher with shared chat history
Exec=\"$SCRIPT_DIR/run.sh\"
Path=$SCRIPT_DIR
Icon=$ICON_DIR/antigravity-multi-logo.png
Terminal=false
Categories=Development;IDE;Utility;
StartupNotify=true
StartupWMClass=Antigravitymultilauncher
"
  printf "%s" "$DESKTOP_CONTENT" > "$APP_DIR/antigravity-multi.desktop"
  printf "%s" "$DESKTOP_CONTENT" > "$DESKTOP_DIR/Antigravity-Multi.desktop"
  chmod +x "$APP_DIR/antigravity-multi.desktop" "$DESKTOP_DIR/Antigravity-Multi.desktop"

  if command -v gio >/dev/null 2>&1; then
    gio set "$DESKTOP_DIR/Antigravity-Multi.desktop" metadata::trusted true 2>/dev/null || true
  fi
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" 2>/dev/null || true
  fi

  if ! command -v dbus-run-session >/dev/null 2>&1; then
    echo "Note: For best per-profile keyring isolation on Linux, install dbus (e.g. sudo apt install dbus-user-session gnome-keyring)."
  fi
elif [ "$OS_NAME" = "Darwin" ]; then
  echo "==> Creating macOS app bundle and Desktop shortcut..."
  APP_DIR="$HOME/Applications"
  APP_BUNDLE="$APP_DIR/Antigravity Multi.app"
  CONTENTS_DIR="$APP_BUNDLE/Contents"
  MACOS_DIR="$CONTENTS_DIR/MacOS"
  RES_DIR="$CONTENTS_DIR/Resources"
  mkdir -p "$MACOS_DIR" "$RES_DIR"

  cat > "$MACOS_DIR/AntigravityMulti" <<EOF
#!/usr/bin/env bash
exec "$SCRIPT_DIR/run.sh" "\$@"
EOF
  chmod +x "$MACOS_DIR/AntigravityMulti"

  cat > "$CONTENTS_DIR/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Antigravity Multi</string>
  <key>CFBundleDisplayName</key>
  <string>Antigravity Multi</string>
  <key>CFBundleIdentifier</key>
  <string>com.nitinsingh.antigravity-multi</string>
  <key>CFBundleVersion</key>
  <string>1.0.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>AntigravityMulti</string>
  <key>CFBundleIconFile</key>
  <string>icon</string>
</dict>
</plist>
EOF

  if [ -f "$ICON_SRC" ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
    ICONSET_DIR="$(mktemp -d)/icon.iconset"
    mkdir -p "$ICONSET_DIR"
    for sz in 16 32 128 256 512; do
      sips -z "$sz" "$sz" "$ICON_SRC" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null 2>&1 || true
      sz2=$((sz * 2))
      if [ "$sz2" -le 1024 ]; then
        sips -z "$sz2" "$sz2" "$ICON_SRC" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null 2>&1 || true
      fi
    done
    iconutil -c icns "$ICONSET_DIR" -o "$RES_DIR/icon.icns" >/dev/null 2>&1 || true
    rm -rf "$(dirname "$ICONSET_DIR")"
  fi

  if [ -d "$HOME/Desktop" ]; then
    ln -sfn "$APP_BUNDLE" "$HOME/Desktop/Antigravity Multi.app"
  fi
fi

echo "==> Running unit tests..."
(cd "$SCRIPT_DIR" && python3 -m unittest discover -s tests)

echo ""
echo "Setup complete! Launch Antigravity Multi anytime with:"
echo "  $SCRIPT_DIR/run.sh"
if [ "$OS_NAME" = "Linux" ]; then
  echo "  (or double-click 'Antigravity Multi' on your Desktop)"
elif [ "$OS_NAME" = "Darwin" ]; then
  echo "  (or double-click 'Antigravity Multi' on your Desktop / ~/Applications)"
fi
