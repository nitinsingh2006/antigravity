#!/usr/bin/env python3
"""Antigravity Multi-Account Profile Launcher GUI."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import webbrowser

from core import (
    DEFAULT_PROFILES_ROOT,
    LauncherConfig,
    ProcessManager,
    Profile,
    ensure_profile_count,
    load_config,
    save_config,
    sync_all_profiles_history,
    warm_desktop_trajectories,
)


BG = "#111827"
CARD_BG = "#1f2937"
BORDER = "#374151"
FG = "#f9fafb"
MUTED = "#9ca3af"
ACCENT = "#3b82f6"
GREEN = "#10b981"
RED = "#ef4444"
AMBER = "#f59e0b"


class MultiLauncherApp:
    """Tkinter GUI for managing and launching isolated Antigravity profiles."""

    def __init__(self, root_win: tk.Tk) -> None:
        self.win = root_win
        self.win.title("Antigravity Multi-Launcher")
        self.win.geometry("900x620")
        self.win.minsize(780, 480)
        self.win.configure(bg=BG)

        self.cfg: LauncherConfig = load_config(DEFAULT_PROFILES_ROOT)
        if not self.cfg.profiles:
            self.cfg = ensure_profile_count(self.cfg, 8, DEFAULT_PROFILES_ROOT)

        if self.cfg.share_history:
            sync_all_profiles_history(self.cfg, DEFAULT_PROFILES_ROOT)

        self.pm = ProcessManager(DEFAULT_PROFILES_ROOT)
        self._row_widgets: dict[int, dict[str, tk.Widget]] = {}

        self._build_ui()
        self._render_profiles()
        self._poll_status()

    def _build_ui(self) -> None:
        # Header
        header = tk.Frame(self.win, bg=BG, padx=16, pady=12)
        header.pack(fill=tk.X)

        tk.Label(
            header,
            text="Antigravity Multi-Account Launcher",
            font=("Sans", 15, "bold"),
            fg=FG,
            bg=BG,
        ).pack(side=tk.LEFT)

        # Controls Bar
        controls = tk.Frame(self.win, bg=CARD_BG, padx=14, pady=10, highlightbackground=BORDER, highlightthickness=1)
        controls.pack(fill=tk.X, padx=16, pady=(0, 10))

        self.binary_var = tk.StringVar(value=self.cfg.binary_path)

        # Row 2: Profile Count + Global Actions
        row2 = tk.Frame(controls, bg=CARD_BG)
        row2.pack(fill=tk.X)

        tk.Label(row2, text="Total Profiles:", fg=FG, bg=CARD_BG, font=("Sans", 10, "bold")).pack(side=tk.LEFT)
        self.count_var = tk.IntVar(value=max(len(self.cfg.profiles), 8))
        spin = tk.Spinbox(
            row2,
            from_=1,
            to=50,
            width=5,
            textvariable=self.count_var,
            bg=BG,
            fg=FG,
            buttonbackground=BORDER,
            relief=tk.FLAT,
            font=("Sans", 10),
        )
        spin.pack(side=tk.LEFT, padx=8, ipady=2)

        tk.Button(
            row2,
            text="Create / Sync Profiles",
            command=self._apply_count,
            bg=ACCENT,
            fg=FG,
            relief=tk.FLAT,
            padx=12,
            pady=4,
            font=("Sans", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 16))

        tk.Button(
            row2,
            text="Stop All",
            command=self._stop_all,
            bg=RED,
            fg=FG,
            relief=tk.FLAT,
            padx=12,
            pady=4,
            font=("Sans", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        tk.Button(
            row2,
            text="Launch All",
            command=self._launch_all,
            bg=GREEN,
            fg=FG,
            relief=tk.FLAT,
            padx=12,
            pady=4,
            font=("Sans", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=8)

        # Row 3: Shared Chat History & Projects toggle
        row3 = tk.Frame(controls, bg=CARD_BG)
        row3.pack(fill=tk.X, pady=(8, 0))

        self.share_history_var = tk.BooleanVar(value=self.cfg.share_history)
        tk.Checkbutton(
            row3,
            text="Share Chat History & Projects across all profiles (login stays isolated)",
            variable=self.share_history_var,
            command=self._toggle_share_history,
            bg=CARD_BG,
            fg=FG,
            activebackground=CARD_BG,
            activeforeground=FG,
            selectcolor=BG,
            font=("Sans", 9),
            cursor="hand2",
        ).pack(side=tk.LEFT)

        tk.Button(
            row3,
            text="↻ Refresh History",
            command=self._sync_history_now,
            bg=ACCENT,
            fg=FG,
            relief=tk.FLAT,
            padx=12,
            pady=3,
            font=("Sans", 8, "bold"),
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        # Scrollable Profile List
        list_container = tk.Frame(self.win, bg=BG)
        list_container.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 12))

        self.canvas = tk.Canvas(list_container, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_container, orient=tk.VERTICAL, command=self.canvas.yview)
        self.list_frame = tk.Frame(self.canvas, bg=BG)

        self.list_frame.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas_window = self.canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self.canvas_window, width=e.width),
        )
        self.canvas.configure(yscrollcommand=scrollbar.set)

        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    def _browse_binary(self) -> None:
        path = filedialog.askopenfilename(title="Select Antigravity Binary")
        if path:
            self.binary_var.set(path)
            self._save_binary_path()

    def _save_binary_path(self) -> None:
        self.cfg.binary_path = self.binary_var.get().strip()
        save_config(self.cfg, DEFAULT_PROFILES_ROOT)

    def _toggle_share_history(self) -> None:
        self.cfg.share_history = bool(self.share_history_var.get())
        save_config(self.cfg, DEFAULT_PROFILES_ROOT)
        if self.cfg.share_history:
            sync_all_profiles_history(self.cfg, DEFAULT_PROFILES_ROOT, running_ids=self.pm.running_ids())

    def _sync_history_now(self) -> None:
        if not self.cfg.share_history:
            messagebox.showinfo("Shared History Off", "Enable 'Share Chat History & Projects' first.")
            return
        active = self.pm.running_ids()
        count = sync_all_profiles_history(
            self.cfg, DEFAULT_PROFILES_ROOT, running_ids=active
        )
        warmed = 0
        for profile in self.cfg.profiles:
            if profile.id in active and self.pm.get_mode(profile.id) == "desktop":
                if warm_desktop_trajectories(profile, DEFAULT_PROFILES_ROOT, wait_seconds=0.5) > 0:
                    warmed += 1
        msg = f"Synced chat history & projects for {count} stopped profile(s)."
        if warmed:
            msg += f"\nLive-refreshed {warmed} running Desktop profile(s)."
        messagebox.showinfo("History Refreshed", msg)

    def _apply_count(self) -> None:
        try:
            count = int(self.count_var.get())
            if count < 1 or count > 50:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Count", "Please enter a number between 1 and 50.")
            return

        self.cfg = ensure_profile_count(self.cfg, count, DEFAULT_PROFILES_ROOT)
        self._render_profiles()

    def _render_profiles(self) -> None:
        for child in self.list_frame.winfo_children():
            child.destroy()
        self._row_widgets.clear()

        for profile in self.cfg.profiles:
            self._create_profile_row(profile)
        self._refresh_statuses()

    def _create_profile_row(self, profile: Profile) -> None:
        card = tk.Frame(
            self.list_frame,
            bg=CARD_BG,
            padx=12,
            pady=8,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        card.pack(fill=tk.X, pady=4)

        tk.Label(
            card,
            text=f"#{profile.id}",
            font=("Sans", 10, "bold"),
            fg=ACCENT,
            bg=CARD_BG,
            width=3,
        ).pack(side=tk.LEFT)

        tk.Label(
            card,
            text=profile.name,
            font=("Sans", 10, "bold"),
            fg=FG,
            bg=CARD_BG,
            width=11,
            anchor="w",
        ).pack(side=tk.LEFT, padx=(4, 8))

        email_var = tk.StringVar(value=profile.email_label)
        email_entry = tk.Entry(
            card,
            textvariable=email_var,
            bg=BG,
            fg=FG,
            insertbackground=FG,
            relief=tk.FLAT,
            font=("Sans", 9),
            width=26,
        )
        email_entry.pack(side=tk.LEFT, padx=(0, 10), ipady=4)
        if not profile.email_label:
            email_entry.insert(0, "label: email@gmail.com")
            email_entry.configure(fg=MUTED)

        def on_focus_in(_e: tk.Event, ent: tk.Entry = email_entry) -> None:
            if ent.get() == "label: email@gmail.com":
                ent.delete(0, tk.END)
                ent.configure(fg=FG)

        def on_focus_out(_e: tk.Event, p: Profile = profile, ent: tk.Entry = email_entry) -> None:
            val = ent.get().strip()
            if val == "label: email@gmail.com":
                val = ""
            p.email_label = val
            save_config(self.cfg, DEFAULT_PROFILES_ROOT)
            if not val:
                ent.insert(0, "label: email@gmail.com")
                ent.configure(fg=MUTED)

        email_entry.bind("<FocusIn>", on_focus_in)
        email_entry.bind("<FocusOut>", on_focus_out)
        email_entry.bind("<Return>", lambda _e: self.win.focus())

        status_lbl = tk.Label(
            card,
            text="Stopped",
            font=("Sans", 9, "bold"),
            fg=MUTED,
            bg=CARD_BG,
            width=16,
            anchor="w",
        )
        status_lbl.pack(side=tk.LEFT, padx=4)

        reset_btn = tk.Button(
            card,
            text="Reset",
            command=lambda p=profile: self._reset_profile(p),
            bg=BORDER,
            fg=FG,
            relief=tk.FLAT,
            padx=8,
            pady=3,
            font=("Sans", 8),
            cursor="hand2",
        )
        reset_btn.pack(side=tk.RIGHT, padx=(4, 0))

        hub_btn = tk.Button(
            card,
            text="Web Hub",
            command=lambda p=profile: self._launch_hub(p),
            bg="#4b5563",
            fg=FG,
            relief=tk.FLAT,
            padx=9,
            pady=3,
            font=("Sans", 9),
            cursor="hand2",
        )
        hub_btn.pack(side=tk.RIGHT, padx=4)

        toggle_btn = tk.Button(
            card,
            text="Launch App",
            command=lambda p=profile: self._toggle_desktop(p),
            bg=GREEN,
            fg=FG,
            relief=tk.FLAT,
            padx=12,
            pady=3,
            font=("Sans", 9, "bold"),
            width=10,
            cursor="hand2",
        )
        toggle_btn.pack(side=tk.RIGHT, padx=4)

        self._row_widgets[profile.id] = {
            "status": status_lbl,
            "toggle": toggle_btn,
            "hub": hub_btn,
        }

    def _ensure_binary_path(self) -> bool:
        path_str = self.binary_var.get().strip() or self.cfg.binary_path.strip()
        if path_str and Path(path_str).is_file():
            self.cfg.binary_path = path_str
            return True
        messagebox.showinfo(
            "Locate Antigravity",
            "Could not auto-detect the Antigravity executable. Please select it once.",
        )
        chosen = filedialog.askopenfilename(title="Select Antigravity Executable")
        if not chosen:
            return False
        self.binary_var.set(chosen)
        self._save_binary_path()
        return True

    def _toggle_desktop(self, profile: Profile) -> None:
        if self.pm.is_running(profile.id):
            self.pm.stop(profile.id)
        else:
            if not self._ensure_binary_path():
                return
            try:
                self.pm.launch_desktop(self.cfg, profile)
            except Exception as exc:
                messagebox.showerror("Launch Failed", str(exc))
        self._refresh_statuses()

    def _launch_hub(self, profile: Profile) -> None:
        if self.pm.is_running(profile.id):
            mode = self.pm.get_mode(profile.id)
            if mode == "desktop":
                messagebox.showinfo(
                    "Desktop App Running",
                    f"{profile.name} is already running as Desktop App. Stop it first to open Web Hub.",
                )
                return
            url = self.pm.get_hub_url(profile) or f"http://localhost:{profile.hub_port}"
            webbrowser.open(url)
            return
        try:
            self.pm.launch_hub(self.cfg, profile)
            self._wait_and_open_hub(profile, attempts=40)
        except Exception as exc:
            messagebox.showerror("Web Hub Failed", str(exc))
        self._refresh_statuses()

    def _wait_and_open_hub(self, profile: Profile, attempts: int) -> None:
        url = self.pm.get_hub_url(profile)
        if url:
            webbrowser.open(url)
            return
        if not self.pm.is_running(profile.id):
            log_path = profile.profile_dir(DEFAULT_PROFILES_ROOT) / "hub.log"
            details = log_path.read_text(encoding="utf-8", errors="ignore").strip() if log_path.is_file() else ""
            messagebox.showerror("Web Hub Failed", details or "Web Hub exited unexpectedly.")
            self._refresh_statuses()
            return
        if attempts > 0:
            self.win.after(250, lambda: self._wait_and_open_hub(profile, attempts - 1))
        else:
            messagebox.showerror("Web Hub Timeout", f"Timed out waiting for {profile.name} Web Hub to start.")

    def _reset_profile(self, profile: Profile) -> None:
        if self.pm.is_running(profile.id):
            messagebox.showwarning("Profile Running", "Please stop this profile before resetting.")
            return
        if messagebox.askyesno(
            "Reset Profile",
            f"Clear saved login & session data for {profile.name}?",
        ):
            self.pm.reset_profile_data(profile)

    def _launch_all(self) -> None:
        stopped = [p for p in self.cfg.profiles if not self.pm.is_running(p.id)]
        if len(stopped) > 4:
            ok = messagebox.askyesno(
                "High RAM Warning",
                f"Launching {len(stopped)} Antigravity apps at once will use heavy RAM. Continue?",
            )
            if not ok:
                return
        if not self._ensure_binary_path():
            return
        for profile in stopped:
            try:
                self.pm.launch_desktop(self.cfg, profile)
            except Exception as exc:
                messagebox.showerror("Launch Failed", f"{profile.name}: {exc}")
                break
        self._refresh_statuses()

    def _stop_all(self) -> None:
        self.pm.stop_all()
        self._refresh_statuses()

    def _refresh_statuses(self) -> None:
        for profile in self.cfg.profiles:
            widgets = self._row_widgets.get(profile.id)
            if not widgets:
                continue
            pid = self.pm.get_pid(profile.id)
            status_lbl: tk.Label = widgets["status"]  # type: ignore[assignment]
            toggle_btn: tk.Button = widgets["toggle"]  # type: ignore[assignment]
            if pid is not None:
                status_lbl.configure(text="● Running", fg=GREEN)
                toggle_btn.configure(text="Stop", bg=RED)
            else:
                status_lbl.configure(text="○ Stopped", fg=MUTED)
                toggle_btn.configure(text="Launch App", bg=GREEN)

    def _poll_status(self) -> None:
        self._refresh_statuses()
        self.win.after(1500, self._poll_status)


def _resolve_icon_path() -> Path:
    bundled = Path(__file__).resolve().parent / "assets" / "icon.png"
    if bundled.is_file():
        return bundled
    return Path.home() / ".local" / "share" / "icons" / "antigravity-multi-logo.png"


def main() -> None:
    root_win = tk.Tk(className="AntigravityMultiLauncher")
    icon_path = _resolve_icon_path()
    if icon_path.is_file():
        try:
            icon_img = tk.PhotoImage(file=str(icon_path))
            root_win.iconphoto(True, icon_img)
            root_win._icon_img = icon_img  # type: ignore[attr-defined]
        except tk.TclError:
            pass
    app = MultiLauncherApp(root_win)
    def on_close() -> None:
        running = app.pm.running_ids()
        if running:
            ok = messagebox.askyesno(
                "Profiles Running",
                f"{len(running)} profile(s) are still running. Stop all and exit?",
            )
            if not ok:
                return
            app.pm.stop_all()
        root_win.destroy()

    root_win.protocol("WM_DELETE_WINDOW", on_close)
    root_win.mainloop()


if __name__ == "__main__":
    main()
