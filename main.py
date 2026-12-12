"""SleepToggle - tray app that blocks Windows sleep until the user switches it off.

Blocked state is a SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED |
ES_DISPLAY_REQUIRED) request held by this process. No power setting and no
registry power key is touched, so the request disappears with the process.

Standard library only: ctypes for Win32, tkinter is not used at all.
"""

import ctypes
import json
import os
import sys
import time
import winreg
from ctypes import wintypes as wt

APP_NAME = "SleepToggle"
APP_TITLE = "SleepToggle"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "sleep-toggle.log")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "SleepToggle"
MUTEX_NAME = "Local\\SleepToggle-single-instance"
WAKE_MESSAGE_NAME = "SleepToggleWakeUp"

DEFAULT_HOTKEY = "Ctrl+Alt+S"

# SetThreadExecutionState flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

# RegisterHotKey modifiers
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# Window messages and styles
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
WM_HOTKEY = 0x0312
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B
WM_SETFONT = 0x0030
WM_SETTEXT = 0x000C
WM_CTLCOLORSTATIC = 0x0138
COLOR_3DFACE = 15
TRANSPARENT = 1
IDC_ARROW = 32512
WM_APP = 0x8000
WM_TRAY = WM_APP + 1

WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
SW_SHOW = 5
SW_HIDE = 0

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040

HOTKEY_ID = 1
TIMER_ID = 1

MB_OK = 0x00000000
MB_ICONINFORMATION = 0x00000040
MB_ICONERROR = 0x00000010
MB_SETFOREGROUND = 0x00010000

ERROR_ALREADY_EXISTS = 183
STOCK_DEFAULT_GUI_FONT = 17

TRAY_CLASS = "SleepToggleTrayWnd"
CAPTURE_CLASS = "SleepToggleHotkeyWnd"

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
LRESULT = ctypes.c_ssize_t


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HANDLE),
        ("hIcon", wt.HANDLE),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HANDLE),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_byte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HANDLE),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wt.HANDLE),
    ]


# --- prototypes -----------------------------------------------------------
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HANDLE, wt.HANDLE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = ctypes.c_ushort
user32.LoadImageW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HANDLE
user32.DestroyIcon.argtypes = [wt.HANDLE]
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL
user32.CreatePopupMenu.restype = wt.HANDLE
user32.AppendMenuW.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.AppendMenuW.restype = wt.BOOL
user32.TrackPopupMenu.argtypes = [
    wt.HANDLE, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID,
]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.SetMenuDefaultItem.argtypes = [wt.HANDLE, wt.UINT, wt.UINT]
user32.DestroyMenu.argtypes = [wt.HANDLE]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetFocus.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
user32.GetSysColorBrush.argtypes = [ctypes.c_int]
user32.GetSysColorBrush.restype = wt.HANDLE
user32.LoadCursorW.argtypes = [wt.HANDLE, ctypes.c_void_p]
user32.LoadCursorW.restype = wt.HANDLE
gdi32.SetBkMode.argtypes = [wt.HANDLE, ctypes.c_int]
gdi32.SetBkMode.restype = ctypes.c_int
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
user32.RegisterWindowMessageW.restype = wt.UINT
user32.SendMessageW.restype = LRESULT
user32.MessageBoxW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.restype = LRESULT

shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wt.BOOL

kernel32.SetThreadExecutionState.argtypes = [ctypes.c_ulong]
kernel32.SetThreadExecutionState.restype = ctypes.c_ulong
kernel32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HANDLE

gdi32.GetStockObject.argtypes = [ctypes.c_int]
gdi32.GetStockObject.restype = wt.HANDLE


# --- key names ------------------------------------------------------------
VK_MODIFIERS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}

KEY_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x1B: "Esc", 0x20: "Space",
    0x21: "PageUp", 0x22: "PageDown", 0x23: "End", 0x24: "Home",
    0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
    0x2C: "PrintScreen", 0x2D: "Insert", 0x2E: "Delete",
    0x6A: "Num*", 0x6B: "Num+", 0x6D: "Num-", 0x6E: "Num.", 0x6F: "Num/",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}
for _c in range(ord("A"), ord("Z") + 1):
    KEY_NAMES[_c] = chr(_c)
for _d in range(0x30, 0x3A):
    KEY_NAMES[_d] = chr(_d)
for _i in range(24):
    KEY_NAMES[0x70 + _i] = "F%d" % (_i + 1)
for _i in range(10):
    KEY_NAMES[0x60 + _i] = "Num%d" % _i

NAME_TO_VK = {name.lower(): vk for vk, name in KEY_NAMES.items()}
NAME_TO_VK["escape"] = 0x1B
NAME_TO_VK["return"] = 0x0D


def key_name(vk):
    return KEY_NAMES.get(vk, "VK%02X" % vk)


def log(text):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def message_box(text, title=APP_TITLE, flags=MB_OK | MB_ICONINFORMATION):
    user32.MessageBoxW(None, text, title, flags | MB_SETFOREGROUND)


# --- config ---------------------------------------------------------------
def default_config():
    return {"hotkey": DEFAULT_HOTKEY, "start_with_windows": False, "last_state": False}


def load_config():
    cfg = default_config()
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        if isinstance(raw, dict):
            if isinstance(raw.get("hotkey"), str) and raw["hotkey"].strip():
                cfg["hotkey"] = raw["hotkey"].strip()
            cfg["start_with_windows"] = bool(raw.get("start_with_windows", False))
            cfg["last_state"] = bool(raw.get("last_state", False))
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


# --- start with Windows ---------------------------------------------------
def startup_installed():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
            return True
    except OSError:
        return False


def set_startup(enabled):
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, '"%s"' % sys.executable)
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        log("startup change failed: %s" % exc)
        message_box("Could not change the Windows startup entry:\n\n%s" % exc, flags=MB_OK | MB_ICONERROR)
        return False


# --- hotkey parsing -------------------------------------------------------
def parse_hotkey(text):
    """'Ctrl+Alt+S' -> (mods, vk); raises ValueError on an unusable string."""
    mods = 0
    vk = 0
    for part in [p.strip() for p in text.split("+") if p.strip()]:
        low = part.lower()
        if low in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif low == "alt":
            mods |= MOD_ALT
        elif low == "shift":
            mods |= MOD_SHIFT
        elif low in ("win", "super", "meta", "cmd"):
            mods |= MOD_WIN
        elif low in NAME_TO_VK:
            if vk:
                raise ValueError("more than one key")
            vk = NAME_TO_VK[low]
        else:
            raise ValueError("unknown key %r" % part)
    if not vk:
        raise ValueError("no key")
    return mods, vk


def format_hotkey(mods, vk):
    parts = []
    if mods & MOD_CONTROL:
        parts.append("Ctrl")
    if mods & MOD_ALT:
        parts.append("Alt")
    if mods & MOD_SHIFT:
        parts.append("Shift")
    if mods & MOD_WIN:
        parts.append("Win")
    parts.append(key_name(vk))
    return "+".join(parts)


# --- app ------------------------------------------------------------------
class App:
    def __init__(self):
        self.cfg = load_config()
        self.hotkey = self.cfg["hotkey"]
        self.blocked = False
        self.hwnd = None
        self.cap_hwnd = None
        self.cap_hint = None
        self.hotkey_registered = False
        self.face_brush = user32.GetSysColorBrush(COLOR_3DFACE)
        self.hicon_allowed = None
        self.hicon_blocked = None
        self._tray_proc = None
        self._capture_proc = None

    # -- window plumbing --
    def create_tray_window(self, hinst):
        self._tray_proc = WNDPROC(tray_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._tray_proc
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(IDC_ARROW))
        wc.hbrBackground = self.face_brush
        wc.lpszClassName = TRAY_CLASS
        if not user32.RegisterClassW(ctypes.byref(wc)) and ctypes.get_last_error() != 1410:
            raise ctypes.WinError(ctypes.get_last_error())
        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOOLWINDOW, TRAY_CLASS, APP_TITLE, WS_POPUP,
            0, 0, 0, 0, None, None, hinst, None,
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        user32.SetTimer(self.hwnd, TIMER_ID, 60000, None)

    def load_icons(self, hinst):
        for name in ("sleep_allowed.ico", "sleep_blocked.ico"):
            path = resource_path(name)
            if not os.path.exists(path):
                log("icon missing: %s" % path)
        self.hicon_allowed = user32.LoadImageW(
            hinst, resource_path("sleep_allowed.ico"), IMAGE_ICON, 0, 0,
            LR_LOADFROMFILE | LR_DEFAULTSIZE,
        )
        self.hicon_blocked = user32.LoadImageW(
            hinst, resource_path("sleep_blocked.ico"), IMAGE_ICON, 0, 0,
            LR_LOADFROMFILE | LR_DEFAULTSIZE,
        )
        if not self.hicon_allowed or not self.hicon_blocked:
            log("icon load failed err=%d" % ctypes.get_last_error())

    def current_icon(self):
        return self.hicon_blocked if self.blocked else self.hicon_allowed

    def tip_text(self):
        state = "Sleep blocked" if self.blocked else "Sleep allowed"
        return "%s - %s" % (state, self.hotkey)

    def _fill_nid(self, flags):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.current_icon() or 0
        nid.szTip = self.tip_text()[:127]
        return nid

    def add_icon(self):
        nid = self._fill_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            log("Shell_NotifyIcon NIM_ADD failed err=%d" % ctypes.get_last_error())

    def refresh_icon(self):
        nid = self._fill_nid(NIF_ICON | NIF_TIP)
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def remove_icon(self):
        if self.hwnd:
            nid = self._fill_nid(0)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))

    def balloon(self, text, warning=False):
        nid = self._fill_nid(NIF_INFO)
        nid.szInfo = text[:255]
        nid.szInfoTitle = APP_TITLE
        nid.dwInfoFlags = NIIF_WARNING if warning else NIIF_INFO
        ok = bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))
        log("balloon %r shown=%s" % (text, ok))
        return ok

    # -- state --
    def apply_state(self, blocked, reason):
        if blocked:
            result = kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
            )
        else:
            result = kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        if not result:
            log("SetThreadExecutionState failed err=%d" % ctypes.get_last_error())
            message_box("Windows refused the sleep request (error %d)." % ctypes.get_last_error(),
                        flags=MB_OK | MB_ICONERROR)
            return False
        self.blocked = blocked
        self.cfg["last_state"] = blocked
        save_config(self.cfg)
        self.refresh_icon()
        log("state=%s reason=%s hold=0x%08X" % ("blocked" if blocked else "allowed", reason, result))
        return True

    def toggle(self, reason="hotkey"):
        new_state = not self.blocked
        if self.apply_state(new_state, reason):
            self.balloon("Sleep blocked - %s" % self.hotkey if new_state
                         else "Sleep allowed - %s" % self.hotkey)

    def keep_awake(self, *_):
        if self.blocked:
            kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
            )

    # -- hotkey --
    def register_hotkey(self, quiet=False):
        if self.hotkey_registered:
            user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
            self.hotkey_registered = False
        try:
            mods, vk = parse_hotkey(self.hotkey)
        except ValueError as exc:
            log("bad hotkey %r: %s" % (self.hotkey, exc))
            self.hotkey = DEFAULT_HOTKEY
            mods, vk = parse_hotkey(self.hotkey)
        if user32.RegisterHotKey(self.hwnd, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            self.hotkey_registered = True
            log("hotkey registered: %s" % self.hotkey)
            return True
        err = ctypes.get_last_error()
        log("hotkey register failed: %s err=%d" % (self.hotkey, err))
        if not quiet:
            self.balloon("Hotkey %s is in use by another program. Change it from the tray menu."
                         % self.hotkey, warning=True)
        return False

    def release_hotkey(self):
        if self.hotkey_registered:
            user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
            self.hotkey_registered = False

    def apply_hotkey(self, combo, mods, vk):
        if user32.RegisterHotKey(self.hwnd, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            self.hotkey_registered = True
            self.hotkey = combo
            self.cfg["hotkey"] = combo
            save_config(self.cfg)
            self.refresh_icon()
            log("hotkey changed: %s" % combo)
            return True
        log("hotkey change refused: %s err=%d" % (combo, ctypes.get_last_error()))
        return False

    # -- menu --
    def show_menu(self):
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, 1, ("Allow sleep\t" if self.blocked else "Block sleep\t") + self.hotkey)
        user32.AppendMenuW(menu, MF_STRING, 2, "Change hotkey...")
        user32.AppendMenuW(
            menu, MF_STRING | (MF_CHECKED if startup_installed() else 0), 3, "Start with Windows"
        )
        user32.AppendMenuW(menu, MF_STRING, 4, "Open config file")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, 5, "Quit")
        user32.SetMenuDefaultItem(menu, 1, 0)
        point = wt.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(self.hwnd)
        choice = user32.TrackPopupMenu(
            menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_BOTTOMALIGN,
            point.x, point.y, 0, self.hwnd, None,
        )
        user32.DestroyMenu(menu)
        if choice:
            self.on_command(choice)

    def on_command(self, command):
        if command == 1:
            self.toggle("menu")
        elif command == 2:
            self.open_capture()
        elif command == 3:
            wanted = not startup_installed()
            if set_startup(wanted):
                self.cfg["start_with_windows"] = wanted
                save_config(self.cfg)
                log("start with windows: %s" % wanted)
        elif command == 4:
            self.open_config()
        elif command == 5:
            self.quit()

    def open_config(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            if not os.path.exists(CONFIG_PATH):
                save_config(self.cfg)
            os.startfile(CONFIG_PATH)  # noqa: S606 - opening a local text file
        except OSError as exc:
            log("open config failed: %s" % exc)
            message_box("Could not open the config file:\n\n%s\n\n%s" % (CONFIG_PATH, exc),
                        flags=MB_OK | MB_ICONERROR)

    # -- hotkey capture window --
    def open_capture(self):
        if self.cap_hwnd:
            user32.SetForegroundWindow(self.cap_hwnd)
            user32.SetFocus(self.cap_hwnd)
            return
        self.release_hotkey()
        hinst = kernel32.GetModuleHandleW(None)
        if self._capture_proc is None:
            self._capture_proc = WNDPROC(capture_proc)
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._capture_proc
            wc.hInstance = hinst
            wc.hIcon = self.hicon_allowed or 0
            wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(IDC_ARROW))
            wc.hbrBackground = self.face_brush
            wc.lpszClassName = CAPTURE_CLASS
            if not user32.RegisterClassW(ctypes.byref(wc)) and ctypes.get_last_error() != 1410:
                log("capture class failed err=%d" % ctypes.get_last_error())
                self.register_hotkey()
                return
        width, height = 460, 170
        x = (user32.GetSystemMetrics(0) - width) // 2
        y = (user32.GetSystemMetrics(1) - height) // 2
        self.cap_hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST, CAPTURE_CLASS, "Change hotkey - SleepToggle",
            WS_CAPTION | WS_SYSMENU | WS_VISIBLE,
            x, y, width, height, None, None, hinst, None,
        )
        if not self.cap_hwnd:
            log("capture window failed err=%d" % ctypes.get_last_error())
            self.cap_hwnd = None
            self.register_hotkey()
            return
        font = gdi32.GetStockObject(STOCK_DEFAULT_GUI_FONT)
        title = user32.CreateWindowExW(
            0, "STATIC", "Press the new key combination.", WS_CHILD | WS_VISIBLE,
            20, 18, 410, 24, self.cap_hwnd, None, hinst, None,
        )
        user32.SendMessageW(title, WM_SETFONT, font, 1)
        sub = user32.CreateWindowExW(
            0, "STATIC", "Use Ctrl, Alt, Shift or Win plus one key.  Esc cancels.",
            WS_CHILD | WS_VISIBLE, 20, 48, 410, 22, self.cap_hwnd, None, hinst, None,
        )
        user32.SendMessageW(sub, WM_SETFONT, font, 1)
        self.cap_hint = user32.CreateWindowExW(
            0, "STATIC", "Current: %s" % self.hotkey, WS_CHILD | WS_VISIBLE,
            20, 88, 410, 44, self.cap_hwnd, None, hinst, None,
        )
        user32.SendMessageW(self.cap_hint, WM_SETFONT, font, 1)
        user32.ShowWindow(self.cap_hwnd, SW_SHOW)
        user32.SetForegroundWindow(self.cap_hwnd)
        user32.SwitchToThisWindow(self.cap_hwnd, True)
        user32.SetFocus(self.cap_hwnd)
        log("hotkey capture opened")

    def set_capture_hint(self, text):
        if self.cap_hint:
            user32.SendMessageW(self.cap_hint, WM_SETTEXT, 0, ctypes.c_wchar_p(text))

    def on_capture_key(self, vk, lparam):
        if lparam & 0x40000000:  # auto-repeat
            return True
        if vk in VK_MODIFIERS:
            return True
        if vk == 0x1B:  # Esc
            user32.ShowWindow(self.cap_hwnd, SW_HIDE)
            user32.DestroyWindow(self.cap_hwnd)
            return True
        mods = 0
        if ctypes.windll.user32.GetKeyState(0x11) & 0x8000:
            mods |= MOD_CONTROL
        if ctypes.windll.user32.GetKeyState(0x12) & 0x8000:
            mods |= MOD_ALT
        if ctypes.windll.user32.GetKeyState(0x10) & 0x8000:
            mods |= MOD_SHIFT
        if (ctypes.windll.user32.GetKeyState(0x5B) & 0x8000) or (
            ctypes.windll.user32.GetKeyState(0x5C) & 0x8000
        ):
            mods |= MOD_WIN
        if not mods:
            self.set_capture_hint("Add Ctrl, Alt, Shift or Win.  Esc cancels.")
            return True
        combo = format_hotkey(mods, vk)
        if not self.apply_hotkey(combo, mods, vk):
            self.set_capture_hint("%s is already used by another program.\nPress another combination."
                                  % combo)
            return True
        user32.ShowWindow(self.cap_hwnd, SW_HIDE)
        user32.DestroyWindow(self.cap_hwnd)
        self.balloon("Hotkey is now %s" % combo)
        return True

    # -- lifecycle --
    def quit(self):
        if self.cap_hwnd:
            user32.DestroyWindow(self.cap_hwnd)
        user32.DestroyWindow(self.hwnd)

    def shutdown(self):
        self.release_hotkey()
        self.remove_icon()
        self.apply_state(False, "quit")
        for icon in (self.hicon_allowed, self.hicon_blocked):
            if icon:
                user32.DestroyIcon(icon)
        log("quit")


app = None
taskbar_created = 0
wake_message = 0


def tray_proc(hwnd, msg, wparam, lparam):
    try:
        if taskbar_created and msg == taskbar_created:
            app.add_icon()
            return 0
        if wake_message and msg == wake_message:
            app.balloon("SleepToggle is already running. Use the tray icon.")
            return 0
        if msg == WM_TRAY:
            if lparam in (WM_RBUTTONUP, WM_CONTEXTMENU):
                app.show_menu()
            return 0
        if msg == WM_HOTKEY:
            app.toggle("hotkey")
            return 0
        if msg == WM_COMMAND:
            app.on_command(wparam & 0xFFFF)
            return 0
        if msg == WM_TIMER:
            app.keep_awake()
            return 0
        if msg == WM_CLOSE:
            app.quit()
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
    except Exception as exc:  # keep the message loop alive
        log("tray_proc error: %r" % (exc,))
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def capture_proc(hwnd, msg, wparam, lparam):
    try:
        if msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
            app.on_capture_key(wparam, lparam)
            return 0
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_CTLCOLORSTATIC:
            gdi32.SetBkMode(wparam, TRANSPARENT)
            return app.face_brush
        if msg == WM_DESTROY:
            app.cap_hwnd = None
            app.cap_hint = None
            if not app.hotkey_registered:
                app.register_hotkey()
            log("hotkey capture closed")
            return 0
    except Exception as exc:
        log("capture_proc error: %r" % (exc,))
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def already_running_notice():
    window = user32.FindWindowW(TRAY_CLASS, None)
    msg_id = user32.RegisterWindowMessageW(WAKE_MESSAGE_NAME)
    if window and msg_id:
        user32.PostMessageW(window, msg_id, 0, 0)
    else:
        message_box("SleepToggle is already running. Look for its icon in the tray.")


def main():
    global app, taskbar_created, wake_message
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

    mutex = kernel32.CreateMutexW(None, True, MUTEX_NAME)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        already_running_notice()
        return 0

    os.makedirs(CONFIG_DIR, exist_ok=True)
    taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
    wake_message = user32.RegisterWindowMessageW(WAKE_MESSAGE_NAME)

    app = App()
    hinst = kernel32.GetModuleHandleW(None)
    app.create_tray_window(hinst)
    app.load_icons(hinst)
    app.add_icon()

    # A block never survives a restart: start allowed, and record that.
    app.apply_state(False, "startup")
    if not app.register_hotkey(quiet=True):
        app.balloon("Hotkey %s is taken. Change it from the tray menu." % app.hotkey, warning=True)
    user32.SetTimer(app.hwnd, TIMER_ID, 60000, None)

    msg = wt.MSG()
    while True:
        result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if result <= 0:
            break
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))

    app.shutdown()
    if mutex:
        kernel32.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    sys.exit(main())
