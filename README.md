<div align="center">
  <img src="assets/icon.png" alt="Antigravity Multi Logo" width="96" />
  <h1>Antigravity Multi</h1>
  <p><strong>Run multiple isolated Google Antigravity accounts side-by-side with persistent logins and optional shared chat history.</strong></p>

  <p>
    <a href="https://github.com/nitinsingh2006/antigravity-multi/actions/workflows/tests.yml"><img src="https://github.com/nitinsingh2006/antigravity-multi/actions/workflows/tests.yml/badge.svg" alt="Tests" /></a>
    <img src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-blue" alt="Platform" />
    <img src="https://img.shields.io/badge/python-3.9%2B-yellow" alt="Python" />
    <img src="https://img.shields.io/badge/dependencies-zero-brightgreen" alt="Zero Dependencies" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="License" /></a>
  </p>

  <img src="assets/screenshot.png" alt="Antigravity Multi Launcher" width="760" />
  <br />
  <img src="assets/demo.gif" alt="Antigravity Multi Demo" width="760" />
</div>

---

## 3-Step Quick Start

1. **One-Command Install** (works even without Git — installs missing dependencies and the official Antigravity app plus `agy`, clones or updates this launcher, creates a Desktop icon, runs a self-check, and opens the launcher):

   > Inspect the scripts first: [install.sh](https://github.com/nitinsingh2006/antigravity-multi/blob/main/install.sh) (Linux/macOS) · [install.ps1](https://github.com/nitinsingh2006/antigravity-multi/blob/main/install.ps1) (Windows)

   **Linux / macOS**
   ```bash
   curl -fsSL https://raw.githubusercontent.com/nitinsingh2006/antigravity-multi/main/install.sh | bash -s -- -y
   ```

   **Windows (PowerShell 5.1+)**
   ```powershell
   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/nitinsingh2006/antigravity-multi/main/install.ps1))) -Yes
   ```

   `-y` / `-Yes` skips installer confirmation prompts. Your package manager may still ask for the computer's admin password; Google sign-in happens when the launcher first opens.

   <details>
   <summary>Or clone manually (without the installer)</summary>

   **Linux / macOS**
   ```bash
   git clone https://github.com/nitinsingh2006/antigravity-multi.git && cd antigravity-multi && bash setup.sh && ./run.sh
   ```

   **Windows (PowerShell)**
   ```powershell
   git clone https://github.com/nitinsingh2006/antigravity-multi.git; cd antigravity-multi; .\setup.ps1; .\run.bat
   ```
   </details>

2. **Create Profiles:** Set **Total Profiles** (`1–50`) and click **Create / Sync Profiles**.
3. **Launch & Sign In Once:** Click **Launch App** (Desktop) or **Web Hub** (`agy --hub`), sign in per profile, and your logins stay isolated and persistent across restarts.

> **Disclaimer:** Unofficial tool, not affiliated with Google. Intended for separate legitimate workspaces — **do not use for quota pooling, sharing, or bypassing rate limits**.

---

## Features

- **Isolated Persistent Logins** — Each profile runs with its own `HOME` / `USERPROFILE`, `--user-data-dir`, and (on Linux) private `dbus-run-session` + unlocked `gnome-keyring-daemon` so accounts don't overwrite each other.
- **Desktop App & Web Hub Modes** — Launch any profile as the full Desktop app (**Launch App**) or in the browser via `agy --hub` (**Web Hub**), with automatic tokenized localhost URL opening.
- **Optional Shared Chat History & Projects** — Toggleable sync across profiles for `conversations/`, `brain/`, `annotations/`, `config/projects/`, and `conversation_summaries.db` (plus separate Desktop vs. Web Hub proto caches). Logins stay strictly isolated.
- **↻ Refresh History** — Syncs stopped profiles and live-loads shared conversations into running Desktop profiles on Linux.
- **1–50 Profiles + Custom Labels** — Create up to 50 profiles with editable reminder labels and clean `● Running` / `○ Stopped` indicators.
- **Safe Lifecycle Controls** — **Launch All** (warns when launching more than 4 at once), **Stop**, **Stop All**, exit confirmation when profiles are still running, stale Chromium lock cleanup, free-port selection for Web Hub, and safe **Reset** (clears only that profile's login/session while keeping shared history and real user folders untouched).
- **Real Folder Access** — Exposes your existing `Desktop`, `Documents`, `Downloads`, `Projects`, etc. (plus a `RealHome` shortcut) inside each isolated `HOME`.
- **Auto-Detection & Desktop Shortcuts** — Automatically locates the Antigravity executable (with a one-time file picker fallback) and creates matching Desktop shortcuts/icons on Linux, macOS, and Windows.
- **Zero External Dependencies** — Pure Python 3.9+ standard library (`tkinter`). Desktop/Web Hub themselves are separate Google products.

---

## Requirements

- **Google Antigravity Desktop** and the official **`agy` CLI** (installed by the one-command installer)
- **Python 3.9+** with **Tkinter**
  - Ubuntu/Debian: `sudo apt install python3-tk dbus-user-session gnome-keyring`
  - Fedora: `sudo dnf install python3-tkinter`
  - Arch: `sudo pacman -S tk`
  - macOS: `brew install python-tk` (if not included with Python)
  - Windows: Official Python installer with *tcl/tk and IDLE* checked

## Troubleshooting

- **Logins not staying separate on Linux:** Install `dbus-user-session` and `gnome-keyring` (so `dbus-run-session` is available). Without it, profiles fall back to `--password-store=basic`.
- **Browser doesn't open on login (Linux):** Launcher creates `xdg-open` and `gio` shims in `~/.antigravity-profiles/bin/` to restore host env. To force a specific browser (e.g., Firefox), set `"preferred_browser": "firefox"` in `~/.antigravity-profiles/config.json`.
- **Web Hub says `agy` not found:** Install the `agy` CLI to use **Web Hub**, or click **Launch App** for Desktop mode.
- **Can't open Web Hub while Desktop App is running:** Both modes share the same profile state — **Stop** the Desktop App for that profile first, then click **Web Hub**.
- **Shared chats not showing in an open Desktop window:** Click **↻ Refresh History** in the launcher to sync stopped profiles and live-load shared conversations into running Desktop profiles (Linux). Note that Desktop and Web Hub keep separate `agyhub_summaries_proto.pb` caches if their runtime versions differ.
- **Antigravity executable not auto-detected:** Click **Launch App** once and select the executable in the file picker dialog; the path is saved automatically.

## Notes & Tips

- **RAM Usage:** Each full Desktop window uses significant memory. Create as many profiles as you need, and keep only a few running at once (or use **Web Hub** for lighter sessions).
- **Custom Login Browser (Linux):** Login links open in your system default browser. To force a specific browser (e.g., Firefox), set `"preferred_browser": "firefox"` in `~/.antigravity-profiles/config.json`.
- **Local Storage Only:** Everything is stored locally in `~/.antigravity-profiles/` — no external servers or cloud sync.
- **Platform testing status:** Automated unit tests cover profile isolation, config recovery, token redaction, busy-port selection, and Windows process-tree command construction. The launcher still needs real-device validation for Google login, credential stores, and application launch on Windows and macOS.

## Manual smoke tests

### Windows (5 steps)

1. In Windows PowerShell, run `install.ps1`; the installer checks that winget reports Google as publisher before silently installing Desktop or CLI.
2. Launch the Desktop shortcut, create two profiles, and launch both Desktop windows.
3. Sign into different test accounts; close and reopen both windows to confirm the sessions remain isolated.
4. Stop a profile, launch its Web Hub, and confirm it opens only the tokenized URL (not a blank `localhost` page); inspect the profile `hub.log` for redacted diagnostics if it fails.
5. Close the launcher with running profiles, choose Stop All, and confirm no Antigravity/agy child process remains in Task Manager.

### macOS (5 steps)

1. Run `bash install.sh`, then open `~/Applications/Antigravity Multi.app`; approve Gatekeeper only after confirming the locally cloned source.
2. Create two profiles and launch both Desktop windows on the installed architecture (Apple Silicon or Intel).
3. Sign into two test accounts and restart them; verify the Keychain/browser flow does not mix sessions.
4. Stop one profile and open Web Hub; confirm it opens the tokenized localhost URL and failure logs contain no token or email.
5. Stop All, reopen the launcher, and confirm profiles, shared-history preference, and the Desktop shortcut still work.

## Contributing

Contributions, bug reports, and ideas are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## License

Released under the [MIT License](LICENSE). Built by **Nitin Singh**. If this saved you time, consider giving it a ⭐ on GitHub!
