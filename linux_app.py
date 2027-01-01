"""Linux SleepToggle: control window, hotkey, and idle-sleep inhibit.

Sleep is blocked with the strongest method the session allows, in order:
1. systemd-inhibit (idle, sleep, handle-lid-switch) when logind is running
2. the session D-Bus ScreenSaver / PowerManagement Inhibit calls
3. the X11 screensaver: blanking off, plus a periodic reset while blocked

This VM and some containers have no systemd, so method 3 is the one that
actually holds sleep here. A closed lid can be held only when logind accepts
handle-lid-switch. Wayland compositors generally refuse hiding other apps'
windows; on X11 the app hides top-level windows that appear while blocked.
"""

import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from ctypes import (
    CDLL, CFUNCTYPE, POINTER, Structure, byref, c_char_p, c_int, c_long,
    c_uint, c_ulong, c_void_p, cast,
)
from ctypes.util import find_library

from desktop_common import (
    APP_TITLE, APP_VERSION, CONFIG_DIR, CONFIG_PATH, DEFAULT_HOTKEY, LOG_PATH,
    STATE_PATH, SingleInstance, launch_command, load_config, log, parse_hotkey,
    resource_path, save_config, write_state,
)

IS_WAYLAND = bool(os.environ.get("WAYLAND_DISPLAY")) and not os.environ.get("DISPLAY")


def _run(cmd, timeout=8):
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    if proc.returncode != 0:
        text = (proc.stderr or proc.stdout or "").strip()
        return None, text or ("%s exit %d" % (cmd[0], proc.returncode))
    return proc.stdout, ""


class SleepInhibitor:
    def __init__(self):
        self.method = ""
        self.detail = ""
        self.lid = "not covered"
        self._proc = None
        self._cookie = None
        self._dbus_name = None
        self._pulse = None
        self._stop = threading.Event()
        self._saved_xset = None

    def engage(self):
        self.release()
        if self._try_systemd():
            return True
        if self._try_dbus():
            self._try_x11(keep_method=True)
            return True
        if self._try_x11():
            return True
        self.detail = self.detail or "no sleep-inhibit method worked"
        log("inhibit failed: %s" % self.detail)
        return False

    def release(self):
        self._stop.set()
        if self._pulse is not None:
            self._pulse.join(timeout=2)
            self._pulse = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._cookie is not None and self._dbus_name:
            self._dbus_uninhibit()
        self._cookie = None
        self._dbus_name = None
        if self._saved_xset is not None:
            timeout, cycle = self._saved_xset
            _run(["xset", "s", str(timeout), str(cycle)])
            self._saved_xset = None
        self.method = ""
        self.lid = "not covered"

    def evidence(self):
        lines = ["method=%s" % (self.method or "none"), "lid=%s" % self.lid]
        if self.detail:
            lines.append("detail=%s" % self.detail)
        out, _err = _run(["xset", "q"])
        if out:
            for line in out.splitlines():
                if "timeout:" in line or line.strip().startswith("Screen Saver"):
                    lines.append(line.strip())
        listed, err = _run(["systemd-inhibit", "--list"])
        if listed:
            lines.append(listed.strip())
        elif err:
            lines.append("systemd-inhibit: %s" % err)
        return "\n".join(lines)

    def _try_systemd(self):
        inhibit = _which("systemd-inhibit")
        if not inhibit:
            return False
        cmd = [
            inhibit, "--what=idle:sleep:handle-lid-switch",
            "--who=SleepToggle", "--why=Sleep blocked", "--mode=block",
            "sleep", "infinity",
        ]
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
            )
        except OSError as exc:
            self.detail = str(exc)
            return False
        time.sleep(0.3)
        if proc.poll() is not None:
            err = ""
            try:
                err = (proc.stderr.read() or b"").decode("utf-8", "replace").strip()
            except Exception:
                pass
            self.detail = err or "systemd-inhibit exited"
            log("systemd-inhibit unavailable: %s" % self.detail)
            return False
        self._proc = proc
        self.method = "systemd-inhibit"
        self.lid = "held"
        self.detail = "idle, sleep, and lid switch"
        log("inhibit via systemd-inhibit pid=%d" % proc.pid)
        return True

    def _try_dbus(self):
        for name, path, iface in (
            ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
             "org.freedesktop.ScreenSaver"),
            ("org.freedesktop.PowerManagement", "/org/freedesktop/PowerManagement/Inhibit",
             "org.freedesktop.PowerManagement.Inhibit"),
        ):
            cookie = self._dbus_inhibit(name, path, iface)
            if cookie is not None:
                self._cookie = cookie
                self._dbus_name = (name, path, iface)
                self.method = name
                self.detail = "D-Bus inhibit cookie %s" % cookie
                log("inhibit via %s cookie=%s" % (name, cookie))
                return True
        return False

    def _dbus_inhibit(self, name, path, iface):
        send = _which("dbus-send")
        if not send:
            return None
        out, err = _run([
            send, "--session", "--dest=" + name, "--type=method_call",
            "--print-reply", path, iface + ".Inhibit",
            "string:SleepToggle", "string:Sleep blocked",
        ])
        if out is None:
            log("dbus inhibit %s failed: %s" % (name, err))
            return None
        for token in out.replace("uint32", " ").split():
            if token.isdigit():
                return int(token)
        return None

    def _dbus_uninhibit(self):
        send = _which("dbus-send")
        if not send or self._cookie is None:
            return
        name, path, iface = self._dbus_name
        _run([
            send, "--session", "--dest=" + name, "--type=method_call",
            path, iface + ".UnInhibit", "uint32:%d" % self._cookie,
        ])

    def _try_x11(self, keep_method=False):
        if not os.environ.get("DISPLAY"):
            if not keep_method:
                self.detail = "no DISPLAY and no session inhibit service"
            return False
        query, err = _run(["xset", "q"])
        if query is None:
            if not keep_method:
                self.detail = err or "xset failed"
            return False
        timeout, cycle = 600, 600
        for line in query.splitlines():
            if "timeout:" in line and "cycle:" in line:
                parts = line.replace("timeout:", " ").replace("cycle:", " ").split()
                nums = [int(p) for p in parts if p.isdigit()]
                if len(nums) >= 2:
                    timeout, cycle = nums[0], nums[1]
        self._saved_xset = (timeout if timeout else 600, cycle if cycle else 600)
        out, err = _run(["xset", "s", "off"])
        if out is None:
            if not keep_method:
                self.detail = err or "xset s off failed"
            return False
        _run(["xset", "s", "noblank"])
        self._stop.clear()
        self._pulse = threading.Thread(target=self._pulse_loop, name="SleepTogglePulse", daemon=True)
        self._pulse.start()
        if not keep_method:
            self.method = "x11-screensaver"
            self.detail = "X11 blanking off; logind is not available on this session"
            self.lid = "not covered - no logind lid inhibitor"
        log("inhibit via X11 screensaver (previous timeout %s)" % timeout)
        return True

    def _pulse_loop(self):
        while not self._stop.wait(30):
            _run(["xset", "s", "reset"])
            saver = _which("xdg-screensaver")
            if saver:
                _run([saver, "reset"])


def _which(name):
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        path = os.path.join(folder, name)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


# --- X11 hotkey and window hiding ----------------------------------------
class XKeyEvent(Structure):
    _fields_ = [
        ("type", c_int),
        ("serial", c_ulong),
        ("send_event", c_int),
        ("display", c_void_p),
        ("window", c_ulong),
        ("root", c_ulong),
        ("subwindow", c_ulong),
        ("time", c_ulong),
        ("x", c_int),
        ("y", c_int),
        ("x_root", c_int),
        ("y_root", c_int),
        ("state", c_uint),
        ("keycode", c_uint),
        ("same_screen", c_int),
    ]


class XEvent(Structure):
    _fields_ = [("type", c_int), ("pad", c_long * 24)]


XK_S = 0x0073
ShiftMask = 1 << 0
LockMask = 1 << 1
ControlMask = 1 << 2
Mod1Mask = 1 << 3
Mod2Mask = 1 << 4
Mod4Mask = 1 << 6
KeyPress = 2
GrabModeAsync = 1
KeyPressMask = 1 << 0


class X11Hotkey:
    def __init__(self, combo, callback):
        self.combo = combo
        self.callback = callback
        self._thread = None
        self._stop = threading.Event()
        self.ok = False
        self.error = ""

    def start(self):
        if not os.environ.get("DISPLAY"):
            self.error = "no DISPLAY"
            return False
        lib = find_library("X11")
        if not lib:
            self.error = "libX11 not found"
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="SleepToggleHotkey", daemon=True)
        self._thread.start()
        for _ in range(20):
            if self.ok or self.error:
                break
            time.sleep(0.05)
        return self.ok

    def stop(self):
        self._stop.set()

    def _run(self):
        try:
            x11 = CDLL(find_library("X11"))
            x11.XOpenDisplay.restype = c_void_p
            x11.XOpenDisplay.argtypes = [c_char_p]
            x11.XDefaultRootWindow.restype = c_ulong
            x11.XDefaultRootWindow.argtypes = [c_void_p]
            x11.XStringToKeysym.restype = c_ulong
            x11.XStringToKeysym.argtypes = [c_char_p]
            x11.XKeysymToKeycode.restype = c_uint
            x11.XKeysymToKeycode.argtypes = [c_void_p, c_ulong]
            x11.XGrabKey.argtypes = [
                c_void_p, c_int, c_uint, c_ulong, c_int, c_int, c_int,
            ]
            x11.XSelectInput.argtypes = [c_void_p, c_ulong, c_long]
            x11.XPending.argtypes = [c_void_p]
            x11.XPending.restype = c_int
            x11.XNextEvent.argtypes = [c_void_p, POINTER(XEvent)]
            x11.XCloseDisplay.argtypes = [c_void_p]
            display = x11.XOpenDisplay(None)
            if not display:
                self.error = "XOpenDisplay failed"
                return
            root = x11.XDefaultRootWindow(display)
            mods, key = parse_hotkey(self.combo)
            keysym_name = key if len(key) > 1 else key.lower()
            keysym = x11.XStringToKeysym(keysym_name.encode("ascii"))
            if not keysym and len(key) == 1:
                keysym = x11.XStringToKeysym(key.upper().encode("ascii"))
            keycode = x11.XKeysymToKeycode(display, keysym)
            mask = 0
            if "shift" in mods:
                mask |= ShiftMask
            if "ctrl" in mods:
                mask |= ControlMask
            if "alt" in mods:
                mask |= Mod1Mask
            if "super" in mods:
                mask |= Mod4Mask
            extras = (0, LockMask, Mod2Mask, LockMask | Mod2Mask)
            for extra in extras:
                x11.XGrabKey(display, keycode, mask | extra, root, True, GrabModeAsync, GrabModeAsync)
            x11.XSelectInput(display, root, KeyPressMask)
            self.ok = True
            log("hotkey registered: %s" % self.combo)
            event = XEvent()
            while not self._stop.is_set():
                while x11.XPending(display):
                    x11.XNextEvent(display, byref(event))
                    if event.type == KeyPress:
                        key_event = cast(byref(event), POINTER(XKeyEvent)).contents
                        if key_event.keycode == keycode:
                            self.callback()
                time.sleep(0.05)
            x11.XCloseDisplay(display)
        except Exception as exc:
            self.error = str(exc)
            log("hotkey failed: %r" % (exc,))


class X11WindowHider:
    """Hide new top-level windows on X11 while the block is on."""

    SKIP = {
        "xfce4-panel", "plank", "xfdesktop", "wrapper-2.0", "thunar",
        "sleeptoggle", "sleep-toggle",
    }

    def __init__(self):
        self.enabled = True
        self.active = False
        self._hidden = []
        self._seen = set()
        self._thread = None
        self._stop = threading.Event()

    def start(self):
        if IS_WAYLAND or not os.environ.get("DISPLAY"):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="SleepToggleHide", daemon=True)
        self._thread.start()

    def stop(self):
        self.active = False
        self.restore()
        self._stop.set()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        if not self.enabled:
            self.active = False
            self.restore()

    def set_active(self, active):
        self.active = bool(active and self.enabled)
        if self.active:
            self._seen = set(self._list_windows())
        else:
            self.restore()

    def hidden_count(self):
        return len(self._hidden)

    def restore(self):
        for wid in list(self._hidden):
            _run(["xdotool", "windowmap", str(wid)])
        if self._hidden:
            log("windows shown again: %d" % len(self._hidden))
        self._hidden = []

    def _list_windows(self):
        out, _err = _run(["xdotool", "search", "--onlyvisible", "--name", "."])
        if not out:
            return []
        ids = []
        for line in out.split():
            if line.isdigit():
                ids.append(int(line))
        return ids

    def _class_name(self, wid):
        out, _err = _run(["xdotool", "getwindowclassname", str(wid)])
        return (out or "").strip().lower()

    def _run(self):
        if not _which("xdotool"):
            log("window hiding skipped: xdotool is not installed")
            return
        while not self._stop.wait(0.4):
            if not self.active:
                continue
            for wid in self._list_windows():
                if wid in self._seen or wid in self._hidden:
                    continue
                name = self._class_name(wid)
                if name in self.SKIP or "sleeptoggle" in name:
                    self._seen.add(wid)
                    continue
                _run(["xdotool", "windowunmap", str(wid)])
                self._hidden.append(wid)
                log("hid window %s class=%s" % (wid, name or "?"))


def startup_path():
    folder = os.path.join(os.path.expanduser("~"), ".config", "autostart")
    return os.path.join(folder, "sleeptoggle.desktop")


def startup_installed():
    return os.path.isfile(startup_path())


def set_startup(enabled):
    path = startup_path()
    try:
        if enabled:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            cmd = " ".join('"%s"' % part for part in launch_command())
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(
                    "[Desktop Entry]\nType=Application\nName=SleepToggle\n"
                    "Comment=Block idle sleep\nExec=%s\nX-GNOME-Autostart-enabled=true\n"
                    % cmd
                )
        elif os.path.exists(path):
            os.remove(path)
        return True
    except OSError as exc:
        log("startup change failed: %s" % exc)
        return False


class LinuxApp:
    def __init__(self):
        self.cfg = load_config()
        self.hotkey = self.cfg["hotkey"]
        self.blocked = False
        self.inhibit = SleepInhibitor()
        self.hider = X11WindowHider()
        self.hotkey_listener = None
        self.root = None
        self.status = None
        self.detail = None
        self.toggle_btn = None
        self.hide_var = None
        self.start_var = None

    def run(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        log("SleepToggle %s starting on Linux (frozen=%s wayland=%s)"
            % (APP_VERSION, bool(getattr(sys, "frozen", False)), IS_WAYLAND))
        self.hider.set_enabled(bool(self.cfg.get("hide_windows", True)))
        self.hider.start()
        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.geometry("420x280")
        self.root.resizable(False, False)
        icon = resource_path("sleep_allowed.png")
        if os.path.exists(icon):
            try:
                self.root.iconphoto(True, tk.PhotoImage(file=icon))
            except tk.TclError:
                pass
        pad = {"padx": 16, "pady": 6}
        tk.Label(self.root, text="SleepToggle", font=("Sans", 16, "bold")).pack(pady=(16, 4))
        self.status = tk.Label(self.root, text="Sleep allowed", font=("Sans", 13))
        self.status.pack(**pad)
        self.detail = tk.Label(self.root, text="Hotkey: %s" % self.hotkey, wraplength=380, justify="center")
        self.detail.pack(**pad)
        self.toggle_btn = tk.Button(self.root, text="Block sleep", width=22, command=self.toggle)
        self.toggle_btn.pack(pady=8)
        self.hide_var = tk.BooleanVar(value=bool(self.cfg.get("hide_windows", True)))
        tk.Checkbutton(
            self.root, text="Hide new windows while blocked",
            variable=self.hide_var, command=self.on_hide,
        ).pack()
        self.start_var = tk.BooleanVar(value=startup_installed())
        tk.Checkbutton(
            self.root, text="Start with this computer",
            variable=self.start_var, command=self.on_startup,
        ).pack()
        tk.Button(self.root, text="Quit", width=12, command=self.quit).pack(pady=10)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.apply_state(False, "startup")
        self.hotkey_listener = X11Hotkey(self.hotkey, self._hotkey_toggle)
        if not self.hotkey_listener.start():
            log("hotkey not registered: %s" % (self.hotkey_listener.error or "unknown"))
        self.root.mainloop()
        return 0

    def _hotkey_toggle(self):
        if self.root:
            self.root.after(0, lambda: self.toggle("hotkey"))

    def toggle(self, reason="menu"):
        self.apply_state(not self.blocked, reason)

    def apply_state(self, blocked, reason):
        if blocked:
            if not self.inhibit.engage():
                self.detail.config(text="Could not block sleep: %s" % self.inhibit.detail)
                log("state=allowed reason=%s inhibit-failed" % reason)
                return False
            self.hider.set_active(True)
        else:
            self.hider.set_active(False)
            self.inhibit.release()
        self.blocked = blocked
        self.cfg["last_state"] = blocked
        save_config(self.cfg)
        write_state(blocked, self.inhibit.evidence() if blocked else "allowed")
        self.refresh()
        log("state=%s reason=%s method=%s"
            % ("blocked" if blocked else "allowed", reason, self.inhibit.method or "none"))
        return True

    def refresh(self):
        if self.blocked:
            self.status.config(text="Sleep blocked")
            self.toggle_btn.config(text="Allow sleep")
            extra = self.inhibit.method
            hidden = self.hider.hidden_count()
            text = "Hotkey: %s\nHold: %s" % (self.hotkey, extra)
            if hidden:
                text += "\nWindows hidden: %d" % hidden
            if self.inhibit.lid != "held":
                text += "\nLid: %s" % self.inhibit.lid
            self.detail.config(text=text)
            icon = resource_path("sleep_blocked.png")
        else:
            self.status.config(text="Sleep allowed")
            self.toggle_btn.config(text="Block sleep")
            self.detail.config(text="Hotkey: %s" % self.hotkey)
            icon = resource_path("sleep_allowed.png")
        if os.path.exists(icon):
            try:
                self.root.iconphoto(True, tk.PhotoImage(file=icon))
            except tk.TclError:
                pass
        self.root.title("%s - %s" % (APP_TITLE, "Sleep blocked" if self.blocked else "Sleep allowed"))

    def on_hide(self):
        wanted = bool(self.hide_var.get())
        self.cfg["hide_windows"] = wanted
        save_config(self.cfg)
        self.hider.set_enabled(wanted)
        if wanted and self.blocked:
            self.hider.set_active(True)
        log("hide windows: %s" % wanted)

    def on_startup(self):
        wanted = bool(self.start_var.get())
        if set_startup(wanted):
            self.cfg["start_with_os"] = wanted
            save_config(self.cfg)
            log("start with os: %s" % wanted)
        else:
            self.start_var.set(startup_installed())

    def quit(self):
        try:
            self.apply_state(False, "quit")
        except Exception:
            pass
        if self.hotkey_listener:
            self.hotkey_listener.stop()
        self.hider.stop()
        log("quit")
        if self.root:
            self.root.destroy()


def run():
    lock = SingleInstance()
    if not lock.acquire():
        print("SleepToggle is already running.", file=sys.stderr)
        log("second instance refused")
        return 0
    try:
        return LinuxApp().run()
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(run())
