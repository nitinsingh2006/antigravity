"""GUI responsiveness smoke test for Antigravity Multi (requires a display / Xvfb)."""

from __future__ import annotations

import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import launcher


class TestGuiSmoke(unittest.TestCase):
    def test_launcher_window_opens_and_responds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(launcher, "DEFAULT_PROFILES_ROOT", Path(tmp)):
                root = tk.Tk()
                try:
                    app = launcher.MultiLauncherApp(root)
                    root.update_idletasks()
                    root.update()

                    self.assertTrue(bool(root.winfo_exists()))
                    self.assertGreater(root.winfo_width(), 100)
                    self.assertGreater(root.winfo_height(), 100)

                    responded = {"event_loop": False}
                    root.after(30, lambda: responded.__setitem__("event_loop", True))
                    app._ensure_binary_path = lambda: True
                    with mock.patch.object(
                        app.pm,
                        "launch_desktop",
                        side_effect=lambda *_args: time.sleep(0.15),
                    ) as launch:
                        app._toggle_desktop(app.cfg.profiles[0])

                        deadline = time.monotonic() + 3.0
                        toggle_btn = app._row_widgets[app.cfg.profiles[0].id]["toggle"]
                        while time.monotonic() < deadline and (
                            not responded["event_loop"] or str(toggle_btn["state"]) != "normal"
                        ):
                            root.update()
                            time.sleep(0.01)

                        self.assertTrue(responded["event_loop"], "Tkinter event loop did not respond during launch")
                        self.assertTrue(launch.called, "Desktop launch was not invoked")

                    # Test: Web Hub without token URL never calls webbrowser.open
                    profile = app.cfg.profiles[0]
                    app.pm._procs[profile.id] = mock.Mock(poll=mock.Mock(return_value=None), pid=12345)
                    app.pm._modes[profile.id] = "hub"
                    # Mock get_hub_url to return None (no token available)
                    with mock.patch.object(app.pm, "get_hub_url", return_value=None), \
                         mock.patch("launcher.webbrowser") as mock_browser, \
                         mock.patch("launcher.messagebox"):
                        app._launch_hub(profile)
                        root.update()
                        # webbrowser.open should NOT be called without token URL
                        mock_browser.open.assert_not_called()
                finally:
                    if getattr(app, "_poll_after_id", None) is not None:
                        try:
                            root.after_cancel(app._poll_after_id)
                        except tk.TclError:
                            pass
                    try:
                        root.destroy()
                    except tk.TclError:
                        pass


if __name__ == "__main__":
    unittest.main()
