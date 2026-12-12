# SleepToggle

A small Windows tray utility that stops the machine from going to sleep while
you need it awake, and returns to normal Windows behaviour when you switch it
off. Personal tool, one user, no installer.

- Repository: <https://github.com/niko-vr/sleep-toggle>
- Download the built app (Windows 64-bit):
  <https://github.com/niko-vr/sleep-toggle/releases/download/v1.0.0/SleepToggle-1.0.0-win64.zip>
  Unzip the folder, then run `SleepToggle.exe` inside it. The whole folder is
  needed: the program is a one-folder build.
- Default hotkey: `Ctrl+Alt+S` — press it once to stop sleep, press it again to
  let Windows sleep again.

## What it does

- Two states: **sleep allowed** (normal Windows) and **sleep blocked**.
- The app starts in *sleep allowed*. Nothing changes until you press the hotkey.
- Blocked is a `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED |
  ES_DISPLAY_REQUIRED)` request held by the running process. No `powercfg` call,
  no registry power key. The request is released the moment you switch the
  block off, and it cannot outlive the app: quit the app and Windows sleeps as
  usual.
- The tray icon shows the state: dim moon = sleep allowed, amber sun = sleep
  blocked. The tooltip shows the state and the current hotkey.
- One instance only. A second launch asks the running copy to flash a tray
  message and exits.

## Default hotkey

`Ctrl+Alt+S` — works whatever window has focus, no admin rights.

## Menu

Right-click the tray icon:

| Item | What it does |
|---|---|
| Block sleep / Allow sleep | Toggles the state; the current hotkey is shown on the right |
| Change hotkey... | Opens a small window that captures the next combination |
| Start with Windows | Adds or removes the `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` entry |
| Open config file | Opens `%APPDATA%\SleepToggle\config.json` in the default editor |
| Quit | Removes the icon and releases the sleep request at once |

## How to change the hotkey

1. Right-click the tray icon, choose **Change hotkey...**
2. Press the new combination (at least one of Ctrl, Alt, Shift, Win, plus one key).
3. The app refuses an empty combination and any combination another program
   already owns, and says so in the window. A good combination is saved and
   active at once — no restart.
4. `Esc` or the window close button cancels.

## Files

- Config: `%APPDATA%\SleepToggle\config.json` — `hotkey`, `start_with_windows`,
  `last_state`.
- Log: `%APPDATA%\SleepToggle\sleep-toggle.log` — one line per state change and
  hotkey change, with timestamps (the app's liveness signal).
- Program: `dist\SleepToggle\SleepToggle.exe` after a build (a folder build;
  measured 0.6 s from a cold start to the tray icon on this machine).

`last_state` records the state you last chose, but a new process always starts
with sleep allowed. A stale "blocked" record never takes effect.

## Build

```
build.bat
```

It creates `.venv`, installs PyInstaller, draws the icons, and produces
`dist\SleepToggle\SleepToggle.exe`. `--onedir` is used on purpose: onefile
unpacks into `%TEMP%` on every launch and costs seconds of startup. Nothing but
the standard library is bundled, so the folder is about 12 MB.

## Remove the app completely

1. Right-click the tray icon, untick **Start with Windows** (removes the Run
   entry), then choose **Quit**.
2. Delete the program folder (`dist\SleepToggle`, or the copy you placed
   elsewhere).
3. Delete `%APPDATA%\SleepToggle` (config and log).

Windows needs no other cleanup: no service, no scheduled task, no power setting
change and no registry power key is ever written by this app.

## Note on antivirus

PyInstaller executables are sometimes flagged as unrecognised by SmartScreen.
That is a packaging trait, not malware. If it happens, add the program folder
as a targeted exclusion — never turn protection off system-wide.
