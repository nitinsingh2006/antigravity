#!/usr/bin/env python3
"""Antigravity Multi-Account Profile Launcher GUI."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional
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
        self.win.geometry("980x620")
        self.win.minsize(960, 480)
        self.win.configure(bg=BG)

        self.cfg: LauncherConfig = load_config(DEFAULT_PROFILES_ROOT)
        self._async_queue = queue.Queue()
        self._async_pending = 0
        self._poll_after_id: Optional[str] = None
        if not self.cfg.profiles:
            self.cfg = ensure_profile_count(self.cfg, 8, DEFAULT_PROFILES_ROOT)

        self.pm = ProcessManager(DEFAULT_PROFILES_ROOT)
        self._row_widgets: dict[int, dict[str, tk.Widget]] = {}
        self._clearing: set[int] = set()

        self._build_ui()
        self._render_profiles()
        self._poll_status()
        if self.cfg.share_history:
            cfg = self.cfg
            self._run_async(
                lambda: sync_all_profiles_history(cfg, DEFAULT_PROFILES_ROOT),
                lambda _res, _err: None,
            )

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

    def _drain_async_queue(self) -> None:
        while True:
            try:
                on_done, result, err = self._async_queue.get_nowait()
            except queue.Empty:
                break
            self._async_pending = max(0, self._async_pending - 1)
            on_done(result, err)
        if self._async_pending > 0:
            try:
                self.win.after(25, self._drain_async_queue)
            except tk.TclError:
                pass

    def _run_async(self, work, on_done) -> None:
        """Run blocking *work* in a background thread and deliver *on_done(result, err)* via queue."""
        self._async_pending += 1
        if self._async_pending == 1:
            try:
                self.win.after(25, self._drain_async_queue)
            except tk.TclError:
                pass

        def _worker() -> None:
            result = None
            err: Optional[Exception] = None
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001
                err = exc
            self._async_queue.put((on_done, result, err))

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_share_history(self) -> None:
        self.cfg.share_history = bool(self.share_history_var.get())
        save_config(self.cfg, DEFAULT_PROFILES_ROOT)
        if self.cfg.share_history:
            cfg = self.cfg
            active = self.pm.running_ids()
            self._run_async(
                lambda: sync_all_profiles_history(cfg, DEFAULT_PROFILES_ROOT, running_ids=active),
                lambda _res, _err: None,
            )

    def _sync_history_now(self) -> None:
        if not self.cfg.share_history:
            messagebox.showinfo("Shared History Off", "Enable 'Share Chat History & Projects' first.")
            return
        active = self.pm.running_ids()
        cfg = self.cfg

        def _work():
            count = sync_all_profiles_history(cfg, DEFAULT_PROFILES_ROOT, running_ids=active)
            warmed = 0
            for profile in cfg.profiles:
                if profile.id in active and self.pm.get_mode(profile.id) == "desktop":
                    if warm_desktop_trajectories(profile, DEFAULT_PROFILES_ROOT, wait_seconds=0.5) > 0:
                        warmed += 1
            return count, warmed

        def _done(res, err: Optional[Exception]) -> None:
            if err is not None:
                messagebox.showerror("History Refresh Failed", str(err))
                return
            count, warmed = res
            msg = f"Synced chat history & projects for {count} stopped profile(s)."
            if warmed:
                msg += f"\nLive-refreshed {warmed} running Desktop profile(s)."
            messagebox.showinfo("History Refreshed", msg)

        self._run_async(_work, _done)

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

        cache_btn = tk.Button(
            card,
            text="Clear Cache",
            command=lambda p=profile: self._clear_cache(p),
            bg=BORDER,
            fg=FG,
            relief=tk.FLAT,
            padx=8,
            pady=3,
            font=("Sans", 8),
            cursor="hand2",
        )
        cache_btn.pack(side=tk.RIGHT, padx=(4, 0))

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
            "reset": reset_btn,
            "cache": cache_btn,
        }
        if profile.id in self._clearing:
            self._set_row_enabled(profile.id, False)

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
        widgets = self._row_widgets.get(profile.id)
        toggle_btn = widgets.get("toggle") if widgets else None
        if self.pm.is_running(profile.id):
            if toggle_btn is not None:
                toggle_btn.configure(state="disabled", text="Stopping...")
            self._run_async(
                lambda: self.pm.stop(profile.id),
                lambda _res, _err: self._finish_toggle_btn(toggle_btn),
            )
            return

        if not self._ensure_binary_path():
            return
        if toggle_btn is not None:
            toggle_btn.configure(state="disabled", text="Starting...")
        cfg = self.cfg

        def _done(_res, err: Optional[Exception]) -> None:
            if toggle_btn is not None and toggle_btn.winfo_exists():
                toggle_btn.configure(state="normal")
            if err is not None:
                messagebox.showerror("Launch Failed", str(err))
            self._refresh_statuses()

        self._run_async(lambda: self.pm.launch_desktop(cfg, profile), _done)

    def _finish_toggle_btn(self, toggle_btn) -> None:
        if toggle_btn is not None and toggle_btn.winfo_exists():
            toggle_btn.configure(state="normal")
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
            # Never open bare localhost without token, even if hub is running
            url = self.pm.get_hub_url(profile)
            if url:
                webbrowser.open(url)
            else:
                messagebox.showerror(
                    "Web Hub URL Not Ready",
                    f"{profile.name} Web Hub is starting but has not printed its tokenized URL yet.\n\n"
                    "For security, the launcher will not open an unauthenticated localhost page.\n"
                    "Wait a moment and click Web Hub again, or check the hub.log file for errors.",
                )
            return
        cfg = self.cfg

        def _done(_res, err: Optional[Exception]) -> None:
            if err is not None:
                messagebox.showerror("Web Hub Failed", str(err))
            else:
                widgets = self._row_widgets.get(profile.id)
                if widgets:
                    widgets["status"].configure(text="◌ Starting Web Hub...", fg=AMBER)
                # 90 seconds timeout: 90s / 0.25s = 360 attempts
                self._wait_and_open_hub(profile, attempts=360)
            self._refresh_statuses()

        self._run_async(lambda: self.pm.launch_hub(cfg, profile), _done)

    def _wait_and_open_hub(self, profile: Profile, attempts: int) -> None:
        url = self.pm.get_hub_url(profile)
        if url:
            webbrowser.open(url)
            self._refresh_statuses()
            return
        if not self.pm.is_running(profile.id):
            details = hub_failure_details(profile, DEFAULT_PROFILES_ROOT)
            messagebox.showerror(
                "Web Hub Failed",
                f"{profile.name} Web Hub exited unexpectedly.\n\n"
                + (f"Recent log (tokens/emails redacted):\n{details}" if details else "Check hub.log for details."),
            )
            self._refresh_statuses()
            return
        if attempts > 0:
            self.win.after(250, lambda: self._wait_and_open_hub(profile, attempts - 1))
        else:
            details = hub_failure_details(profile, DEFAULT_PROFILES_ROOT)
            messagebox.showerror(
                "Web Hub Timeout",
                f"{profile.name} Web Hub did not start within 90 seconds.\n\n"
                "This can happen on slower systems or if the agy CLI has issues.\n"
                "The Web Hub process is still running. Wait longer and click Web Hub again,\n"
                "or Stop the profile and check hub.log for errors."
                + (f"\n\nRecent log (tokens/emails redacted):\n{details}" if details else ""),
            )
            self._refresh_statuses()

    def _reset_profile(self, profile: Profile) -> None:
        if self.pm.is_running(profile.id):
            messagebox.showwarning("Profile Running", "Please stop this profile before resetting.")
            return
        if messagebox.askyesno(
            "Reset Profile",
            f"Clear saved login & session data for {profile.name}?",
        ):
            self._run_async(
                lambda: self.pm.reset_profile_data(profile),
                lambda _res, err: messagebox.showerror("Reset Failed", str(err)) if err else None,
            )

    def _set_row_enabled(self, profile_id: int, enabled: bool) -> None:
        widgets = self._row_widgets.get(profile_id, {})
        for key in ("toggle", "hub", "reset", "cache"):
            button = widgets.get(key)
            if button is not None and button.winfo_exists():
                button.configure(state="normal" if enabled else "disabled")

    def _clear_cache(self, profile: Profile) -> None:
        if self.pm.is_running(profile.id):
            messagebox.showwarning("Profile Running", "Please stop this profile before clearing its cache.")
            return
        if not messagebox.askyesno(
            "Clear Cache",
            f"Clear temporary cache for {profile.name}? Saved logins are kept.",
        ):
            return
        self._clearing.add(profile.id)
        self._set_row_enabled(profile.id, False)

        def _done(count, err: Optional[Exception]) -> None:
            self._clearing.discard(profile.id)
            self._set_row_enabled(profile.id, True)
            if err is not None:
                messagebox.showerror("Clear Cache Failed", str(err))
            else:
                messagebox.showinfo("Cache Cleared", f"Removed {count} cache folder(s) for {profile.name}.")

        self._run_async(lambda: self.pm.clear_profile_cache(profile), _done)

    def _launch_all(self) -> None:
        stopped = [
            p for p in self.cfg.profiles
            if p.id not in self._clearing and not self.pm.is_running(p.id)
        ]
        if len(stopped) > 4:
            ok = messagebox.askyesno(
                "High RAM Warning",
                f"Launching {len(stopped)} Antigravity apps at once will use heavy RAM. Continue?",
            )
            if not ok:
                return
        if not self._ensure_binary_path():
            return
        cfg = self.cfg

        def _work() -> None:
            for profile in stopped:
                self.pm.launch_desktop(cfg, profile)

        def _done(_res, err: Optional[Exception]) -> None:
            if err is not None:
                messagebox.showerror("Launch Failed", str(err))
            self._refresh_statuses()

        self._run_async(_work, _done)

    def _stop_all(self) -> None:
        self._run_async(self.pm.stop_all, lambda _res, _err: self._refresh_statuses())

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
        self._poll_after_id = self.win.after(1500, self._poll_status)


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
            app._run_async(app.pm.stop_all, lambda _res, _err: root_win.destroy())
            return
        root_win.destroy()

    root_win.protocol("WM_DELETE_WINDOW", on_close)
    root_win.mainloop()


if __name__ == "__main__":
    main()
