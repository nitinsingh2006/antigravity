#!/usr/bin/env bash
set -euo pipefail

# Official repository and Google Antigravity sources
REPO_URL="https://github.com/nitinsingh2006/antigravity-multi.git"
REPO_REF="${ANTIGRAVITY_MULTI_REF:-}"
INSTALL_DIR="${ANTIGRAVITY_MULTI_DIR:-$HOME/.local/share/antigravity-multi}"
OFFICIAL_DESKTOP_URL="https://antigravity.google/download"
OFFICIAL_CLI_INSTALL_URL="https://antigravity.google/cli/install.sh"
OFFICIAL_BREW_INSTALL_URL="https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"
PINNED_DESKTOP_VERSION="2.43.1-4643048328658944"

ASSUME_YES=0
DRY_RUN=0
NO_WAIT=0
NO_LAUNCH=0
for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --no-wait) NO_WAIT=1 ;;
    --no-launch) NO_LAUNCH=1 ;;
    -h|--help)
      echo "Usage: bash install.sh [-y|--yes] [--dry-run] [--no-wait] [--no-launch]"
      echo "  -y, --yes   Auto-confirm installing missing dependencies"
      echo "  --dry-run   Check dependencies and print the plan without changing anything"
      echo "  --no-wait   Do not wait for manual Google Antigravity Desktop download"
      echo "  --no-launch Do not open the launcher after setup (for CI only)"
      exit 0
      ;;
    *)
      echo "Error: Unknown option '$arg'. Use --help for usage." >&2
      exit 1
      ;;
  esac
done

fail() {
  echo "" >&2
  echo "Error: $1" >&2
  exit 1
}

OS_NAME="$(uname -s)"
if [ "$OS_NAME" != "Linux" ] && [ "$OS_NAME" != "Darwin" ]; then
  fail "Unsupported OS '$OS_NAME'. This script supports Linux and macOS; use install.ps1 on Windows."
fi
if [ "$OS_NAME" = "Linux" ]; then
  export PATH="$HOME/.local/bin:$PATH"
fi

prompt_yn() {
  local message="$1"
  if [ "$ASSUME_YES" -eq 1 ]; then
    return 0
  fi
  local reply=""
  if [ -r /dev/tty ]; then
    printf "%s [y/N]: " "$message" >/dev/tty
    IFS= read -r reply </dev/tty || reply=""
  elif [ -t 0 ]; then
    printf "%s [y/N]: " "$message"
    IFS= read -r reply || reply=""
  else
    fail "Cannot prompt interactively (no TTY). Download and run 'bash install.sh' in a terminal, or pass --yes."
  fi
  case "$reply" in
    y|Y|yes|YES) return 0 ;;
    *) return 1 ;;
  esac
}

open_url() {
  local url="$1"
  if [ "$OS_NAME" = "Darwin" ] && command -v open >/dev/null 2>&1; then
    open "$url" >/dev/null 2>&1 || true
  elif [ "$OS_NAME" = "Linux" ] && command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 || true
  fi
}

python_meets_min_version() {
  command -v python3 >/dev/null 2>&1 || return 1
  python3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1
}

has_tkinter() {
  command -v python3 >/dev/null 2>&1 || return 1
  python3 -c "import tkinter" >/dev/null 2>&1
}

has_antigravity_desktop() {
  if [ "$OS_NAME" = "Darwin" ]; then
    [ -x "/Applications/Antigravity.app/Contents/MacOS/Antigravity" ] && return 0
    [ -x "$HOME/Applications/Antigravity.app/Contents/MacOS/Antigravity" ] && return 0
    command -v antigravity >/dev/null 2>&1 && return 0
    command -v antigravity-app >/dev/null 2>&1 && return 0
    return 1
  fi
  [ -x "$HOME/Downloads/Antigravity/Antigravity-x64/antigravity" ] && return 0
  [ -x "$HOME/.local/bin/antigravity-app" ] && return 0
  [ -x "$HOME/.local/opt/antigravity/Antigravity.AppImage" ] && return 0
  [ -x "$HOME/.local/opt/antigravity/antigravity" ] && return 0
  [ -x "/opt/antigravity/antigravity" ] && return 0
  [ -x "/usr/bin/antigravity" ] && return 0
  [ -x "/usr/local/bin/antigravity" ] && return 0
  command -v antigravity >/dev/null 2>&1 && return 0
  command -v antigravity-app >/dev/null 2>&1 && return 0
  return 1
}

resolve_official_desktop_download() {
  local arch_tag="$1" filename="$2" page_file version result
  page_file="$(mktemp "${TMPDIR:-/tmp}/antigravity-download-page.XXXXXX")" || return 1
  version=""
  if curl -fsSL --retry 2 "$OFFICIAL_DESKTOP_URL" -o "$page_file"; then
    version="$(python3 - "$page_file" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
versions = re.findall(r"(?<![0-9])([0-9]+\\.[0-9]+\\.[0-9]+-[0-9]{8,})(?![0-9])", text)
if versions:
    print(versions[-1])
PY
)"
  fi
  rm -f "$page_file"
  if [ -z "$version" ]; then
    version="$PINNED_DESKTOP_VERSION"
    echo "  [warning] Could not read the current Antigravity version; using verified fallback $version." >&2
  fi
  printf 'https://storage.googleapis.com/antigravity-public/antigravity-hub/%s/%s/%s\n' "$version" "$arch_tag" "$filename"
}

has_agy_cli() {
  command -v agy >/dev/null 2>&1 && return 0
  [ -x "$HOME/.local/bin/agy" ] && return 0
  return 1
}

detect_pkg_manager() {
  if [ "$OS_NAME" = "Darwin" ]; then
    command -v brew >/dev/null 2>&1 && echo "brew" || echo ""
    return
  fi
  if command -v apt-get >/dev/null 2>&1; then
    echo "apt"
  elif command -v dnf >/dev/null 2>&1; then
    echo "dnf"
  elif command -v pacman >/dev/null 2>&1; then
    echo "pacman"
  elif command -v zypper >/dev/null 2>&1; then
    echo "zypper"
  else
    echo ""
  fi
}

PKG_MGR="$(detect_pkg_manager)"
SUDO=""
if [ "$OS_NAME" = "Linux" ] && [ "${EUID:-$(id -u)}" -ne 0 ]; then
  if command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  fi
fi

# Verify supported package manager up front before doing any partial setup
if [ "$OS_NAME" = "Linux" ] && [ -z "$PKG_MGR" ]; then
  fail "Unsupported Linux distribution (no apt-get, dnf, pacman, or zypper found). Please install git, python3 (3.9+), tkinter, dbus, and gnome-keyring manually, then run 'bash setup.sh' from a clone of $REPO_URL."
fi

echo "==> Antigravity Multi Installer ($OS_NAME${PKG_MGR:+, pkg=$PKG_MGR})"
echo "==> Checking prerequisites (nothing already installed will be modified)..."

MISSING_LABELS=()
MISSING_PKGS=()
INSTALL_BREW=0
INSTALL_AGY=0
INSTALL_DESKTOP=0
DESKTOP_METHOD=""

# 0. macOS Homebrew (only needed if another brew-managed dependency is missing)
NEED_BREW_FOR_DEPS=0

# 1. Git
if command -v git >/dev/null 2>&1; then
  echo "  [ok] git"
else
  echo "  [missing] git"
  MISSING_LABELS+=("git")
  MISSING_PKGS+=("git")
  NEED_BREW_FOR_DEPS=1
fi

# 2. Python 3.9+
if python_meets_min_version; then
  PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
  echo "  [ok] Python $PY_VER (>= 3.9)"
else
  if command -v python3 >/dev/null 2>&1; then
    echo "  [missing] Python 3.9+ (found older python3)"
  else
    echo "  [missing] Python 3.9+"
  fi
  MISSING_LABELS+=("Python 3.9+")
  NEED_BREW_FOR_DEPS=1
  case "$PKG_MGR" in
    apt|dnf|zypper) MISSING_PKGS+=("python3") ;;
    pacman|brew|"") MISSING_PKGS+=("python") ;;
  esac
fi

# 3. Tkinter
if has_tkinter; then
  echo "  [ok] Tkinter"
else
  echo "  [missing] Tkinter"
  MISSING_LABELS+=("Tkinter")
  NEED_BREW_FOR_DEPS=1
  case "$PKG_MGR" in
    apt) MISSING_PKGS+=("python3-tk") ;;
    dnf) MISSING_PKGS+=("python3-tkinter") ;;
    zypper) MISSING_PKGS+=("python3-tk") ;;
    pacman) MISSING_PKGS+=("tk") ;;
    brew|"") MISSING_PKGS+=("python-tk") ;;
  esac
fi

# 4. Linux keyring isolation helpers
if [ "$OS_NAME" = "Linux" ]; then
  if command -v dbus-run-session >/dev/null 2>&1; then
    echo "  [ok] dbus-run-session"
  else
    echo "  [missing] dbus-user-session (needed for isolated per-profile logins)"
    MISSING_LABELS+=("dbus-user-session")
    case "$PKG_MGR" in
      apt) MISSING_PKGS+=("dbus-user-session") ;;
      dnf) MISSING_PKGS+=("dbus-tools") ;;
      pacman) MISSING_PKGS+=("dbus") ;;
      zypper) MISSING_PKGS+=("dbus-1") ;;
    esac
  fi

  if command -v gnome-keyring-daemon >/dev/null 2>&1; then
    echo "  [ok] gnome-keyring-daemon"
  else
    echo "  [missing] gnome-keyring (needed for isolated per-profile logins)"
    MISSING_LABELS+=("gnome-keyring")
    case "$PKG_MGR" in
      apt|dnf|pacman|zypper) MISSING_PKGS+=("gnome-keyring") ;;
    esac
  fi
fi

# Check Homebrew on macOS only if brew-managed packages are missing
if [ "$OS_NAME" = "Darwin" ] && [ "$NEED_BREW_FOR_DEPS" -eq 1 ] && [ -z "$PKG_MGR" ]; then
  echo "  [missing] Homebrew (needed to install missing macOS dependencies)"
  MISSING_LABELS+=("Homebrew (official: https://brew.sh)")
  INSTALL_BREW=1
fi

# 5. Official Google Antigravity Desktop
if has_antigravity_desktop; then
  echo "  [ok] Google Antigravity Desktop"
else
  echo "  [missing] Google Antigravity Desktop"
  if [ "$OS_NAME" = "Linux" ]; then
    MISSING_LABELS+=("Google Antigravity Desktop (official Google tar.gz)")
    INSTALL_DESKTOP=1
    DESKTOP_METHOD="appimage"
  elif [ "$OS_NAME" = "Darwin" ]; then
    MISSING_LABELS+=("Google Antigravity Desktop (official Google DMG)")
    INSTALL_DESKTOP=1
    DESKTOP_METHOD="dmg"
  else
    fail "Google Antigravity Desktop auto-install is unavailable on $OS_NAME. Fix: install it from $OFFICIAL_DESKTOP_URL and re-run."
  fi
fi

# 6. Official Google Antigravity CLI (agy) — optional for Web Hub mode
if has_agy_cli; then
  echo "  [ok] agy CLI (Web Hub)"
else
  echo "  [missing] agy CLI (optional, for Web Hub via official Google installer)"
  MISSING_LABELS+=("agy CLI (official: $OFFICIAL_CLI_INSTALL_URL)")
  INSTALL_AGY=1
  if ! command -v tar >/dev/null 2>&1; then
    MISSING_PKGS+=("tar")
  fi
  if ! command -v gzip >/dev/null 2>&1; then
    MISSING_PKGS+=("gzip")
  fi
fi

echo ""
if [ "${#MISSING_LABELS[@]}" -eq 0 ]; then
  echo "==> All installable dependencies are already present."
else
  echo "==> The following missing items will be installed:"
  for item in "${MISSING_LABELS[@]}"; do
    echo "    - $item"
  done
  echo ""
  echo "Repository will be cloned/updated at: $INSTALL_DIR"
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "==> Dry run complete. No changes were made."
  exit 0
fi

# Single Y/N confirmation before installing missing dependencies
if [ "${#MISSING_LABELS[@]}" -gt 0 ]; then
  if ! prompt_yn "Proceed with installing the missing items above?"; then
    echo "Cancelled by user. Nothing was changed."
    exit 0
  fi
fi

# Install Homebrew on macOS if missing and required
if [ "$INSTALL_BREW" -eq 1 ]; then
  if ! command -v curl >/dev/null 2>&1; then
    fail "curl is required to install Homebrew. Install Homebrew manually from https://brew.sh and re-run."
  fi
  echo "==> Installing Homebrew (official installer: https://brew.sh)..."
  /bin/bash -c "$(curl -fsSL "$OFFICIAL_BREW_INSTALL_URL")" || fail "Homebrew installation failed. Install manually from https://brew.sh and re-run."
  if [ -x "/opt/homebrew/bin/brew" ]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  elif [ -x "/usr/local/bin/brew" ]; then
    eval "$(/usr/local/bin/brew shellenv)"
  fi
  PKG_MGR="$(detect_pkg_manager)"
  [ -n "$PKG_MGR" ] || fail "Homebrew was installed but 'brew' is not in PATH. Restart your terminal and re-run install.sh."
fi

# Install missing system packages
if [ "${#MISSING_PKGS[@]}" -gt 0 ]; then
  if [ -z "$PKG_MGR" ]; then
    fail "No supported package manager found (apt/dnf/pacman/zypper/brew). Install these manually and re-run: ${MISSING_PKGS[*]}"
  fi
  if [ "$OS_NAME" = "Linux" ] && [ "${EUID:-$(id -u)}" -ne 0 ] && [ -z "$SUDO" ]; then
    fail "Installing system packages requires root or sudo. Install manually and re-run: ${MISSING_PKGS[*]}"
  fi

  echo "==> Installing system packages via $PKG_MGR: ${MISSING_PKGS[*]}"
  case "$PKG_MGR" in
    apt)
      $SUDO apt-get update -y || fail "apt-get update failed."
      $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y "${MISSING_PKGS[@]}" || fail "Failed to install packages with apt-get."
      ;;
    dnf)
      $SUDO dnf install -y "${MISSING_PKGS[@]}" || fail "Failed to install packages with dnf."
      ;;
    pacman)
      $SUDO pacman -Sy --noconfirm --needed "${MISSING_PKGS[@]}" || fail "Failed to install packages with pacman."
      ;;
    zypper)
      $SUDO zypper --non-interactive install "${MISSING_PKGS[@]}" || fail "Failed to install packages with zypper."
      ;;
    brew)
      brew install "${MISSING_PKGS[@]}" || fail "Failed to install packages with Homebrew."
      ;;
  esac
fi

# Install official agy CLI if missing
if [ "$INSTALL_AGY" -eq 1 ]; then
  if ! command -v curl >/dev/null 2>&1; then
    fail "curl is required to install agy CLI from $OFFICIAL_CLI_INSTALL_URL. Install curl and re-run."
  fi
  echo "==> Installing official Google Antigravity CLI (agy) from $OFFICIAL_CLI_INSTALL_URL..."
  curl -fsSL "$OFFICIAL_CLI_INSTALL_URL" | bash || fail "Official agy CLI installer failed. See $OFFICIAL_DESKTOP_URL."
fi

if [ "$INSTALL_DESKTOP" -eq 1 ]; then
  command -v curl >/dev/null 2>&1 || fail "curl is required to install Google Antigravity Desktop. Install curl, then re-run."
  if [ "$DESKTOP_METHOD" = "apt" ]; then
    echo "==> Installing Google Antigravity Desktop from Google's signed APT repository..."
    $SUDO install -d -m 755 /etc/apt/keyrings || fail "APT keyring setup failed. Fix: grant sudo access and re-run."
    curl -fsSL https://us-central1-apt.pkg.dev/doc/repo-signing-key.gpg | \
      $SUDO gpg --dearmor --yes -o /etc/apt/keyrings/antigravity-repo-key.gpg || \
      fail "Google APT signing-key setup failed. Fix: check network access and sudo permissions, then re-run."
    echo "deb [signed-by=/etc/apt/keyrings/antigravity-repo-key.gpg] https://us-central1-apt.pkg.dev/projects/antigravity-auto-updater-dev/ antigravity-app-debian main" | \
      $SUDO tee /etc/apt/sources.list.d/antigravity-app.list >/dev/null || \
      fail "Google APT repository setup failed. Fix: check sudo permissions and re-run."
    $SUDO apt-get update -y || fail "Google APT metadata refresh failed. Fix: check network/proxy access and re-run."
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y antigravity-app || \
      fail "Google Antigravity Desktop APT install failed. Fix: run 'sudo apt install antigravity-app' after resolving the APT error."
  elif [ "$DESKTOP_METHOD" = "appimage" ]; then
    local_arch="$(uname -m)"
    case "$local_arch" in
      x86_64|amd64) arch_tag="linux-x64" ;;
      aarch64|arm64) arch_tag="linux-arm" ;;
      *) fail "Google Antigravity AppImage has no supported build for Linux/$local_arch. Fix: install the official app manually from $OFFICIAL_DESKTOP_URL." ;;
    esac
    if [ "$PKG_MGR" = "apt" ]; then
      desktop_file="Antigravity.deb"
    else
      desktop_file="Antigravity.tar.gz"
    fi
    echo "==> Resolving the official Google Antigravity $desktop_file..."
    desktop_url="$(resolve_official_desktop_download "$arch_tag" "$desktop_file")"
    case "$desktop_url" in https://storage.googleapis.com/antigravity-public/antigravity-hub/*) ;; *) fail "Resolved download URL is outside Google's official HTTPS storage host." ;; esac
    if [ "$desktop_file" = "Antigravity.deb" ]; then
      download_file="$(mktemp "${TMPDIR:-/tmp}/antigravity-deb.XXXXXX")" || fail "Could not create temporary package. Fix: free disk space and retry."
      curl -fsSL --retry 2 "$desktop_url" -o "$download_file" || { rm -f "$download_file"; fail "Official Google DEB download failed. Fix: check network and retry."; }
      dpkg-deb --info "$download_file" >/dev/null 2>&1 || { rm -f "$download_file"; fail "Downloaded Google DEB is incomplete or invalid. Fix: retry the download."; }
      $SUDO dpkg -i "$download_file" || { rm -f "$download_file"; fail "Google DEB install failed. Fix: resolve dpkg errors and retry."; }
      rm -f "$download_file"
    else
    app_dir="$HOME/.local/opt/antigravity"
    app_image="$app_dir/Antigravity.tar.gz"
    app_link="$HOME/.local/bin/antigravity-app"
    mkdir -p "$app_dir" "$HOME/.local/bin"
    if [ -e "$app_link" ] && [ ! -L "$app_link" ]; then
      fail "$app_link is an existing non-symlink. Fix: move it aside, then re-run this command."
    fi
    download_file="$(mktemp "${TMPDIR:-/tmp}/antigravity-tarball.XXXXXX")" || fail "Could not create a temporary archive. Fix: free disk space and retry."
    curl -fsSL --retry 2 "$desktop_url" -o "$download_file" || { rm -f "$download_file"; fail "Official Google tar.gz download failed. Fix: check network access and retry."; }
    tar -tzf "$download_file" >/dev/null 2>&1 || { rm -f "$download_file"; fail "Downloaded Google tar.gz is incomplete or invalid. Fix: retry the download."; }
    extract_dir="$app_dir/.extract-$$"
    mkdir -p "$extract_dir"
    tar -xzf "$download_file" -C "$extract_dir" || { rm -rf "$extract_dir"; rm -f "$download_file"; fail "Google archive extraction failed. Fix: check disk space and retry."; }
    rm -f "$download_file"
    binary="$(find "$extract_dir" -type f \( -name antigravity -o -name antigravity-app \) -print -quit)"
    [ -n "$binary" ] || { rm -rf "$extract_dir"; fail "Google archive has no Antigravity executable. Fix: verify the official package and retry."; }
    rm -rf "$app_dir/current"
    mv "$extract_dir" "$app_dir/current" || fail "Could not activate extracted app. Fix: check permissions for $app_dir."
    binary="$app_dir/current/${binary#"$extract_dir"/}"
    chmod 755 "$binary"
    ln -sfn "$binary" "$app_link" || fail "Could not add antigravity-app to PATH. Fix: check write permissions for $HOME/.local/bin and retry."
    fi
  elif [ "$DESKTOP_METHOD" = "dmg" ]; then
    case "$(uname -m)" in
      arm64|aarch64) arch_tag="darwin-arm" ;;
      x86_64) arch_tag="darwin-x64" ;;
      *) fail "Google Antigravity Desktop has no supported DMG for $(uname -m). Fix: install it from $OFFICIAL_DESKTOP_URL." ;;
    esac
    echo "==> Resolving the current official Google Antigravity DMG..."
    desktop_url="$(resolve_official_desktop_download "$arch_tag" Antigravity.dmg)" || \
      fail "Could not find the official Google DMG for $(uname -m). Fix: check $OFFICIAL_DESKTOP_URL and retry."
    download_file="$(mktemp "${TMPDIR:-/tmp}/antigravity-dmg.XXXXXX")" || fail "Could not create a temporary DMG file. Fix: free temporary disk space and retry."
    curl -fsSL --retry 2 "$desktop_url" -o "$download_file" || { rm -f "$download_file"; fail "Official Google DMG download failed. Fix: check network access and retry."; }
    mount_plist="$(hdiutil attach -nobrowse -noverify -noautoopen -plist "$download_file")" || { rm -f "$download_file"; fail "Google DMG mount failed. Fix: verify the download and retry."; }
    mount_point="$(printf '%s' "$mount_plist" | python3 -c 'import plistlib,sys; p=plistlib.loads(sys.stdin.buffer.read()); print(next(e["mount-point"] for e in p.get("system-entities", []) if "mount-point" in e))')" || {
      rm -f "$download_file"
      fail "Could not locate the mounted Google DMG. Fix: eject it in Finder, check disk space, then retry."
    }
    app_source="$mount_point/Antigravity.app"
    if [ ! -d "$app_source" ]; then
      for candidate in "$mount_point"/*.app; do
        if [ -d "$candidate" ]; then app_source="$candidate"; break; fi
      done
    fi
    if [ ! -d "$app_source" ]; then
      hdiutil detach "$mount_point" >/dev/null 2>&1 || true
      rm -f "$download_file"
      fail "Google DMG did not contain Antigravity.app. Fix: download the current build from $OFFICIAL_DESKTOP_URL and retry."
    fi
    mkdir -p "$HOME/Applications"
    app_target="$HOME/Applications/Antigravity.app"
    rm -rf "$app_target"
    ditto "$app_source" "$app_target" || {
      hdiutil detach "$mount_point" >/dev/null 2>&1 || true
      rm -f "$download_file"
      fail "Google Antigravity app copy failed. Fix: check free space and write access to $HOME/Applications, then retry."
    }
    hdiutil detach "$mount_point" >/dev/null 2>&1 || echo "  [warning] DMG eject failed; eject $mount_point in Finder."
    rm -f "$download_file"
  fi
fi

repair_linux_sandbox() {
  [ "$OS_NAME" = "Linux" ] || return 0
  local desktop_bin helper owner mode
  desktop_bin="$(command -v antigravity-app || command -v antigravity || true)"
  [ -n "$desktop_bin" ] || return 0
  if command -v readlink >/dev/null 2>&1; then
    desktop_bin="$(readlink -f "$desktop_bin" 2>/dev/null || printf '%s' "$desktop_bin")"
  fi
  helper="$(dirname "$desktop_bin")/chrome-sandbox"
  if [ ! -f "$helper" ]; then
    echo "  [warning] No chrome-sandbox helper is installed beside $desktop_bin; permission repair is unavailable."
    echo "  [warning] The launcher will use --no-sandbox only because its Linux helper check fails."
    return 0
  fi
  owner="$(stat -c '%u' "$helper" 2>/dev/null || echo '?')"
  mode="$(stat -c '%a' "$helper" 2>/dev/null || echo '?')"
  if [ "$owner" = "0" ] && [ "$mode" = "4755" ]; then
    echo "  [ok] chrome-sandbox permissions"
    return 0
  fi
  echo "  [warning] chrome-sandbox permissions are owner=$owner mode=$mode; Chromium sandbox cannot start."
  if [ "${EUID:-$(id -u)}" -ne 0 ] && [ -z "$SUDO" ]; then
    echo "  [warning] sudo is unavailable, so the helper cannot be repaired; the launcher will use --no-sandbox."
    echo "  [warning] Fix: install sudo, then re-run this installer to set root ownership and mode 4755."
    return 0
  fi
  if prompt_yn "Repair chrome-sandbox owner/mode with sudo"; then
    $SUDO chown root:root "$helper" && $SUDO chmod 4755 "$helper" || {
      echo "  [warning] Sandbox repair failed; launcher will use --no-sandbox only for this broken installation."
      echo "  [warning] Fix: run 'sudo chown root:root $helper && sudo chmod 4755 $helper', then re-run this installer."
      return 0
    }
    owner="$(stat -c '%u' "$helper" 2>/dev/null || echo '?')"
    mode="$(stat -c '%a' "$helper" 2>/dev/null || echo '?')"
    if [ "$owner" = "0" ] && [ "$mode" = "4755" ]; then
      echo "  [ok] chrome-sandbox permissions repaired"
    else
      echo "  [warning] Sandbox repair did not stick (owner=$owner mode=$mode); launcher will use --no-sandbox."
      echo "  [warning] Fix: check filesystem mount options and run 'sudo chown root:root $helper && sudo chmod 4755 $helper'."
    fi
  else
    echo "  [warning] Sandbox repair declined; launcher will use --no-sandbox only for this broken installation."
    echo "  [warning] Fix: re-run installer and accept the chrome-sandbox repair prompt to restore sandboxing."
  fi
}

repair_linux_sandbox

# Verify core requirements after install
command -v git >/dev/null 2>&1 || fail "git is still not available after installation."
python_meets_min_version || fail "Python 3.9+ is still not available after installation."
has_tkinter || fail "Tkinter is still not available after installation."
has_antigravity_desktop || fail "Google Antigravity Desktop is still not detectable after installation. Restart the terminal and re-run; otherwise use $OFFICIAL_DESKTOP_URL."
has_agy_cli || fail "agy is still not detectable after installation. Restart the terminal and re-run."

# Clone or safely update repository (idempotent)
echo "==> Preparing repository at $INSTALL_DIR..."
mkdir -p "$(dirname "$INSTALL_DIR")"
if [ -d "$INSTALL_DIR/.git" ]; then
  echo "    Existing repo found; checking for updates..."
  if git -C "$INSTALL_DIR" diff --quiet && git -C "$INSTALL_DIR" diff --cached --quiet; then
    git -C "$INSTALL_DIR" pull --ff-only || fail "Could not update existing repo at $INSTALL_DIR. Resolve local git state and re-run."
  else
    echo "    Note: Local changes detected in $INSTALL_DIR; skipping git pull to avoid overwriting your edits."
  fi
elif [ -e "$INSTALL_DIR" ]; then
  fail "$INSTALL_DIR exists but is not a git repository. Move/remove it or set ANTIGRAVITY_MULTI_DIR to a different path."
else
  if [ -n "$REPO_REF" ]; then
    git clone --branch "$REPO_REF" --single-branch "$REPO_URL" "$INSTALL_DIR" || fail "Failed to clone $REPO_URL (branch $REPO_REF)."
  else
    git clone "$REPO_URL" "$INSTALL_DIR" || fail "Failed to clone $REPO_URL."
  fi
fi

# Run setup.sh to create Desktop shortcut, icon, and run tests
echo "==> Running setup.sh..."
(cd "$INSTALL_DIR" && bash setup.sh) || fail "setup.sh failed. Check the output above."

print_check() {
  local label="$1"; shift
  if "$@"; then echo "  PASS  $label"; else echo "  FAIL  $label"; return 1; fi
}

echo "==> Self-check"
checks_ok=1
print_check "Antigravity Desktop" has_antigravity_desktop || checks_ok=0
print_check "agy CLI" has_agy_cli || checks_ok=0
print_check "Python 3.9+" python_meets_min_version || checks_ok=0
print_check "Tkinter" has_tkinter || checks_ok=0
if [ "$OS_NAME" = "Linux" ]; then
  desktop_dir="${XDG_DESKTOP_DIR:-$HOME/Desktop}"
  print_check "Desktop shortcut" test -f "$desktop_dir/Antigravity-Multi.desktop" || checks_ok=0
else
  print_check "Desktop shortcut" test -e "$HOME/Desktop/Antigravity Multi.app" || checks_ok=0
  print_check "Application bundle" test -d "$HOME/Applications/Antigravity Multi.app" || checks_ok=0
fi
[ "$checks_ok" -eq 1 ] || fail "Self-check failed. Fix the FAIL line above, then re-run this command."

echo ""
echo "All set! Launch Antigravity Multi anytime with:"
echo "  $INSTALL_DIR/run.sh"
if [ "$OS_NAME" = "Linux" ]; then
  echo "  (or double-click 'Antigravity Multi' on your Desktop)"
elif [ "$OS_NAME" = "Darwin" ]; then
  echo "  (or double-click 'Antigravity Multi' on your Desktop / ~/Applications)"
fi

if [ "$NO_LAUNCH" -eq 1 ]; then
  echo "Launcher not auto-opened: --no-launch was requested."
elif [ "$OS_NAME" = "Darwin" ]; then
  open "$HOME/Applications/Antigravity Multi.app" || fail "Installation passed but macOS could not open the launcher. Run $INSTALL_DIR/run.sh to see the error."
elif [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
  nohup "$INSTALL_DIR/run.sh" >/tmp/antigravity-multi-launcher.log 2>&1 &
else
  echo "Launcher not auto-opened: no graphical display is available. Run $INSTALL_DIR/run.sh from your desktop session."
fi
