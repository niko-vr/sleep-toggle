# SleepToggle 1.1.0

A small Windows tray utility that stops the machine from going to sleep while
you need it awake, and returns to normal Windows behaviour when you switch it
off. Personal tool, one user, no installer.

- Repository: <https://github.com/niko-vr/sleep-toggle>
- Download the built app (Windows 64-bit): open the latest release,
  <https://github.com/niko-vr/sleep-toggle/releases/latest>, and take the
  `SleepToggle-windows.zip` asset. Unzip the folder, then run
  `SleepToggle.exe` inside it. The whole folder is needed: the program is a
  one-folder build.
- Default hotkey: `Ctrl+Alt+S` — press it once to stop sleep, press it again to
  let Windows sleep again.

## What it does

- Two states: **sleep allowed** (normal Windows) and **sleep blocked**.
- The app starts in *sleep allowed*. Nothing changes until you press the hotkey,
  and a start at login does not switch the block on by itself.
- Blocked is a `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED |
  ES_DISPLAY_REQUIRED)` request held by the running process. No `powercfg` call
  for idle sleep, no registry power key. The request is released the moment you
  switch the block off, and it cannot outlive the app: quit the app and Windows
  sleeps as usual.
- The tray icon shows the state: dim moon = sleep allowed, amber sun = sleep
  blocked. The tooltip shows the state, the current hotkey and, while blocked,
  the lid status and the number of hidden windows.
- One instance only. A second launch asks the running copy to flash a tray
  message and exits.

## Blocked state: three things happen together

1. **Idle sleep is blocked** — the execution-state request above.
2. **New windows are hidden** — see below. This has its own switch.
3. **A closed lid does not sleep the machine** — see below.

## Window hiding

While the block is on, any top-level window that appears is hidden at once and
stays hidden. When the block ends, the app shows those windows again.

- The app watches `EVENT_OBJECT_SHOW` and `EVENT_OBJECT_CREATE` with
  `SetWinEventHook` on a worker thread that runs its own message loop.
- A hidden window that a program shows again is hidden again straight away.
- Windows of the app itself, the taskbar, the desktop (`Progman`, `WorkerW`),
  shell windows, tool windows, menus and the immersive/XAML hosts
  (`ApplicationFrameWindow`, `Windows.UI.Core.CoreWindow`, ...) are never
  touched. Hiding one of those breaks the desktop.
- An error inside a watcher callback is written to the log. The callback never
  stops the tray process.
- Tray switch: **Hide new windows while blocked** — on by default, saved in
  `config.json` as `hide_windows`, separate from the sleep block. Turn it off
  and every window the app hid comes back.

Limits: only windows that open **after** the block starts are hidden. A window
that never showed before the block stays as it is. Window hiding needs the app
running — a hidden window cannot be restored by a process that is gone, so the
app restores windows before it exits.

## Closed lid

While the block is on, closing the lid does not sleep the machine:

- The execution-state request keeps the system up, and the app registers for
  `GUID_LIDSWITCH_STATE_CHANGE` with `RegisterPowerSettingNotification` so it
  sees every lid change and logs it. A legacy suspend query is answered with
  "deny" while the block is on.
- Where Windows allows it, the active power scheme's **lid close action** is set
  to *do nothing* for AC and battery (`powercfg /setacvalueindex`,
  `/setdcvalueindex`, `/setactive`). The previous values are read first and kept
  in memory.
- The previous values go back when the block is released, on logoff or restart,
  and on exit. As a last resort the values are also written to `config.json`
  (`lid_restore`) so a run that crashed can be repaired by the next start —
  that key is removed as soon as it is used.

Limits: closed-lid handling works **only while the block is on**. Changing the
power scheme needs administrator rights. If Windows refuses, the app logs it,
says so in the tray (menu line `Lid close: not covered - ...`, and a warning
balloon), and still holds idle sleep. The power scheme is never left changed
after a normal exit.

## Default hotkey

`Ctrl+Alt+S` — works whatever window has focus, no admin rights.

## Menu

Right-click the tray icon:

| Item | What it does |
|---|---|
| Lid close / Windows hidden *(while blocked, grey)* | Status only: the lid state and how many windows are hidden |
| Block sleep / Allow sleep | Toggles the state; the current hotkey is shown on the right |
| Change hotkey... | Opens a small window that captures the next combination |
| Hide new windows while blocked | Ticked = hide windows while blocked (on by default) |
| Start with Windows | Adds or removes the `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` entry |
| Open config file | Opens `%APPDATA%\SleepToggle\config.json` in the default editor |
| Quit | Removes the icon, shows hidden windows, restores the lid setting and releases the sleep request at once |

## Start with Windows

The **Start with Windows** checkbox is the only thing that writes the startup
entry. Ticked, it saves `start_with_windows: true` in the config and writes one
Run value for the running program: the packaged `.exe` path when the app is
frozen, or `pythonw.exe main.py` when it runs from source. Unticked, it removes
the value. The tick always shows the real registry state; on start the config
flag is copied from the registry, so the two cannot drift apart.

A login start is a normal start: sleep stays allowed.

## How to change the hotkey

1. Right-click the tray icon, choose **Change hotkey...**
2. Press the new combination (at least one of Ctrl, Alt, Shift, Win, plus one key).
3. The app refuses an empty combination and any combination another program
   already owns, and says so in the window. A good combination is saved and
   active at once — no restart.
4. `Esc` or the window close button cancels.

## Files

- Config: `%APPDATA%\SleepToggle\config.json` — `hotkey`, `start_with_windows`,
  `last_state`, `hide_windows`, and `lid_restore` only while a blocked session
  has a power-scheme change to undo.
- Log: `%APPDATA%\SleepToggle\sleep-toggle.log` — one line per state change,
  hotkey change, hidden or shown window, lid change and power-scheme change,
  with timestamps (the app's liveness signal).
- Program: `dist\SleepToggle\SleepToggle.exe` after a build (a folder build;
  measured 0.6 s from a cold start to the tray icon on this machine).

`last_state` records the state you last chose, but a new process always starts
with sleep allowed. A stale "blocked" record never takes effect.

## Build

Local build (Python on Windows):

```
build.bat
```

It creates `.venv`, installs PyInstaller, draws the icons, and produces
`dist\SleepToggle\SleepToggle.exe`. `--onedir` is used on purpose: onefile
unpacks into `%TEMP%` on every launch and costs seconds of startup. Nothing but
the standard library is bundled, so the folder is about 12 MB.

GitHub Actions build: `.github/workflows/build.yml` runs the same PyInstaller
command on `windows-latest`.

- A push of a `v*` tag (for example `v1.1.0`) builds the .exe and attaches
  `SleepToggle-windows.zip` to the release of that tag.
- A manual run is available from the **Actions** tab: pick `build` and click
  **Run workflow**. A manual run keeps the zip as a build artifact; it makes no
  release, because no tag is pushed.
- The workflow makes no tag and no version bump. Do both by hand before a
  release.

## Remove the app completely

1. Right-click the tray icon, untick **Start with Windows** (removes the Run
   entry), then choose **Quit**.
2. Delete the program folder (`dist\SleepToggle`, or the copy you placed
   elsewhere).
3. Delete `%APPDATA%\SleepToggle` (config and log).

Windows needs no other cleanup: no service, no scheduled task and no registry
power key is ever written. The only machine setting this app can change is the
active power scheme's lid-close action, and only while the block is on; it goes
back on release and on exit.

## Note on antivirus

PyInstaller executables are sometimes flagged as unrecognised by SmartScreen.
That is a packaging trait, not malware. If it happens, add the program folder
as a targeted exclusion — never turn protection off system-wide.
