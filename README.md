<div align="center">
  <img src="assets/icon.png" alt="Antigravity Multi Logo" width="110" />
  <h1>Antigravity Multi</h1>
  <p><strong>Run multiple isolated Google Antigravity accounts side-by-side with persistent logins and shared chat history.</strong></p>

  <p>
    <a href="https://github.com/nitinsingh2006/antigravity/actions/workflows/tests.yml"><img src="https://github.com/nitinsingh2006/antigravity/actions/workflows/tests.yml/badge.svg" alt="Tests" /></a>
    <img src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-blue" alt="Platform" />
    <img src="https://img.shields.io/badge/python-3.9%2B-yellow" alt="Python" />
    <img src="https://img.shields.io/badge/dependencies-zero-brightgreen" alt="Zero Dependencies" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="License" /></a>
  </p>
</div>

---

## What It Does

**Antigravity Multi** is a lightweight, zero-dependency desktop launcher that lets you create and manage as many isolated **Google Antigravity** profiles as you need (e.g. `Profile 1` to `Profile 8+`), each signed into a **different email account** at the same time.

- Stop a profile and relaunch it later — **it stays logged into its own account**.
- Optional **Shared Chat History & Projects** — start a conversation or project in one profile and pick it right back up in another.
- Launch either the full **Desktop App** or the lightweight **Web Hub** (`agy --hub`).

## Features

- **Persistent Multi-Account Logins** — Every profile keeps its own isolated data & credential store so accounts never overwrite each other.
- **Shared Chat History & Projects** — Toggleable sync across all profiles while keeping logins strictly separate.
- **One-Click Controls** — Create any number of profiles, add custom email labels, launch/stop individually or all at once, and reset a single profile without losing shared chats.
- **Zero External Dependencies** — Built purely with Python's standard library (`tkinter`).
- **Auto-Detection** — Finds your Antigravity executable automatically (or prompts once if installed in a custom path).
- **Desktop Integration** — Automatically creates a desktop shortcut on setup.

## Requirements

- **Google Antigravity** installed on your machine
- **Python 3.9+** with **Tkinter**
  - Ubuntu/Debian: `sudo apt install python3-tk dbus-user-session gnome-keyring`
  - Fedora: `sudo dnf install python3-tkinter`
  - Arch: `sudo pacman -S tk`
  - macOS: `brew install python-tk` (if not included with Python)
  - Windows: Standard Python installer (with *tcl/tk and IDLE* checked)

---

## Setup

> **Clone the repository first**, then run the setup command for your OS from inside the cloned folder. The setup script will not run outside a cloned copy.

### Linux

```bash
git clone https://github.com/nitinsingh2006/antigravity.git && cd antigravity && bash setup.sh && ./run.sh
```

### macOS

```bash
git clone https://github.com/nitinsingh2006/antigravity.git && cd antigravity && bash setup.sh && ./run.sh
```

### Windows (PowerShell)

```powershell
git clone https://github.com/nitinsingh2006/antigravity.git; cd antigravity; .\setup.ps1; .\run.bat
```

---

## How to Use

1. Open **Antigravity Multi** from your Desktop shortcut (or run `./run.sh` / `.\run.bat`).
2. Set **Total Profiles** (e.g., `8`) and click **Create / Sync Profiles**.
3. Optionally type your email as a label next to each profile so you know which account belongs where.
4. Click **Launch App** (or **Web Hub**) and sign in once per profile — your login is remembered across restarts.
5. Keep **Share Chat History & Projects** checked if you want conversations and projects visible across every profile.

## Tips

- **RAM:** Each full Antigravity desktop window uses significant memory. Create as many profiles as you need, and keep only 1–3 open at a time (or use **Web Hub** for lighter sessions).
- **Custom Login Browser (Linux):** By default, login links open in your system default browser. To force a specific browser (e.g. Firefox), set `"preferred_browser": "firefox"` in `~/.antigravity-profiles/config.json`.

## Note

Use multiple profiles responsibly and in accordance with Google's Terms of Service.

## License

Released under the [MIT License](LICENSE). If this saved you time, consider giving it a ⭐ on GitHub!
