"""Shared helpers for the Linux and Mac SleepToggle builds.

Windows keeps its own Win32 UI in main.py. Linux and Mac share config,
logging, hotkey text, a small control window, and single-instance locking.
"""

import json
import os
import sys
import time

APP_NAME = "SleepToggle"
APP_TITLE = "SleepToggle"
APP_VERSION = "1.2.0"
DEFAULT_HOTKEY = "Ctrl+Alt+S"


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def config_dir():
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", APP_NAME)
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(xdg, APP_NAME)


CONFIG_DIR = config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "sleep-toggle.log")
LOCK_PATH = os.path.join(CONFIG_DIR, "sleeptoggle.lock")
STATE_PATH = os.path.join(CONFIG_DIR, "state.txt")


def log(text):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def default_config():
    return {
        "hotkey": DEFAULT_HOTKEY,
        "start_with_os": False,
        "last_state": False,
        "hide_windows": True,
    }


def load_config():
    cfg = default_config()
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        if isinstance(raw, dict):
            if isinstance(raw.get("hotkey"), str) and raw["hotkey"].strip():
                cfg["hotkey"] = raw["hotkey"].strip()
            cfg["start_with_os"] = bool(raw.get("start_with_os", raw.get("start_with_windows", False)))
            cfg["last_state"] = bool(raw.get("last_state", False))
            cfg["hide_windows"] = bool(raw.get("hide_windows", True))
    except FileNotFoundError:
        save_config(cfg)
    except (OSError, ValueError) as exc:
        log("config unreadable (%s), using defaults" % exc)
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(cfg, handle, indent=2)
            handle.write("\n")
        os.replace(tmp, CONFIG_PATH)
    except OSError as exc:
        log("config save failed: %s" % exc)


def write_state(blocked, detail=""):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(STATE_PATH, "w", encoding="utf-8") as handle:
            handle.write("blocked\n" if blocked else "allowed\n")
            if detail:
                handle.write(detail.rstrip() + "\n")
    except OSError:
        pass


def parse_hotkey(text):
    """'Ctrl+Alt+S' -> (frozenset of modifier names, key name)."""
    mods = set()
    key = ""
    for part in [p.strip() for p in text.split("+") if p.strip()]:
        low = part.lower()
        if low in ("ctrl", "control"):
            mods.add("ctrl")
        elif low == "alt":
            mods.add("alt")
        elif low == "shift":
            mods.add("shift")
        elif low in ("win", "super", "meta", "cmd", "command"):
            mods.add("super")
        elif key:
            raise ValueError("more than one key")
        else:
            key = part
    if not key:
        raise ValueError("no key")
    if not mods:
        raise ValueError("need a modifier")
    return frozenset(mods), key


def format_hotkey(mods, key):
    parts = []
    if "ctrl" in mods:
        parts.append("Ctrl")
    if "alt" in mods:
        parts.append("Alt")
    if "shift" in mods:
        parts.append("Shift")
    if "super" in mods:
        parts.append("Cmd" if sys.platform == "darwin" else "Super")
    parts.append(key.upper() if len(key) == 1 else key)
    return "+".join(parts)


def launch_command():
    if getattr(sys, "frozen", False):
        return [os.path.abspath(sys.executable)]
    return [sys.executable, os.path.abspath(sys.argv[0])]


class SingleInstance:
    """Exclusive lock file. A second start sees the lock and exits."""

    def __init__(self):
        self._fh = None

    def acquire(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        self._fh = open(LOCK_PATH, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._fh.close()
            self._fh = None
            return False
        self._fh.seek(0)
        self._fh.truncate()
        self._fh.write(str(os.getpid()))
        self._fh.flush()
        return True

    def release(self):
        if not self._fh:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self._fh.close()
        except OSError:
            pass
        self._fh = None
