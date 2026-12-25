"""Core profile and process management for Antigravity Multi-Launcher."""

from __future__ import annotations

import json
import errno
import os
import platform
import re
import shutil
import signal
import socket
import stat
import sqlite3
import ssl
import subprocess
import threading
import time
import urllib.request
import warnings
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


IS_WINDOWS = platform.system() == "Windows"
IS_MACOS = platform.system() == "Darwin"
IS_LINUX = platform.system() == "Linux"

DEFAULT_PROFILES_ROOT = Path.home() / ".antigravity-profiles"
HUB_START_TIMEOUT_SECONDS = 90.0
HUB_POLL_INTERVAL_SECONDS = 0.25
_HISTORY_LOCKS_GUARD = threading.Lock()
_HISTORY_THREAD_LOCKS: Dict[str, threading.Lock] = {}
SQLITE_BUSY_TIMEOUT_SECONDS = 30.0


def _binary_candidates() -> List[Path]:
    """Return common Antigravity executable locations for the current OS."""
    if IS_MACOS:
        return [
            Path("/Applications/Antigravity.app/Contents/MacOS/Antigravity"),
            Path.home() / "Applications" / "Antigravity.app" / "Contents" / "MacOS" / "Antigravity",
        ]
    if IS_WINDOWS:
        candidates: List[Path] = []
        local_app = os.environ.get("LOCALAPPDATA")
        prog_files = os.environ.get("ProgramFiles")
        if local_app:
            candidates.append(Path(local_app) / "antigravity" / "bin" / "antigravity-app")
            candidates.append(Path(local_app) / "Programs" / "Antigravity" / "Antigravity.exe")
            candidates.append(Path(local_app) / "Google" / "Antigravity" / "Antigravity.exe")
            candidates.append(Path(local_app) / "Google" / "Antigravity" / "Application" / "Antigravity.exe")
        if prog_files:
            candidates.append(Path(prog_files) / "Antigravity" / "Antigravity.exe")
            candidates.append(Path(prog_files) / "Google" / "Antigravity" / "Antigravity.exe")
        return candidates
    return [
        Path.home() / "Downloads" / "Antigravity" / "Antigravity-x64" / "antigravity",
        Path.home() / ".local" / "bin" / "antigravity-app",
        Path.home() / ".local" / "opt" / "antigravity" / "Antigravity.AppImage",
        Path("/usr/bin/antigravity-app"),
        Path("/usr/local/bin/antigravity-app"),
        Path("/opt/antigravity/antigravity"),
        Path("/usr/bin/antigravity"),
        Path("/usr/local/bin/antigravity"),
    ]


DEFAULT_BINARY_CANDIDATES = _binary_candidates()


def _existing_executable(path: str) -> bool:
    """Check configured executable paths without executing or modifying them."""
    candidate = Path(os.path.expandvars(os.path.expanduser(path)))
    return candidate.is_file() and (IS_WINDOWS or os.access(candidate, os.X_OK))


def _windows_app_path(executable_name: str) -> str:
    """Read an App Paths registration when running on Windows."""
    if not IS_WINDOWS:
        return ""
    try:
        import winreg  # type: ignore[import-not-found]

        locations = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
        subkey = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{executable_name}"
        for hive in locations:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    value, _kind = winreg.QueryValueEx(key, None)
                if _existing_executable(str(value)):
                    return str(value)
            except OSError:
                continue
    except (ImportError, OSError):
        pass
    return ""


@dataclass
class Profile:
    """Represents an isolated Antigravity account profile."""

    id: int
    name: str
    email_label: str = ""
    hub_port: int = 4401

    def profile_dir(self, root: Path = DEFAULT_PROFILES_ROOT) -> Path:
        return root / f"profile_{self.id}"

    def home_dir(self, root: Path = DEFAULT_PROFILES_ROOT) -> Path:
        return self.profile_dir(root) / "home"

    def user_data_dir(self, root: Path = DEFAULT_PROFILES_ROOT) -> Path:
        return self.profile_dir(root) / "user-data"


@dataclass
class LauncherConfig:
    """Persisted configuration for the multi-profile launcher."""

    binary_path: str = ""
    agy_path: str = ""
    share_history: bool = True
    preferred_browser: str = ""
    profiles: List[Profile] = field(default_factory=list)


def detect_antigravity_binary() -> str:
    """Find the Antigravity desktop/IDE binary on the system."""
    for candidate in _binary_candidates():
        if candidate.is_file() and (IS_WINDOWS or os.access(candidate, os.X_OK)):
            return str(candidate)
    for name in ("antigravity", "antigravity-app", "Antigravity", "Antigravity.exe"):
        found = shutil.which(name)
        if found:
            return found
    registry_path = _windows_app_path("Antigravity.exe")
    if registry_path:
        return registry_path
    return ""


def detect_agy_binary() -> str:
    """Find the agy CLI binary on the system."""
    for name in ("agy", "agy.exe"):
        found = shutil.which(name)
        if found:
            return found
    local_bin = Path.home() / ".local" / "bin" / ("agy.exe" if IS_WINDOWS else "agy")
    if local_bin.is_file() and (IS_WINDOWS or os.access(local_bin, os.X_OK)):
        return str(local_bin)
    if IS_WINDOWS:
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            for candidate in (
                Path(local_app) / "agy" / "bin" / "agy.exe",
                Path(local_app) / "Google" / "Antigravity" / "agy.exe",
            ):
                if candidate.is_file():
                    return str(candidate)
        registry_path = _windows_app_path("agy.exe")
        if registry_path:
            return registry_path
    return ""


def _backup_corrupt_config(config_path: Path) -> None:
    """Keep an unreadable config for recovery instead of silently discarding it."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = config_path.with_name(f"config.json.corrupt-{stamp}")
    suffix = 1
    while backup.exists():
        backup = config_path.with_name(f"config.json.corrupt-{stamp}-{suffix}")
        suffix += 1
    try:
        config_path.replace(backup)
    except OSError:
        # A config we cannot move remains in place; returning defaults is safer
        # than overwriting it in this launch.
        pass


def load_config(root: Path = DEFAULT_PROFILES_ROOT) -> LauncherConfig:
    """Load launcher config from disk, or initialize defaults."""
    config_path = root / "config.json"
    if config_path.is_file():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("config root must be an object")
            profiles = [Profile(**p) for p in raw.get("profiles", [])]
            saved_binary = str(raw.get("binary_path", "") or "")
            saved_agy = str(raw.get("agy_path", "") or "")
            cfg = LauncherConfig(
                # Old/empty paths are repaired in memory on launch. save_config
                # persists the repair only when the user changes configuration.
                binary_path=saved_binary if _existing_executable(saved_binary) else detect_antigravity_binary(),
                agy_path=saved_agy if _existing_executable(saved_agy) else detect_agy_binary(),
                share_history=bool(raw.get("share_history", True)),
                preferred_browser=raw.get("preferred_browser", ""),
                profiles=profiles,
            )
            return cfg
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            _backup_corrupt_config(config_path)

    return LauncherConfig(
        binary_path=detect_antigravity_binary(),
        agy_path=detect_agy_binary(),
        profiles=[],
    )


def save_config(cfg: LauncherConfig, root: Path = DEFAULT_PROFILES_ROOT) -> None:
    """Persist launcher config to disk atomically."""
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.json"
    tmp_path = root / "config.json.tmp"
    payload = {
        "binary_path": cfg.binary_path,
        "agy_path": cfg.agy_path,
        "share_history": cfg.share_history,
        "preferred_browser": cfg.preferred_browser,
        "profiles": [asdict(p) for p in cfg.profiles],
    }
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp_path.replace(config_path)


def ensure_profile_count(
    cfg: LauncherConfig, count: int, root: Path = DEFAULT_PROFILES_ROOT
) -> LauncherConfig:
    """Ensure at least `count` profiles exist and create their isolated dirs."""
    if count < 1:
        raise ValueError("Profile count must be at least 1.")

    existing_by_id = {p.id: p for p in cfg.profiles}
    updated: List[Profile] = []
    for idx in range(1, count + 1):
        profile = existing_by_id.get(
            idx,
            Profile(
                id=idx,
                name=f"Profile {idx}",
                email_label="",
                hub_port=4400 + idx,
            ),
        )
        _create_profile_dirs(profile, root)
        link_user_folders(profile, root)
        updated.append(profile)

    # Keep any extra profiles above `count` if user had more previously
    for pid, profile in sorted(existing_by_id.items()):
        if pid > count:
            _create_profile_dirs(profile, root)
            link_user_folders(profile, root)
            updated.append(profile)

    cfg.profiles = updated
    save_config(cfg, root)
    return cfg


def _create_profile_dirs(profile: Profile, root: Path) -> None:
    home = profile.home_dir(root)
    (home / ".config" / "antigravity").mkdir(parents=True, exist_ok=True)
    (home / ".local" / "share").mkdir(parents=True, exist_ok=True)
    (home / ".cache").mkdir(parents=True, exist_ok=True)
    (home / ".gemini" / "antigravity").mkdir(parents=True, exist_ok=True)
    (home / ".gemini" / "config").mkdir(parents=True, exist_ok=True)
    profile.user_data_dir(root).mkdir(parents=True, exist_ok=True)


def link_user_folders(
    profile: Profile,
    root: Path = DEFAULT_PROFILES_ROOT,
    real_home: Optional[Path] = None,
) -> None:
    """Expose non-hidden top-level real-home entries inside an isolated HOME.

    Existing profile entries are deliberately left untouched so profile settings,
    login data, and user-created files remain isolated.
    """
    prof_home = profile.home_dir(root)
    prof_home.mkdir(parents=True, exist_ok=True)

    # Existing profiles retain the original home via this link.  Prefer it over
    # Path.home() so a profile copied between machines or launched from a
    # different environment keeps exposing the same real files.
    existing_real_home = prof_home / "RealHome"
    src_home = real_home
    if existing_real_home.is_symlink():
        try:
            resolved_home = existing_real_home.resolve(strict=True)
            if resolved_home.is_dir():
                src_home = resolved_home
        except OSError:
            pass
    if src_home is None:
        src_home = Path.home()

    # Avoid self-referential linking in unusual setups
    try:
        if src_home.resolve() == prof_home.resolve():
            return
    except OSError:
        return

    try:
        entries = list(src_home.iterdir())
    except OSError:
        return

    for target in entries:
        # Hidden entries include app settings and credentials; they must remain
        # profile-local.  Do not replace any existing profile entry on a clash.
        if target.name.startswith("."):
            continue
        link_path = prof_home / target.name
        if link_path.exists() or link_path.is_symlink():
            continue
        try:
            link_path.symlink_to(target)
        except OSError:
            if IS_WINDOWS and target.is_dir() and _create_windows_junction(link_path, target):
                continue
            warnings.warn(
                f"Could not link {target.name} into this profile; that real folder will not appear in this profile. "
                "Fix: enable Windows Developer Mode or allow directory junctions, then run Create / Sync Profiles again.",
                RuntimeWarning,
                stacklevel=2,
            )

    # Also provide a direct shortcut to the real home directory
    computer_link = prof_home / "RealHome"
    if not computer_link.exists() and not computer_link.is_symlink():
        try:
            computer_link.symlink_to(src_home)
        except OSError:
            if not (IS_WINDOWS and _create_windows_junction(computer_link, src_home)):
                warnings.warn(
                    "Could not create the profile RealHome link; enable Developer Mode or use an account allowed to create junctions.",
                    RuntimeWarning,
                    stacklevel=2,
                )


def _create_windows_junction(link_path: Path, target: Path) -> bool:
    """Create a directory junction when ordinary Windows symlinks are denied."""
    if not IS_WINDOWS or link_path.exists() or link_path.is_symlink() or not target.is_dir():
        return False
    try:
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return result.returncode == 0 and link_path.exists()
    except OSError:
        return False


def _paths_refer_to_same_directory(path: Path, target: Path) -> bool:
    """Return True for symlink/junction aliases without following file links."""
    try:
        if os.path.samefile(path, target):
            return True
    except OSError:
        pass
    try:
        return path.resolve() == target.resolve()
    except OSError:
        return False


def shared_dir(root: Path = DEFAULT_PROFILES_ROOT) -> Path:
    """Return root directory for chat history & projects shared across profiles."""
    return root / "shared"


@contextmanager
def history_sync_lock(root: Path = DEFAULT_PROFILES_ROOT, timeout_seconds: float = 60.0):
    """Serialize profile history syncs across threads and processes."""
    lock_path = shared_dir(root) / ".history-sync.lock"
    key = str(lock_path.resolve())
    with _HISTORY_LOCKS_GUARD:
        thread_lock = _HISTORY_THREAD_LOCKS.setdefault(key, threading.Lock())
    deadline = time.monotonic() + timeout_seconds
    remaining = max(0.0, deadline - time.monotonic())
    if not thread_lock.acquire(timeout=remaining):
        raise TimeoutError("Shared history is busy in another launcher; try again in a moment.")

    lock_file = None
    os_lock_acquired = False
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.touch(exist_ok=True)
        lock_file = lock_path.open("r+b")
        if lock_file.seek(0, os.SEEK_END) == 0:
            lock_file.write(b"\0")
            lock_file.flush()

        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                os_lock_acquired = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK, None):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        "Shared history is busy in another launcher; close the other launcher and retry."
                    ) from exc
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        yield
    finally:
        if lock_file is not None:
            if os_lock_acquired:
                try:
                    if os.name == "nt":
                        import msvcrt

                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            lock_file.close()
        thread_lock.release()


def _merge_dir_into(src: Path, dst: Path) -> None:
    """Move non-conflicting entries from src directory into dst directory."""
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if not target.exists() and not target.is_symlink():
            shutil.move(str(item), str(target))
        elif item.is_dir() and target.is_dir() and not item.is_symlink():
            _merge_dir_into(item, target)
            try:
                item.rmdir()
            except OSError:
                pass
        else:
            try:
                if item.is_file() or item.is_symlink():
                    # Keep newer file in dst
                    if (
                        item.is_file()
                        and target.is_file()
                        and item.stat().st_mtime > target.stat().st_mtime
                    ):
                        shutil.copy2(item, target)
                    item.unlink()
            except OSError:
                pass


def ensure_shared_history(
    profile: Profile,
    root: Path = DEFAULT_PROFILES_ROOT,
    _lock_held: bool = False,
) -> None:
    """Symlink conversations, brain, annotations, and projects to root/shared."""
    if not _lock_held:
        with history_sync_lock(root):
            return ensure_shared_history(profile, root, _lock_held=True)
    _create_profile_dirs(profile, root)
    sroot = shared_dir(root)
    home = profile.home_dir(root)

    mappings = [
        (home / ".gemini" / "antigravity" / "conversations", sroot / "antigravity" / "conversations"),
        (home / ".gemini" / "antigravity" / "brain", sroot / "antigravity" / "brain"),
        (home / ".gemini" / "antigravity" / "annotations", sroot / "antigravity" / "annotations"),
        (home / ".gemini" / "antigravity-cli" / "conversations", sroot / "antigravity" / "conversations"),
        (home / ".gemini" / "antigravity-cli" / "brain", sroot / "antigravity" / "brain"),
        (home / ".gemini" / "antigravity-cli" / "annotations", sroot / "antigravity" / "annotations"),
        (home / ".gemini" / "config" / "projects", sroot / "config" / "projects"),
    ]

    for local_path, shared_path in mappings:
        shared_path.mkdir(parents=True, exist_ok=True)
        local_path.parent.mkdir(parents=True, exist_ok=True)

        # Windows directory junctions are not reported as symlinks by older
        # Python versions. Check aliases before merging to keep reruns safe.
        if local_path.exists() and _paths_refer_to_same_directory(local_path, shared_path):
            continue

        if local_path.is_symlink():
            try:
                if local_path.resolve() == shared_path.resolve():
                    continue
            except OSError:
                pass
            local_path.unlink()
        elif local_path.exists():
            if local_path.is_dir():
                _merge_dir_into(local_path, shared_path)
                shutil.rmtree(local_path, ignore_errors=True)
            else:
                local_path.unlink()

        try:
            local_path.symlink_to(shared_path)
        except OSError:
            # Windows without Developer Mode / admin rights may disallow symlinks
            if IS_WINDOWS and _create_windows_junction(local_path, shared_path):
                continue
            if not local_path.exists():
                warnings.warn(
                    f"Could not link shared history at {local_path}; using a copy that will not live-sync. "
                    "Fix: enable Windows Developer Mode or allow directory junctions, then re-run the launcher.",
                    RuntimeWarning,
                    stacklevel=2,
                )
                shutil.copytree(shared_path, local_path, dirs_exist_ok=True)


def merge_summary_db(
    src_db: Path,
    dst_db: Path,
    target_app_data_dir: Optional[str] = None,
) -> None:
    """Merge conversation_summaries rows from src_db into dst_db, keeping newer rows."""
    if not src_db.is_file():
        return
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src_con = None
    dst_con = None
    try:
        src_con = sqlite3.connect(str(src_db), timeout=SQLITE_BUSY_TIMEOUT_SECONDS)
        src_con.execute(f"PRAGMA busy_timeout = {int(SQLITE_BUSY_TIMEOUT_SECONDS * 1000)}")

        # SQLite's backup API sees committed WAL pages consistently. Copying a
        # live .db file directly can omit rows that are still in its -wal file.
        if not dst_db.is_file():
            dst_con = sqlite3.connect(str(dst_db), timeout=SQLITE_BUSY_TIMEOUT_SECONDS)
            dst_con.execute(f"PRAGMA busy_timeout = {int(SQLITE_BUSY_TIMEOUT_SECONDS * 1000)}")
            src_con.backup(dst_con, sleep=0.1)
            if target_app_data_dir:
                cols = {
                    r[1]
                    for r in dst_con.execute("PRAGMA table_info(conversation_summaries)").fetchall()
                }
                if "app_data_dir" in cols:
                    dst_con.execute(
                        "UPDATE conversation_summaries SET app_data_dir = ?",
                        (target_app_data_dir,),
                    )
                    dst_con.commit()
            return

        dst_con = sqlite3.connect(str(dst_db), timeout=SQLITE_BUSY_TIMEOUT_SECONDS)
        dst_con.execute(f"PRAGMA busy_timeout = {int(SQLITE_BUSY_TIMEOUT_SECONDS * 1000)}")

        src_tables = {
            r[0]
            for r in src_con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        dst_tables = {
            r[0]
            for r in dst_con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "conversation_summaries" not in src_tables or "conversation_summaries" not in dst_tables:
            return

        src_cols = [
            r[1] for r in src_con.execute("PRAGMA table_info(conversation_summaries)").fetchall()
        ]
        dst_cols = [
            r[1] for r in dst_con.execute("PRAGMA table_info(conversation_summaries)").fetchall()
        ]
        common_cols = [c for c in src_cols if c in dst_cols]
        if "conversation_id" not in common_cols or "last_modified_time" not in common_cols:
            return

        col_list = ", ".join(f"`{c}`" for c in common_cols)
        placeholders = ", ".join("?" for _ in common_cols)
        cid_idx = common_cols.index("conversation_id")
        mod_idx = common_cols.index("last_modified_time")
        title_idx = common_cols.index("title") if "title" in common_cols else -1
        app_idx = common_cols.index("app_data_dir") if "app_data_dir" in common_cols else -1

        if title_idx >= 0:
            existing = {
                r[0]: (r[1], r[2])
                for r in dst_con.execute(
                    "SELECT conversation_id, last_modified_time, title FROM conversation_summaries"
                ).fetchall()
            }
        else:
            existing = {
                r[0]: (r[1], "")
                for r in dst_con.execute(
                    "SELECT conversation_id, last_modified_time FROM conversation_summaries"
                ).fetchall()
            }

        to_upsert = []
        for row in src_con.execute(f"SELECT {col_list} FROM conversation_summaries").fetchall():
            cid = row[cid_idx]
            mod_time = row[mod_idx]
            src_title = row[title_idx] if title_idx >= 0 else ""

            should_replace = False
            if cid not in existing:
                should_replace = True
            else:
                dst_mod_time, dst_title = existing[cid]
                if str(mod_time) > str(dst_mod_time):
                    # Keep non-empty title if incoming row has a blank title for the same chat
                    if dst_title and not src_title and title_idx >= 0:
                        row_list = list(row)
                        row_list[title_idx] = dst_title
                        row = tuple(row_list)
                    should_replace = True
                elif not dst_title and src_title:
                    # Repair missing title even when last_modified_time matches
                    should_replace = True

            if should_replace:
                if target_app_data_dir and app_idx >= 0:
                    row_list = list(row)
                    row_list[app_idx] = target_app_data_dir
                    to_upsert.append(tuple(row_list))
                else:
                    to_upsert.append(row)

        if to_upsert:
            dst_con.executemany(
                f"INSERT OR REPLACE INTO conversation_summaries ({col_list}) VALUES ({placeholders})",
                to_upsert,
            )
            dst_con.commit()
    finally:
        if src_con is not None:
            src_con.close()
        if dst_con is not None:
            dst_con.close()


def _count_summary_quality(db_path: Path) -> tuple[int, int]:
    """Return (non_empty_title_count, total_row_count) for a summary DB."""
    if not db_path.is_file():
        return (0, 0)
    con = None
    try:
        con = sqlite3.connect(str(db_path), timeout=SQLITE_BUSY_TIMEOUT_SECONDS)
        con.execute(f"PRAGMA busy_timeout = {int(SQLITE_BUSY_TIMEOUT_SECONDS * 1000)}")
        tables = {
            r[0]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "conversation_summaries" not in tables:
            return (0, 0)
        cols = {
            row[1]
            for row in con.execute("PRAGMA table_info(conversation_summaries)").fetchall()
        }
        if not {"title", "conversation_id"}.issubset(cols):
            return (0, 0)
        total, titled = con.execute(
            "SELECT COUNT(*), SUM(CASE WHEN title != '' THEN 1 ELSE 0 END) "
            "FROM conversation_summaries"
        ).fetchone()
        return (int(titled or 0), int(total or 0))
    finally:
        if con is not None:
            con.close()


def _copy_file_atomic(src: Path, dst: Path) -> None:
    """Atomically copy src to dst via a temporary sibling file."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    shutil.copy2(src, tmp)
    tmp.replace(dst)


def sync_profile_summary_db(
    profile: Profile,
    root: Path = DEFAULT_PROFILES_ROOT,
    push: bool = True,
    pull: bool = True,
    _lock_held: bool = False,
) -> None:
    """Safely sync conversation_summaries.db and per-surface proto caches with shared store."""
    if not _lock_held:
        with history_sync_lock(root):
            return sync_profile_summary_db(profile, root, push, pull, _lock_held=True)
    shared_root = shared_dir(root) / "antigravity"
    shared_db = shared_root / "conversation_summaries.db"
    # Keep Desktop (antigravity) and Web Hub (antigravity-cli) proto caches separate
    # because different runtime versions use incompatible raw proto layouts.
    targets = (
        (
            "antigravity",
            profile.home_dir(root) / ".gemini" / "antigravity",
            shared_dir(root) / "antigravity" / "agyhub_summaries_proto.pb",
        ),
        (
            "antigravity-cli",
            profile.home_dir(root) / ".gemini" / "antigravity-cli",
            shared_dir(root) / "antigravity-cli" / "agyhub_summaries_proto.pb",
        ),
    )
    if push:
        for _app_dir, base_dir, shared_pb in targets:
            profile_db = base_dir / "conversation_summaries.db"
            profile_pb = base_dir / "agyhub_summaries_proto.pb"
            if profile_db.is_file():
                merge_summary_db(profile_db, shared_db)
            if profile_pb.is_file():
                try:
                    p_titled, p_total = _count_summary_quality(profile_db)
                    s_titled, s_total = _count_summary_quality(shared_db)
                    has_blank_titles = p_total > 0 and p_titled < p_total
                    should_push_pb = (
                        not has_blank_titles
                        and (
                            not shared_pb.is_file()
                            or (
                                (p_titled, p_total) >= (s_titled, s_total)
                                and (
                                    (p_titled, p_total) > (s_titled, s_total)
                                    or profile_pb.stat().st_mtime > shared_pb.stat().st_mtime
                                )
                            )
                        )
                    )
                    if should_push_pb:
                        _copy_file_atomic(profile_pb, shared_pb)
                except OSError:
                    pass
    if pull and shared_db.is_file():
        for app_dir, base_dir, shared_pb in targets:
            profile_db = base_dir / "conversation_summaries.db"
            profile_pb = base_dir / "agyhub_summaries_proto.pb"
            merge_summary_db(shared_db, profile_db, target_app_data_dir=app_dir)
            if shared_pb.is_file():
                try:
                    _copy_file_atomic(shared_pb, profile_pb)
                except OSError:
                    pass


def sync_all_profiles_history(
    cfg: LauncherConfig,
    root: Path = DEFAULT_PROFILES_ROOT,
    running_ids: Optional[set[int]] = None,
) -> int:
    """Link shared dirs and sync summary DBs for all stopped profiles."""
    if not cfg.share_history:
        return 0
    active = running_ids or set()
    synced = 0
    with history_sync_lock(root):
        for profile in cfg.profiles:
            ensure_shared_history(profile, root, _lock_held=True)
            if profile.id not in active:
                sync_profile_summary_db(profile, root, push=True, pull=False, _lock_held=True)
        for profile in cfg.profiles:
            if profile.id not in active:
                sync_profile_summary_db(profile, root, push=False, pull=True, _lock_held=True)
                synced += 1
    return synced


def _restore_host_env_snippet() -> str:
    return (
        'if [ -n "${AGY_ORIG_HOME:-}" ]; then export HOME="$AGY_ORIG_HOME"; fi\n'
        'if [ -n "${AGY_ORIG_DBUS_SESSION_BUS_ADDRESS:-}" ]; then '
        'export DBUS_SESSION_BUS_ADDRESS="$AGY_ORIG_DBUS_SESSION_BUS_ADDRESS"; '
        'else unset DBUS_SESSION_BUS_ADDRESS; fi\n'
        'if [ -n "${AGY_ORIG_GNOME_KEYRING_CONTROL:-}" ]; then '
        'export GNOME_KEYRING_CONTROL="$AGY_ORIG_GNOME_KEYRING_CONTROL"; '
        'else unset GNOME_KEYRING_CONTROL; fi\n'
        'if [ -n "${AGY_ORIG_XDG_CONFIG_HOME:-}" ]; then '
        'export XDG_CONFIG_HOME="$AGY_ORIG_XDG_CONFIG_HOME"; '
        'else unset XDG_CONFIG_HOME; fi\n'
        'if [ -n "${AGY_ORIG_XDG_DATA_HOME:-}" ]; then '
        'export XDG_DATA_HOME="$AGY_ORIG_XDG_DATA_HOME"; '
        'else unset XDG_DATA_HOME; fi\n'
        'if [ -n "${AGY_ORIG_XDG_CACHE_HOME:-}" ]; then '
        'export XDG_CACHE_HOME="$AGY_ORIG_XDG_CACHE_HOME"; '
        'else unset XDG_CACHE_HOME; fi\n'
        'if [ -n "${AGY_ORIG_PATH:-}" ]; then export PATH="$AGY_ORIG_PATH"; fi\n'
    )


def ensure_browser_shims(
    root: Path = DEFAULT_PROFILES_ROOT,
    preferred_browser: str = "",
) -> Path:
    """Create Linux xdg-open and gio shims that open login URLs in the host browser."""
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    if IS_WINDOWS or IS_MACOS:
        return bin_dir

    restore = _restore_host_env_snippet()
    real_xdg_open = shutil.which("xdg-open") or "/usr/bin/xdg-open"
    real_gio = shutil.which("gio") or "/usr/bin/gio"

    browser_bin = ""
    if preferred_browser:
        browser_bin = shutil.which(preferred_browser) or (
            preferred_browser if Path(preferred_browser).is_file() else ""
        )

    open_in_browser = ""
    gio_open_in_browser = ""
    if browser_bin:
        open_in_browser = (
            f'if [ -x "{browser_bin}" ]; then\n'
            '  case "${1:-}" in\n'
            '    http://*|https://*)\n'
            f'      exec "{browser_bin}" "$@"\n'
            "      ;;\n"
            "  esac\n"
            "fi\n"
        )
        gio_open_in_browser = (
            '  target="${2:-}"\n'
            f'  if [ -x "{browser_bin}" ]; then\n'
            '    case "$target" in\n'
            '      http://*|https://*)\n'
            f'        exec "{browser_bin}" "${{@:2}}"\n'
            "        ;;\n"
            "    esac\n"
            "  fi\n"
        )

    xdg_shim = bin_dir / "xdg-open"
    xdg_shim.write_text(
        f"#!/usr/bin/env bash\nset -euo pipefail\n{restore}{open_in_browser}exec \"{real_xdg_open}\" \"$@\"\n",
        encoding="utf-8",
    )
    xdg_shim.chmod(0o755)

    gio_shim = bin_dir / "gio"
    gio_shim.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'if [ "${1:-}" = "open" ]; then\n'
        f"{restore}{gio_open_in_browser}"
        "fi\n"
        f'exec "{real_gio}" "$@"\n',
        encoding="utf-8",
    )
    gio_shim.chmod(0o755)
    return bin_dir


def _cleanup_stale_locks(user_data_dir: Path) -> None:
    """Remove stale Chromium singleton locks left by an unclean exit."""
    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        lock_path = user_data_dir / name
        if lock_path.is_symlink() or lock_path.exists():
            try:
                lock_path.unlink()
            except OSError:
                pass


def build_isolated_env(
    profile: Profile,
    base_env: Optional[Dict[str, str]] = None,
    root: Path = DEFAULT_PROFILES_ROOT,
) -> Dict[str, str]:
    """Build environment variables that isolate HOME and XDG paths per profile."""
    source_env = dict(base_env if base_env is not None else os.environ)
    env = dict(source_env)

    # Preserve real host env so browser-open shims (xdg-open / gio open) work
    orig_mapping = {
        "AGY_ORIG_HOME": "HOME",
        "AGY_ORIG_DBUS_SESSION_BUS_ADDRESS": "DBUS_SESSION_BUS_ADDRESS",
        "AGY_ORIG_GNOME_KEYRING_CONTROL": "GNOME_KEYRING_CONTROL",
        "AGY_ORIG_XDG_CONFIG_HOME": "XDG_CONFIG_HOME",
        "AGY_ORIG_XDG_DATA_HOME": "XDG_DATA_HOME",
        "AGY_ORIG_XDG_CACHE_HOME": "XDG_CACHE_HOME",
        "AGY_ORIG_PATH": "PATH",
    }
    for dest_key, src_key in orig_mapping.items():
        if src_key in source_env:
            env[dest_key] = source_env[src_key]
        else:
            env.pop(dest_key, None)

    home = profile.home_dir(root)
    env["HOME"] = str(home)
    if IS_WINDOWS:
        env["USERPROFILE"] = str(home)
        env["APPDATA"] = str(home / "AppData" / "Roaming")
        env["LOCALAPPDATA"] = str(home / "AppData" / "Local")
    else:
        env["XDG_CONFIG_HOME"] = str(home / ".config")
        env["XDG_DATA_HOME"] = str(home / ".local" / "share")
        env["XDG_CACHE_HOME"] = str(home / ".cache")

    shim_dir = root / "bin"
    orig_path = source_env.get("PATH", "")
    sep = os.pathsep
    # Strip shim_dir from saved PATH so shims never recurse into themselves
    cleaned_parts = [p for p in orig_path.split(sep) if p and p != str(shim_dir)]
    cleaned_orig_path = sep.join(cleaned_parts)
    if cleaned_orig_path:
        env["AGY_ORIG_PATH"] = cleaned_orig_path
    else:
        env.pop("AGY_ORIG_PATH", None)
    if not IS_WINDOWS:
        env["PATH"] = f"{shim_dir}{sep}{cleaned_orig_path}" if cleaned_orig_path else str(shim_dir)
        env["BROWSER"] = str(shim_dir / "xdg-open")

    # Prevent GTK/Electron UI thread stalls on AT-SPI inside isolated D-Bus sessions
    if IS_LINUX:
        env["NO_AT_BRIDGE"] = "1"
        env["GTK_A11Y"] = "none"

    # Prevent sharing host D-Bus / GNOME keyring across profiles
    env.pop("DBUS_SESSION_BUS_ADDRESS", None)
    env.pop("GNOME_KEYRING_CONTROL", None)
    return env


def _wrap_with_private_dbus(
    app_cmd: List[str],
    use_dbus_session: Optional[bool] = None,
) -> Optional[List[str]]:
    """Wrap command in a private D-Bus session + unlocked gnome-keyring on Linux."""
    if IS_WINDOWS or use_dbus_session is False:
        return None
    dbus_bin = shutil.which("dbus-run-session") if IS_LINUX or use_dbus_session is True else None
    if use_dbus_session is True and not dbus_bin:
        dbus_bin = "dbus-run-session"
    if not dbus_bin:
        return None
    unlock_and_exec = (
        'printf "\\n" | gnome-keyring-daemon --unlock --components=secrets '
        '>/dev/null 2>&1 || true; exec "$@"'
    )
    return [dbus_bin, "--", "sh", "-c", unlock_and_exec, "_", *app_cmd]


def build_desktop_command(
    binary_path: str,
    profile: Profile,
    root: Path = DEFAULT_PROFILES_ROOT,
    use_dbus_session: Optional[bool] = None,
) -> List[str]:
    """Build the command to launch an isolated Antigravity desktop/IDE instance."""
    if not binary_path:
        raise ValueError("Antigravity binary path is not configured.")

    app_cmd = [binary_path]
    if IS_LINUX:
        if not linux_sandbox_available(binary_path):
            # Only use this compatibility fallback after checking the packaged
            # setuid helper. The installer attempts to repair it first.
            app_cmd.append("--no-sandbox")
        # Avoid GNOME Wayland ping freezes ("Is Not Responding") with isolated D-Bus sessions
        if os.environ.get("DISPLAY"):
            app_cmd.append("--ozone-platform=x11")
    app_cmd.extend([
        f"--user-data-dir={profile.user_data_dir(root)}",
        "--new-window",
    ])

    wrapped = _wrap_with_private_dbus(app_cmd, use_dbus_session=use_dbus_session)
    if wrapped is not None:
        return wrapped

    if IS_LINUX:
        # Keep Chromium's sandbox enabled. Basic storage is only the fallback
        # when a private keyring/D-Bus session is unavailable.
        return [binary_path, "--password-store=basic", *app_cmd[1:]]
    return [binary_path, f"--user-data-dir={profile.user_data_dir(root)}", "--new-window"]


def linux_sandbox_available(binary_path: str) -> bool:
    """Check Chromium's setuid sandbox helper without changing its permissions."""
    if not IS_LINUX:
        return True
    helper = Path(binary_path).parent / "chrome-sandbox"
    try:
        info = helper.stat()
    except OSError:
        return False
    return info.st_uid == 0 and bool(info.st_mode & stat.S_ISUID) and os.access(helper, os.X_OK)


def build_hub_command(
    agy_path: str,
    profile: Profile,
    use_dbus_session: Optional[bool] = None,
) -> List[str]:
    """Build the command to launch a lightweight isolated agy Web Hub instance."""
    if not agy_path:
        raise ValueError("agy CLI binary path is not configured.")
    app_cmd = [
        agy_path,
        "--hub",
        "--hub-port",
        str(profile.hub_port),
    ]
    wrapped = _wrap_with_private_dbus(app_cmd, use_dbus_session=use_dbus_session)
    if wrapped is not None:
        return wrapped
    return app_cmd


def list_shared_conversation_ids(root: Path = DEFAULT_PROFILES_ROOT) -> List[str]:
    """Return sorted UUID stems for all shared conversation DBs."""
    conv_dir = shared_dir(root) / "antigravity" / "conversations"
    if not conv_dir.is_dir():
        return []
    return sorted(p.stem for p in conv_dir.glob("*.db") if p.is_file())


def _find_desktop_ls_endpoint(profile: Profile, root: Path = DEFAULT_PROFILES_ROOT) -> Optional[tuple[int, str]]:
    """Read (https_port, csrf_token) for a profile's running Desktop language_server."""
    log_path = profile.user_data_dir(root) / "logs" / "language_server.log"
    if not log_path.is_file():
        return None
    try:
        text = log_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    pid_matches = re.findall(r"Starting language server process with pid (\d+)", text)
    port_matches = re.findall(r"listening on random port at (\d+) for HTTPS", text)
    if not pid_matches or not port_matches:
        return None
    ls_pid = pid_matches[-1]
    port = int(port_matches[-1])

    csrf_token = ""
    cmdline_path = Path(f"/proc/{ls_pid}/cmdline")
    if cmdline_path.is_file():
        try:
            args = cmdline_path.read_text(encoding="utf-8", errors="ignore").split("\0")
            for idx, arg in enumerate(args):
                if arg == "--csrf_token" and idx + 1 < len(args):
                    csrf_token = args[idx + 1]
                    break
        except OSError:
            return None
    if not csrf_token:
        return None
    return (port, csrf_token)


def warm_desktop_trajectories(
    profile: Profile,
    root: Path = DEFAULT_PROFILES_ROOT,
    wait_seconds: float = 15.0,
) -> int:
    """Ask a running Desktop App language_server to load all shared conversations into memory."""
    cids = list_shared_conversation_ids(root)
    if not cids:
        return 0

    deadline = time.time() + max(wait_seconds, 0.0)
    endpoint: Optional[tuple[int, str]] = None
    while True:
        endpoint = _find_desktop_ls_endpoint(profile, root)
        if endpoint is not None:
            break
        if time.time() >= deadline:
            return 0
        time.sleep(0.5)

    port, csrf_token = endpoint
    ctx = ssl._create_unverified_context()
    url = f"https://127.0.0.1:{port}/exa.language_server_pb.LanguageServerService/GetCascadeTrajectory"
    loaded = 0
    for cid in cids:
        req = urllib.request.Request(
            url,
            data=json.dumps({"cascadeId": cid}).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-codeium-csrf-token": csrf_token},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=4) as resp:
                resp.read()
                loaded += 1
        except Exception:
            continue
    return loaded


def parse_hub_url(text: str) -> Optional[str]:
    """Extract the tokenized localhost URL printed by `agy --hub`."""
    match = re.search(r"(https?://(?:localhost|127\.0\.0\.1):\d+/#t=[A-Za-z0-9_-]+)", text)
    if match:
        return match.group(1)
    return None


def _hub_port_available(port: int) -> bool:
    """Return whether an IPv4 loopback port can be bound right now."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def choose_hub_port(profile: Profile) -> int:
    """Keep the preferred port when possible, otherwise select a free high port."""
    preferred = profile.hub_port if 1024 <= profile.hub_port <= 65535 else 4400 + profile.id
    for port in range(preferred, 65536):
        if _hub_port_available(port):
            return port
    for port in range(10240, preferred):
        if _hub_port_available(port):
            return port
    raise RuntimeError("No free localhost TCP port is available for Web Hub.")


def redact_sensitive_text(text: str) -> str:
    """Remove localhost hub tokens and common credentials before showing logs."""
    text = re.sub(r"(#t=)[A-Za-z0-9_-]+", r"\1[REDACTED]", text)
    text = re.sub(
        r"(?i)\b(token|access_token|refresh_token|authorization|password)\s*([=:])\s*[^\s\"']+",
        r"\1\2[REDACTED]",
        text,
    )
    text = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED_EMAIL]", text)
    return text


def hub_failure_details(profile: Profile, root: Path = DEFAULT_PROFILES_ROOT, limit: int = 6000) -> str:
    """Return a bounded, redacted tail of a profile's Web Hub log."""
    log_path = profile.profile_dir(root) / "hub.log"
    try:
        contents = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return redact_sensitive_text(contents[-limit:]).strip()


class ProcessManager:
    """Tracks running Antigravity processes per profile ID."""

    def __init__(self, root: Path = DEFAULT_PROFILES_ROOT) -> None:
        self.root = root
        self._procs: Dict[int, subprocess.Popen] = {}
        self._profiles: Dict[int, Profile] = {}
        self._share_flags: Dict[int, bool] = {}
        self._modes: Dict[int, str] = {}
        self._hub_urls: Dict[int, str] = {}

    def get_mode(self, profile_id: int) -> Optional[str]:
        if not self.is_running(profile_id):
            return None
        return self._modes.get(profile_id)

    def get_hub_url(self, profile: Profile) -> Optional[str]:
        """Return the tokenized Web Hub URL captured from its process output."""
        if self._hub_urls.get(profile.id):
            return self._hub_urls[profile.id]
        # hub.log is intentionally redacted; never reconstruct a URL from it.
        return None

    def _capture_process_output(self, profile: Profile, proc: subprocess.Popen, mode: str) -> None:
        """Persist redacted diagnostics without losing the in-memory hub URL."""
        log_path = profile.profile_dir(self.root) / f"{mode}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)

        def _copy() -> None:
            stream = proc.stdout
            if stream is None:
                return
            try:
                with open(log_path, "a", encoding="utf-8") as log_file:
                    for line in iter(stream.readline, ""):
                        if mode == "hub":
                            url = parse_hub_url(line)
                            if url:
                                self._hub_urls[profile.id] = url
                        log_file.write(redact_sensitive_text(line))
                        log_file.flush()
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        threading.Thread(target=_copy, daemon=True, name=f"antigravity-{mode}-log-{profile.id}").start()
        log_path = profile.profile_dir(self.root) / "hub.log"
        if not log_path.is_file():
            return None
        try:
            return parse_hub_url(log_path.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            return None

    def is_running(self, profile_id: int) -> bool:
        proc = self._procs.get(profile_id)
        if proc is None:
            return False
        if proc.poll() is not None:
            del self._procs[profile_id]
            self._modes.pop(profile_id, None)
            self._hub_urls.pop(profile_id, None)
            prof = self._profiles.pop(profile_id, None)
            if prof is not None and self._share_flags.pop(profile_id, False):
                sync_profile_summary_db(prof, self.root, push=True, pull=False)
            return False
        return True

    def running_ids(self) -> set[int]:
        return {pid for pid in list(self._procs.keys()) if self.is_running(pid)}

    def get_pid(self, profile_id: int) -> Optional[int]:
        if not self.is_running(profile_id):
            return None
        return self._procs[profile_id].pid

    def launch_desktop(self, cfg: LauncherConfig, profile: Profile) -> int:
        if self.is_running(profile.id):
            return self._procs[profile.id].pid

        _create_profile_dirs(profile, self.root)
        link_user_folders(profile, self.root)
        if cfg.share_history:
            ensure_shared_history(profile, self.root)
            sync_profile_summary_db(profile, self.root, push=True, pull=True)
        ensure_browser_shims(self.root, preferred_browser=cfg.preferred_browser)
        _cleanup_stale_locks(profile.user_data_dir(self.root))
        cmd = build_desktop_command(cfg.binary_path, profile, self.root)
        if IS_LINUX and "--no-sandbox" in cmd:
            warning_log = profile.profile_dir(self.root) / "desktop.log"
            warning_log.parent.mkdir(parents=True, exist_ok=True)
            warning_log.write_text(
                "WARNING: chrome-sandbox is unavailable or incorrectly permissioned; "
                "launching with --no-sandbox compatibility fallback. Re-run install.sh to repair it.\n",
                encoding="utf-8",
            )
        env = build_isolated_env(profile, root=self.root)
        popen_kwargs: Dict[str, object] = {
            "env": env,
            "cwd": str(Path(cfg.binary_path).parent),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "bufsize": 1,
        }
        if IS_WINDOWS:
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
        self._procs[profile.id] = proc
        self._profiles[profile.id] = profile
        self._share_flags[profile.id] = cfg.share_history
        self._modes[profile.id] = "desktop"
        self._capture_process_output(profile, proc, "desktop")
        if cfg.share_history and IS_LINUX:
            def _warm_later() -> None:
                # Wait briefly so the new language_server writes its fresh port/pid to log
                time.sleep(2.5)
                if self.is_running(profile.id):
                    warm_desktop_trajectories(profile, self.root, wait_seconds=12.0)

            threading.Thread(target=_warm_later, daemon=True).start()
        return proc.pid

    def launch_hub(self, cfg: LauncherConfig, profile: Profile) -> int:
        if self.is_running(profile.id):
            return self._procs[profile.id].pid

        if not cfg.agy_path or not Path(cfg.agy_path).is_file():
            raise ValueError(
                "Antigravity CLI ('agy') was not found on this system. "
                "Install the 'agy' CLI to use Web Hub, or click 'Launch App' for Desktop mode."
            )

        selected_port = choose_hub_port(profile)
        if selected_port != profile.hub_port:
            profile.hub_port = selected_port
            save_config(cfg, self.root)

        _create_profile_dirs(profile, self.root)
        link_user_folders(profile, self.root)
        if cfg.share_history:
            ensure_shared_history(profile, self.root)
            sync_profile_summary_db(profile, self.root, push=True, pull=True)
        ensure_browser_shims(self.root, preferred_browser=cfg.preferred_browser)
        cmd = build_hub_command(cfg.agy_path, profile)
        env = build_isolated_env(profile, root=self.root)
        # Some agy distributions are Python entry points. This makes their URL
        # announcement visible promptly on Windows as well as POSIX platforms.
        env.setdefault("PYTHONUNBUFFERED", "1")
        log_path = profile.profile_dir(self.root) / "hub.log"
        log_path.write_text("", encoding="utf-8")
        popen_kwargs: Dict[str, object] = {
            "env": env,
            "cwd": str(Path.home()),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "bufsize": 1,
        }
        if IS_WINDOWS:
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
        self._procs[profile.id] = proc
        self._profiles[profile.id] = profile
        self._share_flags[profile.id] = cfg.share_history
        self._modes[profile.id] = "hub"
        self._capture_process_output(profile, proc, "hub")
        return proc.pid

    def stop(self, profile_id: int) -> bool:
        proc = self._procs.get(profile_id)
        prof = self._profiles.pop(profile_id, None)
        should_sync = self._share_flags.pop(profile_id, False)
        self._modes.pop(profile_id, None)
        self._hub_urls.pop(profile_id, None)
        if proc is None or proc.poll() is not None:
            self._procs.pop(profile_id, None)
            if prof is not None and should_sync:
                sync_profile_summary_db(prof, self.root, push=True, pull=False)
            return False
        try:
            if IS_WINDOWS:
                # Electron/agy spawn children; terminate the complete tree even
                # when the launcher itself is closing after a crash.
                subprocess.run(
                    ["taskkill", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
            else:
                # Signal direct child (antigravity) first so Electron flushes session cleanly
                children_file = Path(f"/proc/{proc.pid}/task/{proc.pid}/children")
                if children_file.is_file():
                    for cpid_str in children_file.read_text(encoding="utf-8").split():
                        try:
                            cpid = int(cpid_str)
                            comm_path = Path(f"/proc/{cpid}/comm")
                            comm = comm_path.read_text(encoding="utf-8").strip() if comm_path.is_file() else ""
                            if "dbus-daemon" not in comm:
                                os.kill(cpid, signal.SIGTERM)
                        except (OSError, ValueError):
                            pass
                proc.terminate()
                proc.wait(timeout=5)
                # Clean up any leftover dbus-daemon / gnome-keyring-daemon in this process group
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except OSError:
                    pass
        except subprocess.TimeoutExpired:
            if not IS_WINDOWS:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except OSError:
                    proc.kill()
            try:
                proc.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                pass
        except OSError:
            pass
        self._procs.pop(profile_id, None)
        if prof is not None and should_sync:
            sync_profile_summary_db(prof, self.root, push=True, pull=False)
        return True

    def stop_all(self) -> int:
        stopped = 0
        for pid in list(self._procs.keys()):
            if self.stop(pid):
                stopped += 1
        return stopped

    def reset_profile_data(self, profile: Profile) -> None:
        """Clear saved login/session data for a profile (must be stopped first)."""
        if self.is_running(profile.id):
            raise RuntimeError("Stop the profile before resetting its data.")
        pdir = profile.profile_dir(self.root)
        real_home: Optional[Path] = None
        real_home_link = profile.home_dir(self.root) / "RealHome"
        if real_home_link.is_symlink():
            try:
                resolved_home = real_home_link.resolve(strict=True)
                if resolved_home.is_dir():
                    real_home = resolved_home
            except OSError:
                pass
        if pdir.exists():
            shutil.rmtree(pdir)
        _create_profile_dirs(profile, self.root)
        link_user_folders(profile, self.root, real_home=real_home)
