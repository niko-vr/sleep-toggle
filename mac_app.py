"""Mac SleepToggle: control window, Carbon hotkey, and IOPMAssertion.

Idle sleep and display sleep are held with IOPMAssertionCreateWithName
(PreventUserIdleSystemSleep and PreventUserIdleDisplaySleep). That is the
same kind of request `caffeinate` uses. A closed lid still sleeps unless an
external display is attached; macOS does not give a normal app a lid-close
override. Hiding other apps' windows needs Accessibility permission and is
left off unless the user has already granted it; the sleep toggle itself
does not need that permission.
"""

import ctypes
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from ctypes import POINTER, byref, c_char_p, c_int32, c_uint32, c_void_p

from desktop_common import (
    APP_TITLE, APP_VERSION, CONFIG_DIR, DEFAULT_HOTKEY, SingleInstance,
    launch_command, load_config, log, parse_hotkey, resource_path, save_config,
    write_state,
)

kCFStringEncodingUTF8 = 0x08000100
kIOPMAssertionLevelOn = 255


def _cf():
    return ctypes.cdll.LoadLibrary(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )


def _iokit():
    return ctypes.cdll.LoadLibrary(
        "/System/Library/Frameworks/IOKit.framework/IOKit"
    )


def _cfstring(cf, text):
    cf.CFStringCreateWithCString.restype = c_void_p
    cf.CFStringCreateWithCString.argtypes = [c_void_p, c_char_p, c_uint32]
    return cf.CFStringCreateWithCString(None, text.encode("utf-8"), kCFStringEncodingUTF8)


class MacInhibitor:
    def __init__(self):
        self.ids = []
        self.method = ""
        self.detail = ""
        self.lid = "not covered - macOS sleeps on lid close unless an external display is attached"
        self._caffeinate = None

    def engage(self):
        self.release()
        if self._try_assertions():
            return True
        if self._try_caffeinate():
            return True
        self.detail = self.detail or "IOPMAssertion and caffeinate both failed"
        log("inhibit failed: %s" % self.detail)
        return False

    def release(self):
        if self.ids:
            try:
                iokit = _iokit()
                iokit.IOPMAssertionRelease.argtypes = [c_uint32]
                iokit.IOPMAssertionRelease.restype = c_int32
                for assertion_id in self.ids:
                    iokit.IOPMAssertionRelease(assertion_id)
            except Exception as exc:
                log("assertion release failed: %r" % (exc,))
        self.ids = []
        if self._caffeinate is not None:
            try:
                self._caffeinate.terminate()
                self._caffeinate.wait(timeout=3)
            except Exception:
                pass
            self._caffeinate = None
        self.method = ""

    def evidence(self):
        lines = ["method=%s" % (self.method or "none"), "lid=%s" % self.lid]
        if self.detail:
            lines.append("detail=%s" % self.detail)
        try:
            proc = subprocess.run(
                ["pmset", "-g", "assertions"], capture_output=True, text=True, timeout=8
            )
            if proc.stdout:
                lines.append(proc.stdout.strip())
        except (OSError, subprocess.SubprocessError) as exc:
            lines.append("pmset failed: %s" % exc)
        return "\n".join(lines)

    def _try_assertions(self):
        try:
            cf = _cf()
            iokit = _iokit()
            iokit.IOPMAssertionCreateWithName.restype = c_int32
            iokit.IOPMAssertionCreateWithName.argtypes = [
                c_void_p, c_uint32, c_void_p, POINTER(c_uint32),
            ]
            name = _cfstring(cf, "SleepToggle sleep blocked")
            created = []
            for kind in (
                "PreventUserIdleSystemSleep",
                "PreventUserIdleDisplaySleep",
            ):
                assertion_id = c_uint32(0)
                status = iokit.IOPMAssertionCreateWithName(
                    _cfstring(cf, kind), kIOPMAssertionLevelOn, name, byref(assertion_id)
                )
                if status != 0:
                    self.detail = "IOPMAssertion %s failed status=%d" % (kind, status)
                    log(self.detail)
                    for assertion_id_done in created:
                        iokit.IOPMAssertionRelease(assertion_id_done)
                    return False
                created.append(assertion_id.value)
            self.ids = created
            self.method = "IOPMAssertion"
            self.detail = "idle system sleep and display sleep"
            log("inhibit via IOPMAssertion ids=%s" % created)
            return True
        except Exception as exc:
            self.detail = str(exc)
            log("IOPMAssertion unavailable: %r" % (exc,))
            return False

    def _try_caffeinate(self):
        try:
            proc = subprocess.Popen(
                ["caffeinate", "-dims"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            self.detail = str(exc)
            return False
        time.sleep(0.2)
        if proc.poll() is not None:
            self.detail = "caffeinate exited"
            return False
        self._caffeinate = proc
        self.method = "caffeinate"
        self.detail = "caffeinate -dims"
        log("inhibit via caffeinate pid=%d" % proc.pid)
        return True


# Carbon hotkey: RegisterEventHotKey works without Accessibility permission.
class MacHotkey:
    def __init__(self, combo, callback):
        self.combo = combo
        self.callback = callback
        self.ok = False
        self.error = ""
        self._thread = None
        self._stop = threading.Event()

    def start(self):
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
            carbon = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/Carbon.framework/Carbon"
            )
            mods, key = parse_hotkey(self.combo)
            keycode = _mac_keycode(key)
            if keycode is None:
                self.error = "unknown key %s" % key
                return
            flags = 0
            if "cmd" in mods or "super" in mods:
                flags |= 0x0100  # cmdKey
            if "shift" in mods:
                flags |= 0x0200
            if "alt" in mods:
                flags |= 0x0800
            if "ctrl" in mods:
                flags |= 0x1000

            class EventHotKeyID(ctypes.Structure):
                _fields_ = [("signature", c_uint32), ("id", c_uint32)]

            hotkey_id = EventHotKeyID(0x53544F47, 1)
            hotkey_ref = c_void_p()
            carbon.RegisterEventHotKey.restype = c_int32
            carbon.RegisterEventHotKey.argtypes = [
                c_uint32, c_uint32, EventHotKeyID, c_void_p, c_uint32, POINTER(c_void_p),
            ]
            # GetApplicationEventTarget
            carbon.GetApplicationEventTarget.restype = c_void_p
            target = carbon.GetApplicationEventTarget()
            status = carbon.RegisterEventHotKey(
                keycode, flags, hotkey_id, target, 0, byref(hotkey_ref)
            )
            if status != 0:
                self.error = "RegisterEventHotKey status %d" % status
                log("hotkey register failed: %s" % self.error)
                return
            self.ok = True
            log("hotkey registered: %s" % self.combo)
            # Carbon needs an event loop on this thread. Poll ReceiveNextEvent.
            carbon.ReceiveNextEvent.restype = c_int32
            carbon.ReceiveNextEvent.argtypes = [
                c_uint32, c_void_p, ctypes.c_double, ctypes.c_ubyte, POINTER(c_void_p),
            ]
            carbon.ReleaseEvent.argtypes = [c_void_p]
            event = c_void_p()
            while not self._stop.is_set():
                status = carbon.ReceiveNextEvent(0, None, 0.2, 1, byref(event))
                if status == 0 and event:
                    self.callback()
                    carbon.ReleaseEvent(event)
        except Exception as exc:
            self.error = str(exc)
            log("hotkey failed: %r" % (exc,))


def _mac_keycode(key):
    table = {
        "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05,
        "z": 0x06, "x": 0x07, "c": 0x08, "v": 0x09, "b": 0x0B, "q": 0x0C,
        "w": 0x0D, "e": 0x0E, "r": 0x0F, "y": 0x10, "t": 0x11, "1": 0x12,
        "2": 0x13, "3": 0x14, "4": 0x15, "6": 0x16, "5": 0x17, "9": 0x19,
        "7": 0x1A, "8": 0x1C, "0": 0x1D, "o": 0x1F, "u": 0x20, "i": 0x22,
        "p": 0x23, "l": 0x25, "j": 0x26, "k": 0x28, "n": 0x2D, "m": 0x2E,
        "space": 0x31, "Space": 0x31,
    }
    if len(key) == 1:
        return table.get(key.lower())
    return table.get(key) or table.get(key.lower())


def launch_agent_path():
    return os.path.join(
        os.path.expanduser("~"), "Library", "LaunchAgents", "com.nikovr.sleeptoggle.plist"
    )


def startup_installed():
    return os.path.isfile(launch_agent_path())


def set_startup(enabled):
    path = launch_agent_path()
    try:
        if enabled:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            args = "".join("    <string>%s</string>\n" % part for part in launch_command())
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    "  <key>Label</key><string>com.nikovr.sleeptoggle</string>\n"
                    "  <key>ProgramArguments</key><array>\n"
                    "%s"
                    "  </array>\n"
                    "  <key>RunAtLoad</key><true/>\n"
                    "</dict></plist>\n" % args
                )
        elif os.path.exists(path):
            os.remove(path)
        return True
    except OSError as exc:
        log("startup change failed: %s" % exc)
        return False


class MacApp:
    def __init__(self):
        self.cfg = load_config()
        self.hotkey = self.cfg["hotkey"]
        self.blocked = False
        self.inhibit = MacInhibitor()
        self.hotkey_listener = None
        self.root = None
        self.status = None
        self.detail = None
        self.toggle_btn = None
        self.start_var = None

    def run(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        log("SleepToggle %s starting on Mac (frozen=%s)"
            % (APP_VERSION, bool(getattr(sys, "frozen", False))))
        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.geometry("480x340")
        self.root.minsize(480, 340)
        icon = resource_path("sleep_allowed.png")
        if os.path.exists(icon):
            try:
                self.root.iconphoto(True, tk.PhotoImage(file=icon))
            except tk.TclError:
                pass
        pad = {"padx": 16, "pady": 6}
        tk.Label(self.root, text="SleepToggle", font=("Helvetica", 16, "bold")).pack(pady=(16, 4))
        self.status = tk.Label(self.root, text="Sleep allowed", font=("Helvetica", 13))
        self.status.pack(**pad)
        self.detail = tk.Label(self.root, text="Hotkey: %s" % self.hotkey, wraplength=420, justify="center")
        self.detail.pack(**pad)
        self.toggle_btn = tk.Button(self.root, text="Block sleep", width=22, command=self.toggle)
        self.toggle_btn.pack(pady=8)
        self.start_var = tk.BooleanVar(value=startup_installed())
        tk.Checkbutton(
            self.root, text="Start at login",
            variable=self.start_var, command=self.on_startup,
        ).pack()
        tk.Label(
            self.root,
            text="A closed lid still sleeps unless an external display is attached.",
            wraplength=420, justify="center",
        ).pack(pady=6)
        tk.Button(self.root, text="Quit", width=12, command=self.quit).pack(pady=8)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.apply_state(False, "startup")
        # Local fallback: the same combo works while the window has focus.
        self.root.bind_all("<Control-Alt-s>", lambda _event: self.toggle("hotkey"))
        self.root.bind_all("<Control-Alt-S>", lambda _event: self.toggle("hotkey"))
        self.hotkey_listener = MacHotkey(self.hotkey, self._hotkey_toggle)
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
        else:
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
            self.detail.config(text="Hotkey: %s\nHold: %s\nLid: %s"
                               % (self.hotkey, self.inhibit.method, self.inhibit.lid))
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

    def on_startup(self):
        wanted = bool(self.start_var.get())
        if set_startup(wanted):
            self.cfg["start_with_os"] = wanted
            save_config(self.cfg)
            log("start at login: %s" % wanted)
        else:
            self.start_var.set(startup_installed())

    def quit(self):
        try:
            self.apply_state(False, "quit")
        except Exception:
            pass
        if self.hotkey_listener:
            self.hotkey_listener.stop()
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
        return MacApp().run()
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(run())
