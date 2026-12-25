#!/usr/bin/env bash
set -euo pipefail

# Official repository and Google Antigravity sources
REPO_URL="https://github.com/nitinsingh2006/antigravity-multi.git"
REPO_REF="${ANTIGRAVITY_MULTI_REF:-}"
INSTALL_DIR="${ANTIGRAVITY_MULTI_DIR:-$HOME/.local/share/antigravity-multi}"
OFFICIAL_DESKTOP_URL="https://antigravity.google/download"
OFFICIAL_CLI_INSTALL_URL="https://antigravity.google/cli/install.sh"
OFFICIAL_BREW_INSTALL_URL="https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"

ASSUME_YES=0
DRY_RUN=0
NO_WAIT=0
for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --no-wait) NO_WAIT=1 ;;
    -h|--help)
      echo "Usage: bash install.sh [-y|--yes] [--dry-run] [--no-wait]"
      echo "  -y, --yes   Auto-confirm installing missing dependencies"
      echo "  --dry-run   Check dependencies and print the plan without changing anything"
      echo "  --no-wait   Do not wait for manual Google Antigravity Desktop download"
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
    return 1
  fi
  [ -x "$HOME/Downloads/Antigravity/Antigravity-x64/antigravity" ] && return 0
  [ -x "/opt/antigravity/antigravity" ] && return 0
  [ -x "/usr/bin/antigravity" ] && return 0
  [ -x "/usr/local/bin/antigravity" ] && return 0
  command -v antigravity >/dev/null 2>&1 && return 0
  return 1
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
DESKTOP_MISSING=0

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
  echo "  [info] Google Antigravity Desktop not detected (official page: $OFFICIAL_DESKTOP_URL)"
  DESKTOP_MISSING=1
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

# Verify core requirements after install
command -v git >/dev/null 2>&1 || fail "git is still not available after installation."
python_meets_min_version || fail "Python 3.9+ is still not available after installation."
has_tkinter || fail "Tkinter is still not available after installation."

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

# Handle Google Antigravity Desktop manual official install if missing
if [ "$DESKTOP_MISSING" -eq 1 ]; then
  echo ""
  echo "Note: Google Antigravity Desktop app was not detected."
  echo "Official download page: $OFFICIAL_DESKTOP_URL"
  if [ "$NO_WAIT" -eq 0 ] && [ "$ASSUME_YES" -eq 0 ] && [ -r /dev/tty ]; then
    if prompt_yn "Open the official Google Antigravity download page now?"; then
      open_url "$OFFICIAL_DESKTOP_URL"
      echo "Waiting for Google Antigravity Desktop installation (press Enter to skip waiting)..." >/dev/tty
      IFS= read -r _ </dev/tty || true
      if has_antigravity_desktop; then
        echo "  [ok] Google Antigravity Desktop detected!"
      else
        echo "  [info] Not detected yet — you can install it anytime from $OFFICIAL_DESKTOP_URL."
      fi
    fi
  fi
fi

echo ""
echo "All set! Launch Antigravity Multi anytime with:"
echo "  $INSTALL_DIR/run.sh"
if [ "$OS_NAME" = "Linux" ]; then
  echo "  (or double-click 'Antigravity Multi' on your Desktop)"
elif [ "$OS_NAME" = "Darwin" ]; then
  echo "  (or double-click 'Antigravity Multi' on your Desktop / ~/Applications)"
fi
