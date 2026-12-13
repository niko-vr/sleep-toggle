"""Win32 layer for SleepToggle: bindings, log, autostart, window watcher, lid guard.

Everything here is standard library only. The module imports on any platform:
off Windows the DLL handles are None and each feature degrades quietly, so the
pure helpers in main.py stay testable.
"""

import atexit
import ctypes
import os
import subprocess
import sys
import threading
import time
import uuid
from ctypes import wintypes as wt

APP_NAME = "SleepToggle"
APP_TITLE = "SleepToggle"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "sleep-toggle.log")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "SleepToggle"

IS_WINDOWS = os.name == "nt"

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
WM_POWERBROADCAST = 0x0218
WM_QUERYENDSESSION = 0x0011
WM_QUIT = 0x0012
COLOR_3DFACE = 15
TRANSPARENT = 1
IDC_ARROW = 32512
WM_APP = 0x8000
WM_TRAY = WM_APP + 1

# Power broadcast events
PBT_APMQUERYSUSPEND = 0x0000
PBT_APMRESUMESUSPEND = 0x0007
PBT_POWERSETTINGCHANGE = 0x8013
BROADCAST_QUERY_DENY = 0x424D5144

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
MF_GRAYED = 0x00000001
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

# WinEvent hook constants (window watcher)
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_SHOW = 0x8002
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
OBJID_WINDOW = 0
GWL_STYLE = -16
GWL_EXSTYLE = -20

# RegisterPowerSettingNotification
DEVICE_NOTIFY_WINDOW_HANDLE = 0x00000000

# Active power scheme: "buttons" subgroup and "lid close action" setting.
SUB_BUTTONS = "4f971e89-eebd-4455-a8de-9e59040e7347"
LIDACTION = "5ca83367-6e45-459f-a27b-476b1d01c936"
LID_ACTION_DO_NOTHING = 0

CREATE_NO_WINDOW = 0x08000000

if IS_WINDOWS:
    import winreg

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    WINEVENTPROC = ctypes.WINFUNCTYPE(
        None, wt.HANDLE, wt.DWORD, wt.HWND, ctypes.c_long, ctypes.c_long, wt.DWORD, wt.DWORD
    )
else:  # imports and pure helpers still work off Windows
    winreg = None
    user32 = kernel32 = shell32 = gdi32 = None
    WNDPROC = ctypes.CFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, wt.UINT, wt.WPARAM, wt.LPARAM)
    WINEVENTPROC = ctypes.CFUNCTYPE(
        None, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p,
        ctypes.c_long, ctypes.c_long, wt.DWORD, wt.DWORD,
    )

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


def guid_from_string(text):
    """'BA3E0F4D-...' -> GUID structure."""
    guid = GUID()
    ctypes.memmove(ctypes.byref(guid), uuid.UUID(text).bytes_le, 16)
    return guid


GUID_LIDSWITCH_STATE_CHANGE = guid_from_string("BA3E0F4D-B817-4094-A2D9-DC8FC43582E9")


class POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [
        ("PowerSetting", GUID),
        ("DataLength", wt.DWORD),
        ("Data", ctypes.c_ubyte * 4),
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
if IS_WINDOWS:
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
    user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.PostThreadMessageW.restype = wt.BOOL
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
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

    # window watcher
    user32.SetWinEventHook.argtypes = [
        wt.UINT, wt.UINT, wt.HANDLE, WINEVENTPROC, wt.DWORD, wt.DWORD, wt.UINT,
    ]
    user32.SetWinEventHook.restype = wt.HANDLE
    user32.UnhookWinEvent.argtypes = [wt.HANDLE]
    user32.IsWindow.argtypes = [wt.HWND]
    user32.IsWindow.restype = wt.BOOL
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsWindowVisible.restype = wt.BOOL
    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long

    # power notifications
    user32.RegisterPowerSettingNotification.argtypes = [
        wt.HANDLE, ctypes.POINTER(GUID), wt.DWORD,
    ]
    user32.RegisterPowerSettingNotification.restype = wt.HANDLE
    user32.UnregisterPowerSettingNotification.argtypes = [wt.HANDLE]
    user32.UnregisterPowerSettingNotification.restype = wt.BOOL

    shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wt.BOOL

    kernel32.SetThreadExecutionState.argtypes = [ctypes.c_ulong]
    kernel32.SetThreadExecutionState.restype = ctypes.c_ulong
    kernel32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
    kernel32.CreateMutexW.restype = wt.HANDLE
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wt.HANDLE
    kernel32.GetCurrentProcessId.argtypes = []
    kernel32.GetCurrentProcessId.restype = wt.DWORD
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wt.DWORD

    gdi32.GetStockObject.argtypes = [ctypes.c_int]
    gdi32.GetStockObject.restype = wt.HANDLE


def log(text):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def message_box(text, title=APP_TITLE, flags=MB_OK | MB_ICONINFORMATION):
    if not IS_WINDOWS:
        print("%s: %s" % (title, text), file=sys.stderr)
        return
    user32.MessageBoxW(None, text, title, flags | MB_SETFOREGROUND)


# --- start with Windows ---------------------------------------------------
def startup_target():
    """Command line that starts this build at login, quoted for the Run key."""
    if getattr(sys, "frozen", False):
        # Packaged build: the .exe that is running right now.
        return '"%s"' % os.path.abspath(sys.executable)
    # Source run (development): pythonw keeps the console out of the way.
    # argv[0] is main.py, never this module, so the entry starts the tray app.
    python = sys.executable
    pythonw = os.path.join(os.path.dirname(python), "pythonw.exe")
    if os.path.exists(pythonw):
        python = pythonw
    return '"%s" "%s"' % (python, os.path.abspath(sys.argv[0]))


def startup_command():
    """The Run value currently stored, or None."""
    if not IS_WINDOWS:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, RUN_VALUE)
            return str(value)
    except OSError:
        return None


def startup_installed():
    return startup_command() is not None


def set_startup(enabled):
    if not IS_WINDOWS:
        log("startup change ignored: not Windows")
        return False
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, startup_target())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        log("startup change failed: %s" % exc)
        message_box("Could not change the Windows startup entry:\n\n%s" % exc,
                    flags=MB_OK | MB_ICONERROR)
        return False


# --- window watcher -------------------------------------------------------
# Classes that must never be hidden: shell, taskbar, desktop, input and the
# immersive/XAML hosts. Hiding one of these breaks the desktop session.
SKIP_CLASSES = {
    "progman",
    "workerw",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "shell_traynotifywnd",
    "tasklistthumbnailwnd",
    "multitaskingviewframe",
    "taskswitcherwnd",
    "foregroundstaging",
    "dv2controlhost",
    "applicationframewindow",
    "windows.ui.core.corewindow",
    "windows.internal.shell.tabproxywindow",
    "xamlexplorerhostislandwindow",
    "microsoft.ui.content.desktophostwindow",
    "tooltips_class32",
    "sysshadow",
    "msctfime.ime",
    "inputswitchwindow",
    "#32768",
    "#32769",
}

SKIP_PREFIXES = ("windows.", "shell_", "xaml", "immersive", "dv2", "microsoft.ui.")

OWN_PROCESS_ID = kernel32.GetCurrentProcessId() if IS_WINDOWS else 0


def window_class_name(hwnd):
    buffer = ctypes.create_unicode_buffer(256)
    try:
        length = user32.GetClassNameW(hwnd, buffer, len(buffer))
    except Exception:
        return ""
    return buffer.value[:length] if length > 0 else ""


def window_should_be_skipped(hwnd, own_hwnds):
    """True when this window must stay alone (shell, our own UI, not visible...)."""
    if not hwnd:
        return True
    if hwnd in own_hwnds:
        return True
    if not user32.IsWindow(hwnd):
        return True
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == 0 or pid.value == OWN_PROCESS_ID:
        return True
    name = window_class_name(hwnd)
    if not name:
        return True
    low = name.lower()
    if low in SKIP_CLASSES:
        return True
    if low.startswith(SKIP_PREFIXES):
        return True
    style = user32.GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF
    if style & WS_CHILD:
        return True
    if not (style & WS_VISIBLE):
        return True
    exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
    if exstyle & WS_EX_TOOLWINDOW:
        return True  # tray flyouts, balloons and other shell helpers
    return False


class WindowWatcher:
    """Hides top-level windows that appear while the block is on.

    Two WinEvent hooks run out-of-context on a worker thread with its own
    message loop. Every callback is wrapped: an error is logged and the thread
    keeps running, so the tray process never dies from a bad window.
    """

    def __init__(self, own_hwnds_provider=None):
        self._lock = threading.Lock()
        self._hidden = {}          # hwnd -> True (was visible when hidden)
        self._active = False       # block on and switch on
        self._enabled = True       # user switch
        self._thread = None
        self._tid = 0
        self._hooks = []
        self._proc_show = None
        self._proc_create = None
        self._own_hwnds_provider = own_hwnds_provider
        self.error_count = 0

    # -- public API --
    def start(self):
        if not IS_WINDOWS or self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name="SleepToggleWindowWatcher", daemon=True
        )
        self._thread.start()

    def stop(self):
        self.set_active(False)
        if IS_WINDOWS and self._tid:
            try:
                user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            except Exception:
                pass

    def set_enabled(self, enabled):
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._active = False
        if not enabled:
            self.restore()

    def set_active(self, active):
        with self._lock:
            want = bool(active and self._enabled)
            self._active = want
        if not want:
            self.restore()

    def hidden_count(self):
        with self._lock:
            return len(self._hidden)

    def restore(self):
        """Show every window we hid. Safe to call twice."""
        shown = 0
        for _attempt in range(3):
            with self._lock:
                pending = list(self._hidden.keys())
                self._hidden.clear()
            if not pending:
                break
            for hwnd in pending:
                try:
                    if user32.IsWindow(hwnd):
                        user32.ShowWindow(hwnd, SW_SHOW)
                        shown += 1
                except Exception as exc:
                    self._note_error("show failed: %r" % (exc,))
        if shown:
            log("windows shown again: %d" % shown)
        return shown

    # -- worker --
    def _run(self):
        try:
            self._proc_show = WINEVENTPROC(self._make_callback())
            self._proc_create = WINEVENTPROC(self._make_callback())
            flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
            self._hooks.append(
                user32.SetWinEventHook(
                    EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW, None, self._proc_show, 0, 0, flags
                )
            )
            self._hooks.append(
                user32.SetWinEventHook(
                    EVENT_OBJECT_CREATE, EVENT_OBJECT_CREATE, None, self._proc_create, 0, 0, flags
                )
            )
            # Create this thread's message queue before publishing its id.
            msg = wt.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            self._tid = kernel32.GetCurrentThreadId()
            log("window watcher started tid=%d hooks=%d"
                % (self._tid, sum(1 for hook in self._hooks if hook)))
            while True:
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            self._note_error("watcher thread stopped: %r" % (exc,))
        finally:
            for hook in self._hooks:
                try:
                    if hook:
                        user32.UnhookWinEvent(hook)
                except Exception:
                    pass
            self._hooks = []
            self._tid = 0
            log("window watcher stopped")

    def _make_callback(self):
        def callback(_hook, event, hwnd, id_object, id_child, _thread, _when):
            try:
                self._on_event(event, hwnd, id_object, id_child)
            except Exception as exc:  # a callback must never kill the process
                self._note_error("callback: %r" % (exc,))
            return None

        return callback

    def _on_event(self, event, hwnd, id_object, id_child):
        if id_object != OBJID_WINDOW or id_child != 0:
            return
        hwnd = int(hwnd or 0)
        if not hwnd:
            return
        with self._lock:
            if not self._active:
                return
            already = hwnd in self._hidden
        if already:
            # The program showed it again while we hold it: hide it again.
            if event == EVENT_OBJECT_SHOW and user32.IsWindowVisible(hwnd):
                user32.ShowWindow(hwnd, SW_HIDE)
            return
        own = set()
        if self._own_hwnds_provider is not None:
            try:
                own = set(h for h in self._own_hwnds_provider() if h)
            except Exception:
                own = set()
        if window_should_be_skipped(hwnd, own):
            return
        if not user32.IsWindowVisible(hwnd):
            return  # created hidden; EVENT_OBJECT_SHOW will catch it later
        user32.ShowWindow(hwnd, SW_HIDE)
        with self._lock:
            if self._active:
                self._hidden[hwnd] = True
                hide_recorded = True
            else:
                hide_recorded = False
        if hide_recorded:
            log("hid window %08X class=%s" % (hwnd, window_class_name(hwnd)))
        else:
            user32.ShowWindow(hwnd, SW_SHOW)  # the block ended first: undo

    def _note_error(self, text):
        self.error_count += 1
        try:
            log("window watcher: %s" % text)
        except Exception:
            pass


# --- closed lid -----------------------------------------------------------
class LidGuard:
    """Keeps the machine awake with the lid shut while the block is on.

    Two layers:
    * the execution-state request (held by the app) already stops idle sleep;
    * the active power scheme's lid-close action is set to "do nothing" while
      the block is on, then put back. The previous values live in memory and
      are restored on release, on logoff and at exit.
    """

    def __init__(self):
        self.status = "off"      # off | held | refused
        self.detail = ""
        self.saved = None
        self.modified = False
        self.notify = None
        self._atexit_done = False

    # -- powercfg plumbing --
    def _powercfg(self, *args):
        kwargs = {}
        if IS_WINDOWS:
            kwargs["creationflags"] = CREATE_NO_WINDOW
        try:
            proc = subprocess.run(
                ["powercfg.exe"] + [str(a) for a in args],
                capture_output=True, text=True, timeout=20, **kwargs
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return None, str(exc)
        if proc.returncode != 0:
            text = (proc.stderr or proc.stdout or "").strip()
            return None, text or ("powercfg exit %d" % proc.returncode)
        return proc.stdout, ""

    def read(self):
        out, err = self._powercfg("/query", "SCHEME_CURRENT", SUB_BUTTONS, LIDACTION)
        if out is None:
            return None, err
        ac = dc = None
        for line in out.splitlines():
            low = line.strip().lower()
            value = line.split(":")[-1].strip() if ":" in line else ""
            if low.startswith("current ac power setting index"):
                try:
                    ac = int(value, 16)
                except ValueError:
                    return None, "bad AC value %r" % value
            elif low.startswith("current dc power setting index"):
                try:
                    dc = int(value, 16)
                except ValueError:
                    return None, "bad DC value %r" % value
        if ac is None or dc is None:
            return None, "lid action not found in powercfg output"
        return {"ac": ac, "dc": dc}, ""

    def _apply_values(self, values):
        ok = True
        for flag, key in (("/setacvalueindex", "ac"), ("/setdcvalueindex", "dc")):
            out, err = self._powercfg(flag, "SCHEME_CURRENT", SUB_BUTTONS, LIDACTION, values[key])
            if out is None:
                ok = False
                self.detail = err
                log("powercfg %s failed: %s" % (flag, err))
        self._powercfg("/setactive", "SCHEME_CURRENT")
        return ok

    # -- block on / off --
    def engage(self):
        if self.modified:
            return True
        current, err = self.read()
        if current is None:
            self.status = "refused"
            self.detail = err
            log("lid: cannot read the lid action (%s)" % err)
            return False
        if current["ac"] == LID_ACTION_DO_NOTHING and current["dc"] == LID_ACTION_DO_NOTHING:
            self.saved = None
            self.modified = False
            self.status = "held"
            self.detail = "already off"
            log("lid: the power scheme already ignores the lid")
            return True
        if not self._apply_values({"ac": LID_ACTION_DO_NOTHING, "dc": LID_ACTION_DO_NOTHING}):
            self._apply_values(current)  # put back whatever we half-changed
            self.status = "refused"
            log("lid: power scheme change refused (%s)" % (self.detail or "unknown"))
            return False
        self.saved = current
        self.modified = True
        self.status = "held"
        self.detail = "do nothing"
        self._register_atexit()
        log("lid: power scheme lid action set to do nothing (was AC=%d DC=%d)"
            % (current["ac"], current["dc"]))
        return True

    def release(self):
        if self.modified and self.saved:
            if self._apply_values(self.saved):
                log("lid: power scheme lid action restored (AC=%d DC=%d)"
                    % (self.saved["ac"], self.saved["dc"]))
            else:
                log("lid: could not restore the lid action (%s)" % (self.detail or "unknown"))
        self.modified = False
        self.saved = None
        self.status = "off"
        self.detail = ""

    def _register_atexit(self):
        if not self._atexit_done:
            atexit.register(self.release)
            self._atexit_done = True

    def recover(self, values):
        """Put back values left behind by a run that did not exit cleanly."""
        try:
            clean = {"ac": int(values["ac"]), "dc": int(values["dc"])}
        except (KeyError, TypeError, ValueError):
            return False
        ok = self._apply_values(clean)
        log("lid: %s the saved lid action from a previous run (AC=%d DC=%d)"
            % ("restored" if ok else "could not restore", clean["ac"], clean["dc"]))
        return ok

    def summary(self):
        if self.status == "held":
            if self.detail == "already off":
                return "held (scheme already ignored the lid)"
            return "held (lid is ignored)"
        if self.status == "refused":
            return "not covered - %s" % (self.detail or "the OS refused")
        return "not covered (block is off)"
