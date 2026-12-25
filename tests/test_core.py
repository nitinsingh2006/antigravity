"""Unit tests for core profile isolation and config logic."""

import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import threading
import unittest
import warnings
from pathlib import Path
from unittest import mock

from core import (
    IS_LINUX,
    IS_WINDOWS,
    LauncherConfig,
    ProcessManager,
    Profile,
    build_desktop_command,
    build_hub_command,
    build_isolated_env,
    linux_sandbox_available,
    choose_hub_port,
    ensure_browser_shims,
    ensure_profile_count,
    ensure_shared_history,
    _create_windows_junction,
    link_user_folders,
    list_shared_conversation_ids,
    load_config,
    hub_failure_details,
    history_sync_lock,
    HUB_START_TIMEOUT_SECONDS,
    HUB_POLL_INTERVAL_SECONDS,
    merge_summary_db,
    parse_hub_url,
    save_config,
    redact_sensitive_text,
    shared_dir,
    sync_all_profiles_history,
)


class TestCore(unittest.TestCase):
    def test_busy_hub_port_selects_a_free_port(self) -> None:
        blocked_port = 4401
        profile = Profile(id=1, name="Profile 1", hub_port=blocked_port)
        with mock.patch("core._hub_port_available", side_effect=lambda port: port != blocked_port):
            chosen = choose_hub_port(profile)
        self.assertEqual(chosen, blocked_port + 1)

    def test_windows_stop_requests_process_tree_termination(self) -> None:
        class FakeProcess:
            pid = 1234

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

        with tempfile.TemporaryDirectory() as tmp:
            pm = ProcessManager(Path(tmp))
            pm._procs[1] = FakeProcess()  # type: ignore[assignment]
            with mock.patch("core.IS_WINDOWS", True), mock.patch("core.subprocess.run") as run:
                self.assertTrue(pm.stop(1))
            self.assertEqual(run.call_args.args[0], ["taskkill", "/T", "/PID", "1234"])

    def test_linux_sandbox_requires_root_setuid_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "antigravity"
            binary.write_text("", encoding="utf-8")
            helper = Path(tmp) / "chrome-sandbox"
            helper.write_text("", encoding="utf-8")
            helper.chmod(0o755)
            with mock.patch("core.IS_LINUX", True):
                self.assertFalse(linux_sandbox_available(str(binary)))
                fake_stat = mock.Mock(st_uid=0, st_mode=0o4755)
                with mock.patch.object(Path, "stat", return_value=fake_stat):
                    self.assertTrue(linux_sandbox_available(str(binary)))

    def test_shared_history_lock_serializes_concurrent_launchers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entered = []

            def contender() -> None:
                with history_sync_lock(root, timeout_seconds=2):
                    entered.append("second")

            with history_sync_lock(root):
                worker = threading.Thread(target=contender)
                worker.start()
                time.sleep(0.1)
                self.assertEqual(entered, [])
            worker.join(timeout=2)
            self.assertEqual(entered, ["second"])

    def test_shared_history_lock_serializes_separate_processes(self) -> None:
        child_code = """
from pathlib import Path
from core import history_sync_lock
import sys
root = Path(sys.argv[1])
timeout = float(sys.argv[2])
try:
    with history_sync_lock(root, timeout_seconds=timeout):
        print("ACQUIRED")
except TimeoutError:
    print("BUSY")
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with history_sync_lock(root):
                busy = subprocess.run(
                    [sys.executable, "-c", child_code, str(root), "0.2"],
                    cwd=Path(__file__).resolve().parents[1],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=True,
                )
                self.assertIn("BUSY", busy.stdout)
            available = subprocess.run(
                [sys.executable, "-c", child_code, str(root), "2"],
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            self.assertIn("ACQUIRED", available.stdout)

    def test_windows_shared_history_uses_junction_when_symlinks_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = Profile(id=1, name="Profile 1")
            with mock.patch("core.IS_WINDOWS", True), \
                 mock.patch.object(Path, "symlink_to", side_effect=OSError("denied")), \
                 mock.patch("core._create_windows_junction", return_value=True) as junction:
                ensure_shared_history(profile, root)
            self.assertGreater(junction.call_count, 0)

    def test_windows_shared_history_warns_when_junction_and_symlink_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = Profile(id=1, name="Profile 1")
            with mock.patch("core.IS_WINDOWS", True), \
                 mock.patch.object(Path, "symlink_to", side_effect=OSError("denied")), \
                 mock.patch("core._create_windows_junction", return_value=False), \
                 warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                ensure_shared_history(profile, root)
            self.assertTrue(caught)
            self.assertTrue(any("will not live-sync" in str(item.message) for item in caught))
            local = profile.home_dir(root) / ".gemini" / "antigravity" / "conversations"
            shared = shared_dir(root) / "antigravity" / "conversations"
            self.assertTrue(local.is_dir())
            self.assertTrue(shared.is_dir())

    @unittest.skipUnless(os.name == "nt", "native junction smoke test requires Windows")
    def test_windows_shared_history_junction_rerun_preserves_shared_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = Profile(id=1, name="Profile 1")
            shared = shared_dir(root) / "antigravity" / "conversations"
            local = profile.home_dir(root) / ".gemini" / "antigravity" / "conversations"
            shared.mkdir(parents=True)
            (shared / "chat.db").write_text("preserve", encoding="utf-8")
            local.parent.mkdir(parents=True)
            with mock.patch("core.IS_WINDOWS", True):
                self.assertTrue(_create_windows_junction(local, shared))
                ensure_shared_history(profile, root)
                ensure_shared_history(profile, root)
            self.assertEqual((shared / "chat.db").read_text(encoding="utf-8"), "preserve")

    def test_windows_installer_requires_google_publisher_verification(self) -> None:
        installer = (Path(__file__).resolve().parents[1] / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("Google.Antigravity", installer)
        self.assertIn("Google.AntigravityCLI", installer)
        self.assertIn("winget show --id $PackageId -e --source winget", installer)
        self.assertIn("Publisher", installer)
        self.assertIn("Refusing to install", installer)
        self.assertIn("function Write-SelfCheck", installer)
        self.assertIn("Start-Process -FilePath (Join-Path $InstallDir \"run.bat\")", installer)

    def test_posix_installer_has_official_desktop_and_sandbox_paths(self) -> None:
        installer = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
        self.assertIn("antigravity-auto-updater-dev", installer)
        self.assertIn("apt-get install -y antigravity-app", installer)
        self.assertIn("repair_linux_sandbox", installer)
        self.assertIn("chmod 4755", installer)
        self.assertIn("==> Self-check", installer)
        self.assertIn("DESKTOP_METHOD=\"appimage\"", installer)
        self.assertIn("DESKTOP_METHOD=\"dmg\"", installer)
        self.assertIn('desktop_file="Antigravity.deb"', installer)
        self.assertIn("Official Google DEB download failed", installer)
        self.assertIn("Official Google tar.gz download failed", installer)
        self.assertIn("Official Google DMG download failed", installer)

    def test_posix_deb_install_continues_to_clone_and_setup(self) -> None:
        installer = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
        deb_install = installer.index('$SUDO dpkg -i "$download_file"')
        clone_or_update = installer.index('echo "==> Preparing repository at $INSTALL_DIR..."')
        setup = installer.index('echo "==> Running setup.sh..."')
        self.assertLess(deb_install, clone_or_update)
        self.assertLess(clone_or_update, setup)
        self.assertNotIn("exit 0", installer[deb_install:clone_or_update])

    def test_hub_wait_budget_and_redacted_failure_log(self) -> None:
        self.assertGreaterEqual(HUB_START_TIMEOUT_SECONDS, 90)
        self.assertEqual(HUB_POLL_INTERVAL_SECONDS, 0.25)
        self.assertIsNone(parse_hub_url("listening at http://localhost:4401/"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = Profile(id=1, name="Profile 1")
            log = profile.profile_dir(root) / "hub.log"
            log.parent.mkdir(parents=True)
            log.write_text(
                "Open http://localhost:4401/#t=secret-token\naccess_token=another-secret\nfailed\n",
                encoding="utf-8",
            )
            details = hub_failure_details(profile, root)
            self.assertIn("#t=[REDACTED]", details)
            self.assertIn("access_token=[REDACTED]", details)
            self.assertNotIn("secret-token", details)
            self.assertEqual(redact_sensitive_text("password: abc"), "password:[REDACTED]")
            self.assertEqual(redact_sensitive_text("user@example.com"), "[REDACTED_EMAIL]")

    def test_hub_output_keeps_url_in_memory_and_redacts_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = Profile(id=1, name="Profile 1")
            proc = subprocess.Popen(
                [sys.executable, "-c", "print('http://localhost:4401/#t=hub-token user@example.com')"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            pm = ProcessManager(root)
            pm._capture_process_output(profile, proc, "hub")
            proc.wait(timeout=5)
            deadline = time.monotonic() + 2
            while pm.get_hub_url(profile) is None and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(pm.get_hub_url(profile), "http://localhost:4401/#t=hub-token")
            log = (profile.profile_dir(root) / "hub.log").read_text(encoding="utf-8")
            self.assertNotIn("hub-token", log)
            self.assertNotIn("user@example.com", log)

    def test_corrupt_config_is_backed_up_and_stale_paths_are_repaired(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            root.mkdir(exist_ok=True)
            (root / "config.json").write_text("{not json", encoding="utf-8")
            cfg = load_config(root)
            self.assertEqual(cfg.profiles, [])
            self.assertFalse((root / "config.json").exists())
            self.assertEqual(len(list(root.glob("config.json.corrupt-*"))), 1)

            valid = root / "agy"
            valid.write_text("#!/bin/sh\n", encoding="utf-8")
            valid.chmod(0o755)
            (root / "config.json").write_text(
                '{"binary_path": "/gone/desktop", "agy_path": "' + str(valid) + '", "profiles": []}',
                encoding="utf-8",
            )
            with mock.patch("core.detect_antigravity_binary", return_value="/detected/desktop"):
                repaired = load_config(root)
            self.assertEqual(repaired.binary_path, "/detected/desktop")
            self.assertEqual(repaired.agy_path, str(valid))
    def test_ensure_profile_count_creates_isolated_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            desktop = root / "antigravity"
            agy = root / "agy"
            for executable in (desktop, agy):
                executable.write_text("#!/bin/sh\n", encoding="utf-8")
                executable.chmod(0o755)
            cfg = LauncherConfig(binary_path=str(desktop), agy_path=str(agy))
            cfg = ensure_profile_count(cfg, 8, root=root)

            self.assertEqual(len(cfg.profiles), 8)
            for idx, p in enumerate(cfg.profiles, start=1):
                self.assertEqual(p.id, idx)
                self.assertEqual(p.hub_port, 4400 + idx)
                self.assertTrue((p.home_dir(root) / ".config").is_dir())
                self.assertTrue((p.home_dir(root) / ".local" / "share").is_dir())
                self.assertTrue((p.home_dir(root) / ".cache").is_dir())
                self.assertTrue(p.user_data_dir(root).is_dir())

            reloaded = load_config(root)
            self.assertEqual(len(reloaded.profiles), 8)
            self.assertEqual(reloaded.binary_path, str(desktop))

    def test_build_isolated_env_overrides_home_and_xdg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = Profile(id=3, name="Profile 3", email_label="p3@example.com", hub_port=4403)
            env = build_isolated_env(
                profile,
                base_env={
                    "HOME": "/home/real",
                    "PATH": "/usr/bin",
                    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
                    "GNOME_KEYRING_CONTROL": "/tmp/kr",
                },
                root=root,
            )
            expected_home = str(root / "profile_3" / "home")
            expected_bin = str(root / "bin")
            self.assertEqual(env["HOME"], expected_home)
            self.assertEqual(env["AGY_ORIG_HOME"], "/home/real")
            self.assertEqual(env["AGY_ORIG_DBUS_SESSION_BUS_ADDRESS"], "unix:path=/run/user/1000/bus")
            self.assertEqual(env["AGY_ORIG_PATH"], "/usr/bin")
            self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", env)
            self.assertNotIn("GNOME_KEYRING_CONTROL", env)
            if IS_WINDOWS:
                self.assertEqual(env["USERPROFILE"], expected_home)
                self.assertEqual(env["APPDATA"], str(root / "profile_3" / "home" / "AppData" / "Roaming"))
                self.assertEqual(env["LOCALAPPDATA"], str(root / "profile_3" / "home" / "AppData" / "Local"))
            else:
                self.assertEqual(env["XDG_CONFIG_HOME"], f"{expected_home}/.config")
                self.assertEqual(env["XDG_DATA_HOME"], f"{expected_home}/.local/share")
                self.assertEqual(env["XDG_CACHE_HOME"], f"{expected_home}/.cache")
                self.assertEqual(env["PATH"], f"{expected_bin}:/usr/bin")
                self.assertEqual(env["BROWSER"], f"{expected_bin}/xdg-open")
                if IS_LINUX:
                    self.assertEqual(env["NO_AT_BRIDGE"], "1")
                    self.assertEqual(env["GTK_A11Y"], "none")

            # Nested launch (PATH already contains shim_dir) must not recurse
            nested_env = build_isolated_env(
                profile,
                base_env={"HOME": "/home/real", "PATH": f"{expected_bin}{os.pathsep}/usr/bin"},
                root=root,
            )
            self.assertEqual(nested_env["AGY_ORIG_PATH"], "/usr/bin")

    def test_ensure_browser_shims_creates_executables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            if not IS_LINUX:
                bin_dir = ensure_browser_shims(root, preferred_browser="firefox")
                self.assertTrue(bin_dir.is_dir())
                self.assertFalse((bin_dir / "xdg-open").exists())
                return

            # Use a temporary executable so this test works on headless CI without Firefox installed
            fake_browser = root / "fake-firefox"
            fake_browser.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            fake_browser.chmod(0o755)

            bin_dir = ensure_browser_shims(root, preferred_browser=str(fake_browser))
            xdg_shim = bin_dir / "xdg-open"
            gio_shim = bin_dir / "gio"
            self.assertTrue(xdg_shim.is_file())
            self.assertTrue(gio_shim.is_file())
            self.assertTrue(xdg_shim.stat().st_mode & 0o111)
            self.assertTrue(gio_shim.stat().st_mode & 0o111)
            self.assertIn("AGY_ORIG_DBUS_SESSION_BUS_ADDRESS", xdg_shim.read_text(encoding="utf-8"))
            self.assertIn(str(fake_browser), xdg_shim.read_text(encoding="utf-8"))
            self.assertIn('if [ "${1:-}" = "open" ]', gio_shim.read_text(encoding="utf-8"))
            self.assertIn(str(fake_browser), gio_shim.read_text(encoding="utf-8"))

            # Default mode (no preferred_browser) delegates to the user's system browser
            bin_dir_default = ensure_browser_shims(root / "default")
            xdg_default = (bin_dir_default / "xdg-open").read_text(encoding="utf-8")
            self.assertNotIn(str(fake_browser), xdg_default)
            self.assertIn("xdg-open", xdg_default)

    def test_commands_and_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = Profile(id=2, name="Profile 2", email_label="a@b.com", hub_port=4402)
            with mock.patch("core.linux_sandbox_available", return_value=True):
                cmd_basic = build_desktop_command("/opt/antigravity", profile, root=root, use_dbus_session=False)
            self.assertEqual(cmd_basic[0], "/opt/antigravity")
            self.assertIn(f"--user-data-dir={root / 'profile_2' / 'user-data'}", cmd_basic)
            self.assertEqual(cmd_basic[-1], "--new-window")
            if IS_LINUX:
                self.assertIn("--password-store=basic", cmd_basic)
                self.assertNotIn("--no-sandbox", cmd_basic)
                self.assertNotIn("--disable-gpu-sandbox", cmd_basic)

            with mock.patch("core.linux_sandbox_available", return_value=True):
                cmd_dbus = build_desktop_command("/opt/antigravity", profile, root=root, use_dbus_session=True)
            self.assertIn("/opt/antigravity", cmd_dbus)
            self.assertIn(f"--user-data-dir={root / 'profile_2' / 'user-data'}", cmd_dbus)
            self.assertEqual(cmd_dbus[-1], "--new-window")
            if not IS_WINDOWS:
                self.assertIn("dbus-run-session", cmd_dbus[0])
                self.assertNotIn("--no-sandbox", cmd_dbus)
                self.assertNotIn("--disable-gpu-sandbox", cmd_dbus)
            if IS_LINUX:
                with mock.patch("core.linux_sandbox_available", return_value=False):
                    fallback = build_desktop_command("/opt/antigravity", profile, root=root, use_dbus_session=False)
                self.assertIn("--no-sandbox", fallback)
            hub_cmd = build_hub_command("/usr/local/bin/agy", profile, use_dbus_session=False)
            self.assertEqual(hub_cmd, ["/usr/local/bin/agy", "--hub", "--hub-port", "4402"])
            if not IS_WINDOWS:
                hub_cmd_dbus = build_hub_command("/usr/local/bin/agy", profile, use_dbus_session=True)
                self.assertIn("dbus-run-session", hub_cmd_dbus[0])
                self.assertEqual(hub_cmd_dbus[-4:], ["/usr/local/bin/agy", "--hub", "--hub-port", "4402"])
            self.assertEqual(
                parse_hub_url("  Open in your browser:  http://localhost:4402/#t=abc123XYZ\n"),
                "http://localhost:4402/#t=abc123XYZ",
            )
            cfg = LauncherConfig(binary_path="/opt/antigravity", agy_path="/usr/local/bin/agy", profiles=[profile])
            save_config(cfg, root)
            loaded = load_config(root)
            self.assertEqual(loaded.profiles[0].email_label, "a@b.com")

    def test_macos_and_windows_desktop_commands_keep_sandbox_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = Profile(id=1, name="Profile 1")
            for is_windows in (False, True):
                with self.subTest(platform="Windows" if is_windows else "macOS"), \
                     mock.patch("core.IS_LINUX", False), \
                     mock.patch("core.IS_WINDOWS", is_windows):
                    command = build_desktop_command(
                        "/Applications/Antigravity.app/Contents/MacOS/Antigravity",
                        profile,
                        root=Path(tmp),
                        use_dbus_session=False,
                    )
                self.assertEqual(command[0], "/Applications/Antigravity.app/Contents/MacOS/Antigravity")
                self.assertIn("--new-window", command)
                self.assertTrue(any(arg.startswith("--user-data-dir=") for arg in command))
                self.assertNotIn("--no-sandbox", command)

    def test_merge_summary_db_uses_sqlite_backup_for_new_destination(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "source.db"
            dst = root / "destination.db"
            src_con = sqlite3.connect(str(src))
            src_con.execute("PRAGMA journal_mode=WAL")
            src_con.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, title TEXT, last_modified_time TEXT)"
            )
            src_con.execute(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
                ("wal-row", "WAL title", "2026-12-25 00:00:00"),
            )
            src_con.commit()
            self.assertTrue(Path(str(src) + "-wal").exists())

            merge_summary_db(src, dst)
            result = sqlite3.connect(str(dst))
            row = result.execute(
                "SELECT title FROM conversation_summaries WHERE conversation_id='wal-row'"
            ).fetchone()
            result.close()
            src_con.close()
            self.assertEqual(row, ("WAL title",))

    def test_merge_summary_db_surfaces_sqlite_busy_instead_of_silent_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "source.db"
            dst = root / "destination.db"

            def init_db(path: Path, title: str) -> None:
                con = sqlite3.connect(str(path))
                con.execute(
                    "CREATE TABLE conversation_summaries ("
                    "conversation_id TEXT PRIMARY KEY, title TEXT, last_modified_time TEXT)"
                )
                con.execute(
                    "INSERT INTO conversation_summaries VALUES ('c1', ?, '2026-12-25 00:00:00')",
                    (title,),
                )
                con.commit()
                con.close()

            init_db(src, "source")
            init_db(dst, "destination")
            blocker = sqlite3.connect(str(dst))
            blocker.execute("BEGIN EXCLUSIVE")
            blocker.execute("UPDATE conversation_summaries SET title='locked'")
            try:
                with mock.patch("core.SQLITE_BUSY_TIMEOUT_SECONDS", 0.02):
                    with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                        merge_summary_db(src, dst)
            finally:
                blocker.rollback()
                blocker.close()

    def test_shared_history_symlinks_and_reset_preserves_shared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = Profile(id=1, name="Profile 1")
            p2 = Profile(id=2, name="Profile 2")

            # Seed an existing conversation and project in profile 1
            cdir = p1.home_dir(root) / ".gemini" / "antigravity" / "conversations"
            cdir.mkdir(parents=True)
            (cdir / "chat-1.pb").write_text("hello", encoding="utf-8")

            proj_dir = p1.home_dir(root) / ".gemini" / "config" / "projects"
            proj_dir.mkdir(parents=True)
            (proj_dir / "proj-1.json").write_text('{"id":"proj-1"}', encoding="utf-8")

            ensure_shared_history(p1, root)
            ensure_shared_history(p2, root)

            p1_conv = p1.home_dir(root) / ".gemini" / "antigravity" / "conversations"
            p2_conv = p2.home_dir(root) / ".gemini" / "antigravity" / "conversations"
            p2_proj = p2.home_dir(root) / ".gemini" / "config" / "projects"
            self.assertTrue(p1_conv.is_symlink())
            self.assertTrue(p2_conv.is_symlink())
            self.assertEqual((p2_conv / "chat-1.pb").read_text(encoding="utf-8"), "hello")
            self.assertEqual((p2_proj / "proj-1.json").read_text(encoding="utf-8"), '{"id":"proj-1"}')

            # Resetting profile 1 must NOT delete shared history
            pm = ProcessManager(root)
            pm.reset_profile_data(p1)
            self.assertTrue((shared_dir(root) / "antigravity" / "conversations" / "chat-1.pb").is_file())
            self.assertEqual((p2_conv / "chat-1.pb").read_text(encoding="utf-8"), "hello")

    def test_merge_and_sync_summary_db(self) -> None:
        def init_db(path: Path, rows: list[tuple[str, str, str]]) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(path))
            con.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, "
                "title TEXT NOT NULL, "
                "last_modified_time TEXT NOT NULL)"
            )
            con.executemany(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
                rows,
            )
            con.commit()
            con.close()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = ensure_profile_count(LauncherConfig(share_history=True), 2, root)
            db1 = cfg.profiles[0].home_dir(root) / ".gemini" / "antigravity" / "conversation_summaries.db"
            db2 = cfg.profiles[1].home_dir(root) / ".gemini" / "antigravity" / "conversation_summaries.db"

            init_db(db1, [("c1", "Old Title", "2026-12-25 01:00:00"), ("c2", "From P1", "2026-12-25 02:00:00")])
            init_db(db2, [("c1", "New Title", "2026-12-25 03:00:00"), ("c3", "From P2", "2026-12-25 02:30:00")])

            synced = sync_all_profiles_history(cfg, root)
            self.assertEqual(synced, 2)

            for db_path in (db1, db2):
                con = sqlite3.connect(str(db_path))
                got = dict(con.execute("SELECT conversation_id, title FROM conversation_summaries").fetchall())
                con.close()
                self.assertEqual(got, {"c1": "New Title", "c2": "From P1", "c3": "From P2"})

    def test_link_user_folders_and_reset_preserves_real_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "profiles"
            fake_real_home = Path(tmp) / "real_home"
            (fake_real_home / "Projects").mkdir(parents=True)
            (fake_real_home / "MultiChat").mkdir()
            secret_file = fake_real_home / "Projects" / "my_app.py"
            secret_file.write_text("print('safe')\n", encoding="utf-8")
            top_level_file = fake_real_home / "README.txt"
            top_level_file.write_text("safe too\n", encoding="utf-8")
            (fake_real_home / ".private").mkdir()
            (fake_real_home / ".private" / "login.json").write_text("private", encoding="utf-8")

            profile = Profile(id=1, name="Profile 1")
            link_user_folders(profile, root=root, real_home=fake_real_home)

            prof_home = profile.home_dir(root)
            self.assertTrue((prof_home / "Projects").is_symlink())
            self.assertTrue((prof_home / "MultiChat").is_symlink())
            self.assertTrue((prof_home / "README.txt").is_symlink())
            self.assertTrue((prof_home / "RealHome").is_symlink())
            self.assertFalse((prof_home / ".private").exists())
            self.assertEqual((prof_home / "Projects" / "my_app.py").read_text(encoding="utf-8"), "print('safe')\n")

            # Resetting the profile must NEVER touch real user folders
            ProcessManager(root).reset_profile_data(profile)
            self.assertTrue(secret_file.is_file())
            self.assertEqual(secret_file.read_text(encoding="utf-8"), "print('safe')\n")
            self.assertEqual(top_level_file.read_text(encoding="utf-8"), "safe too\n")
            self.assertTrue((profile.home_dir(root) / "Projects").is_symlink())
            self.assertTrue((profile.home_dir(root) / "README.txt").is_symlink())

    def test_profile_sync_uses_realhome_and_does_not_overwrite_clashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "profiles"
            real_home = Path(tmp) / "real_home"
            real_home.mkdir()
            (real_home / "placement_project").mkdir()
            (real_home / "placement_project" / "app.py").write_text("safe", encoding="utf-8")
            (real_home / "clash.txt").write_text("real", encoding="utf-8")

            profile = Profile(id=1, name="Profile 1")
            link_user_folders(profile, root=root, real_home=real_home)
            profile_home = profile.home_dir(root)
            (profile_home / "clash.txt").unlink()
            (profile_home / "clash.txt").write_text("profile", encoding="utf-8")
            (real_home / "MultiChat").mkdir()

            # This mirrors Create/Sync for an existing profile.  It must use
            # RealHome rather than the launcher process's own HOME.
            ensure_profile_count(LauncherConfig(profiles=[profile]), 1, root=root)

            self.assertTrue((profile_home / "MultiChat").is_symlink())
            self.assertEqual((profile_home / "clash.txt").read_text(encoding="utf-8"), "profile")

    def test_web_hub_cli_history_syncs_with_desktop_shared_pool(self) -> None:
        def init_db(path: Path, rows: list[tuple[str, str, str, str]]) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(path))
            con.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, "
                "title TEXT NOT NULL, "
                "app_data_dir TEXT NOT NULL, "
                "last_modified_time TEXT NOT NULL)"
            )
            con.executemany(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?)",
                rows,
            )
            con.commit()
            con.close()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = ensure_profile_count(LauncherConfig(share_history=True), 2, root)
            p1, p2 = cfg.profiles[0], cfg.profiles[1]

            # Seed a Web Hub conversation file and summary DB row in profile 2
            cli_conv = p2.home_dir(root) / ".gemini" / "antigravity-cli" / "conversations"
            cli_conv.mkdir(parents=True, exist_ok=True)
            (cli_conv / "hub-chat.db").write_text("hub", encoding="utf-8")

            p1_desktop_db = p1.home_dir(root) / ".gemini" / "antigravity" / "conversation_summaries.db"
            p2_cli_db = p2.home_dir(root) / ".gemini" / "antigravity-cli" / "conversation_summaries.db"
            init_db(p1_desktop_db, [("d1", "Desktop Chat", "antigravity", "2026-12-25 01:00:00")])
            init_db(p2_cli_db, [("h1", "Web Hub Chat", "antigravity-cli", "2026-12-25 02:00:00")])

            sync_all_profiles_history(cfg, root)

            # Both Desktop and Web Hub dirs should point to the same shared conversations pool
            self.assertTrue((p1.home_dir(root) / ".gemini" / "antigravity-cli" / "conversations").is_symlink())
            self.assertEqual(
                (p1.home_dir(root) / ".gemini" / "antigravity-cli" / "conversations" / "hub-chat.db").read_text(encoding="utf-8"),
                "hub",
            )

            # Both summary DBs should have both conversations with their own app_data_dir value
            for db_path, expected_dir in (
                (p1_desktop_db, "antigravity"),
                (p2_cli_db, "antigravity-cli"),
                (p1.home_dir(root) / ".gemini" / "antigravity-cli" / "conversation_summaries.db", "antigravity-cli"),
            ):
                con = sqlite3.connect(str(db_path))
                rows = {r[0]: (r[1], r[2]) for r in con.execute("SELECT conversation_id, title, app_data_dir FROM conversation_summaries").fetchall()}
                con.close()
                self.assertEqual(rows, {
                    "d1": ("Desktop Chat", expected_dir),
                    "h1": ("Web Hub Chat", expected_dir),
                })

    def test_merge_summary_db_repairs_blank_titles(self) -> None:
        def init_db(path: Path, rows: list[tuple[str, str, str]]) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(path))
            con.execute(
                "CREATE TABLE conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, "
                "title TEXT NOT NULL, "
                "last_modified_time TEXT NOT NULL)"
            )
            con.executemany(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
                rows,
            )
            con.commit()
            con.close()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "shared.db"
            dst = root / "desktop.db"
            init_db(src, [("c1", "Real Title", "2026-12-25 01:00:00")])
            init_db(dst, [("c1", "", "2026-12-25 01:00:00")])

            merge_summary_db(src, dst)
            con = sqlite3.connect(str(dst))
            got = con.execute("SELECT title FROM conversation_summaries WHERE conversation_id='c1'").fetchone()[0]
            con.close()
            self.assertEqual(got, "Real Title")

            # Incoming blank title with newer timestamp must not erase existing title
            newer_blank = root / "blank.db"
            init_db(newer_blank, [("c1", "", "2026-12-25 05:00:00")])
            merge_summary_db(newer_blank, dst)
            con = sqlite3.connect(str(dst))
            got2 = con.execute("SELECT title FROM conversation_summaries WHERE conversation_id='c1'").fetchone()[0]
            con.close()
            self.assertEqual(got2, "Real Title")

    def test_list_shared_conversation_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(list_shared_conversation_ids(root), [])
            conv_dir = shared_dir(root) / "antigravity" / "conversations"
            conv_dir.mkdir(parents=True)
            (conv_dir / "bbb.db").write_bytes(b"")
            (conv_dir / "aaa.db").write_bytes(b"")
            (conv_dir / "ignore.txt").write_bytes(b"")
            self.assertEqual(list_shared_conversation_ids(root), ["aaa", "bbb"])


if __name__ == "__main__":
    unittest.main()
