# SleepToggle 1.2.0

A small desktop tool that stops the machine from going to sleep while you need
it awake, and returns to normal sleep when you switch it off. Ready-made
packages are built for Windows, Linux, and Mac. You do not need Python or a
compiler to use them.

- Repository: <https://github.com/niko-vr/sleep-toggle>
- Default hotkey: `Ctrl+Alt+S` — press it once to stop sleep, press it again to
  let the machine sleep again.

## Download

Open the latest release,
<https://github.com/niko-vr/sleep-toggle/releases/latest>, and take the package
for your system:

| System | File | How to start |
|---|---|---|
| Windows 64-bit | `SleepToggle-windows.zip` | Unzip the folder, then run `SleepToggle.exe` inside it. The whole folder is needed. |
| Linux 64-bit | `SleepToggle-linux-amd64.deb` or `SleepToggle-linux-x86_64.tar.gz` | Install the `.deb`, or unpack the tarball and run `SleepToggle`. |
| Mac (Apple Silicon) | `SleepToggle-macos.zip` | Unzip, then open `SleepToggle.app`. If Gatekeeper blocks an unsigned app, right-click the app and choose Open. |

A pull request or a manual **Actions** run also keeps those packages as build
artifacts. A `v*` tag attaches them to the GitHub release.

## What it does

- Two states: **sleep allowed** and **sleep blocked**.
- The app starts in *sleep allowed*. Nothing changes until you press the hotkey
  or the Block sleep button, and a start at login does not switch the block on
  by itself.
- The block is held by the running process. Quit the app and the machine sleeps
  as usual.

### Windows

- Blocked is a `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED |
  ES_DISPLAY_REQUIRED)` request. No `powercfg` call for idle sleep, no registry
  power key.
- The tray icon shows the state: dim moon = sleep allowed, amber sun = sleep
  blocked.
- While blocked, new top-level windows are hidden, and a closed lid does not
  sleep the machine when Windows allows the power-scheme change.
- One instance only.

The rest of the Windows tray, lid, and window-hiding behaviour is unchanged
from 1.1.0. See the Windows sections below.

### Linux

- The Linux build is a small window with **Block sleep** / **Allow sleep**, the
  same hotkey, optional start at login (`~/.config/autostart`), and optional
  hiding of new windows.
- Sleep is blocked with the strongest method the session allows:
  1. `systemd-inhibit` for idle, sleep, and lid switch, when logind is running.
  2. The session D-Bus ScreenSaver or PowerManagement inhibit, when that
     service is on the bus.
  3. The X11 screensaver: blanking off, plus a periodic reset while blocked.
- A closed lid is held only when logind accepts `handle-lid-switch`. If the
  session has no logind (some containers and this project's Linux check VM),
  idle blanking can still be held through X11, and the window says the lid is
  not covered.
- Window hiding works on X11 when `xdotool` is installed. Wayland compositors
  generally do not let one app hide another app's windows, so that switch does
  nothing there. Sleep blocking itself still runs.
- Config and log: `~/.config/SleepToggle/`.

### Mac

- The Mac build is `SleepToggle.app`, a small window with the same toggle and
  hotkey, plus optional start at login.
- Idle sleep and display sleep are held with `IOPMAssertionCreateWithName`
  (`PreventUserIdleSystemSleep` and `PreventUserIdleDisplaySleep`), the same
  kind of request `caffeinate` uses. If that call fails, the app starts
  `caffeinate -dims` instead.
- A closed lid still sleeps unless an external display is attached. macOS does
  not give a normal app a lid-close override.
- Hiding other apps' windows needs Accessibility permission and is not turned
  on by this build. The sleep toggle does not need that permission.
- Config and log: `~/Library/Application Support/SleepToggle/`.

## Windows: blocked state

While the Windows block is on, three things happen together:

1. **Idle sleep is blocked** — the execution-state request above.
2. **New windows are hidden** — see below. This has its own switch.
3. **A closed lid does not sleep the machine** — see below.

## Window hiding (Windows)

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

## Closed lid (Windows)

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

`Ctrl+Alt+S` — works whatever window has focus, no admin rights. On Linux the
hotkey needs an X11 display. On Mac it uses a Carbon hotkey and does not need
Accessibility permission.

## Windows menu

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

## How to change the hotkey (Windows)

1. Right-click the tray icon, choose **Change hotkey...**
2. Press the new combination (at least one of Ctrl, Alt, Shift, Win, plus one key).
3. The app refuses an empty combination and any combination another program
   already owns, and says so in the window. A good combination is saved and
   active at once — no restart.
4. `Esc` or the window close button cancels.

Linux and Mac builds keep the default hotkey. Change it by editing `hotkey` in
the config file and restarting the app.

## Files

Windows:

- Config: `%APPDATA%\SleepToggle\config.json`
- Log: `%APPDATA%\SleepToggle\sleep-toggle.log`
- Program: `dist\SleepToggle\SleepToggle.exe` after a build

Linux:

- Config: `~/.config/SleepToggle/config.json`
- Log: `~/.config/SleepToggle/sleep-toggle.log`
- State: `~/.config/SleepToggle/state.txt` (`blocked` or `allowed`)

Mac:

- Config: `~/Library/Application Support/SleepToggle/config.json`
- Log: `~/Library/Application Support/SleepToggle/sleep-toggle.log`
- State: `~/Library/Application Support/SleepToggle/state.txt`

`last_state` records the state you last chose, but a new process always starts
with sleep allowed. A stale "blocked" record never takes effect.

## Build

End users should download a package. These commands are for maintainers.

Windows (Python on Windows):

```
build.bat
```

Linux:

```
sh build.sh
```

Mac:

```
sh build_mac.sh
```

GitHub Actions: `.github/workflows/build.yml` builds all three systems.

- A push of a `v*` tag builds the packages and attaches them to the release.
- A pull request or a manual run keeps the packages as build artifacts and
  makes no release.
- The workflow makes no tag and no version bump. Do both by hand before a
  release.

## Remove the app completely

Windows:

1. Right-click the tray icon, untick **Start with Windows**, then choose **Quit**.
2. Delete the program folder.
3. Delete `%APPDATA%\SleepToggle`.

Linux: quit the app, remove the package or the unpacked folder, delete
`~/.config/SleepToggle` and `~/.config/autostart/sleeptoggle.desktop`.

Mac: quit the app, delete `SleepToggle.app`, delete
`~/Library/Application Support/SleepToggle` and
`~/Library/LaunchAgents/com.nikovr.sleeptoggle.plist` if start at login was on.

## Note on antivirus and Gatekeeper

PyInstaller executables are sometimes flagged as unrecognised by SmartScreen.
That is a packaging trait, not malware. If it happens, add the program folder
as a targeted exclusion — never turn protection off system-wide.

The Mac app is unsigned. The first open may need right-click → Open.
