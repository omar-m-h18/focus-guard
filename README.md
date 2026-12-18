<p align="center">
  <img src="assets/focus-guard.svg" alt="Focus Guard" width="72" height="72" />
</p>

<h1 align="center">Focus Guard</h1>

<p align="center">
  <strong>Offline, privacy-first task-drift monitor for Linux/X11 and Windows 10/11.</strong><br/>
  Zero network access, zero telemetry, lightweight native GTK3 (Linux) or Qt6 (Windows) UI, and plain-English <em>"Why?"</em> explanations for every verdict.
</p>

<p align="center">
  <a href="https://github.com/omar-m-h18/focus-guard/releases"><img src="https://img.shields.io/github/v/release/omar-m-h18/focus-guard" alt="Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-blue.svg" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/platform-Linux%20(X11)%20%7C%20Windows-lightgrey.svg" alt="Linux X11 | Windows" />
</p>

---

## Why Focus Guard?

- **100% offline by design**: Zero `socket`, `urllib`, `http`, or `requests` imports anywhere in the codebase (enforced by CI). Window titles, process names, working directories, and logs never leave `~/.local/state/focus-guard/` on Linux (or `%LOCALAPPDATA%\focus-guard\` on Windows).
- **Lightweight & deterministic**: Linux builds purely on Python 3.12+ stdlib and system GTK3 (`python3-gi`); Windows uses PySide6 (Qt6) and `windows-toasts`. No Electron, no cloud, no ML models.
- **Explainable `"Why?"` verdicts**: Every sample explains *why* you are on-task or off-task (matched goal keyword, app alias, built-in distraction, or custom rule) instead of showing an opaque score.

> **Requirements:** On Linux, an active **X11** session (`DISPLAY=:0.0`); Wayland-native windows are not supported. On Windows, **Windows 10/11** (x64).

---

## Install

### Windows 10 / 11

**Installer (recommended):** Download `FocusGuard-Setup-0.2.0.exe` from [GitHub Releases](https://github.com/omar-m-h18/focus-guard/releases/latest) and run it. It installs per-user to `%LOCALAPPDATA%\Programs\Focus Guard` — no admin rights required — and offers optional desktop shortcut, CLI on `PATH`, and launch-at-sign-in tasks.

**Portable:** Download `FocusGuard-portable-win64.zip`, extract it, and launch `focus-guard-gui.exe` (or run `focus-guard.exe` from a terminal).

The Windows app has a native PySide6 (Qt6) GUI, system tray icon, and Windows toast notifications. Running from source requires Python 3.12+ and `pip install ".[win]"`.

### Debian / Ubuntu / Mint (`.deb`)

Download `focus-guard_0.2.0_all.deb` from [GitHub Releases](https://github.com/omar-m-h18/focus-guard/releases/latest) and install with `apt` (automatically installs all GTK3 and X11 dependencies):

```bash
curl -LO https://github.com/omar-m-h18/focus-guard/releases/latest/download/focus-guard_0.2.0_all.deb
sudo apt install ./focus-guard_0.2.0_all.deb
```

Launch from your app menu (**Focus Guard**) or run `focus-guard-gui` / `focus-guard` in a terminal.

### Arch Linux / CachyOS (`PKGBUILD`)

Build and install natively with `makepkg` (automatically resolves `pacman` dependencies):

```bash
git clone https://github.com/omar-m-h18/focus-guard.git
cd focus-guard/packaging/arch
FOCUS_GUARD_LOCAL=1 makepkg -si
```

### Any Linux Distro (`install.sh`)

Installs to `~/.local/bin` and `~/.local/share/applications` (no `sudo` required) and checks for required system tools:

```bash
git clone https://github.com/omar-m-h18/focus-guard.git
cd focus-guard
./install.sh
```

To remove later, run `./uninstall.sh` (preserves your saved rules and logs in `~/.local/state/focus-guard/`).

### Run Directly from Source

```bash
./launch.sh                                        # GTK3 desktop app (Linux)
./focus-guard start --task "python terminal focus" # CLI monitor
python3 -m focus_guard.gui --task "python coding"  # GUI (dispatches to PySide6 on Windows)
```

<details>
<summary>Alternative: pipx / virtualenv</summary>

Because `gi` (PyGObject) comes from system packages, pass `--system-site-packages`:

```bash
pipx install --system-site-packages git+https://github.com/omar-m-h18/focus-guard.git
```

Or in a local editable venv:

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e .
```

On Windows from a checkout:

```powershell
py -m venv .venv
.venv\Scripts\pip install -e ".[win]"
.venv\Scripts\focus-guard-gui
```

</details>

---

## How It Works

```mermaid
flowchart LR
    S["signals.py + backends/<br/>X11/proc/libXss or Win32"] --> M["matcher.py<br/>Task tokens, RuleStore, Evaluator"]
    M --> D["detector.py<br/>Grace-period state machine"]
    D --> P["state.py<br/>state.json + log.jsonl"]
    D --> N["notifier.py<br/>Notify 0.7 / toasts + bell"]
    P --> C["CLI<br/>status, log, summary"]
    D --> G["GTK3 / PySide6 GUI + Tray<br/>Hero card, Why?, Breaks, Rules"]
```

1. **Signal collection (`signals.py` + `backends/`)**: On Linux, reads active X11 window ID, title (`_NET_WM_NAME` / `WM_NAME`), `WM_CLASS`, `_NET_WM_PID`, process name (`/proc/<pid>/comm` with `/proc/<pid>/cmdline` fallback), working directory (`/proc/<pid>/cwd`), any `http(s)://` URL in the title, and input idle time via `libXss`. On Windows, reads the foreground window, process metadata, and idle time through Win32 APIs.
2. **Rule evaluation (`matcher.py`)**: Parses your goal into stopword-filtered tokens (`Task`) and evaluates in strict precedence:
   1. User `flagged_apps` and `flagged_keywords` (`rules.json` in the state directory)
   2. Built-in `DISTRACTION_KEYWORDS` (`youtube`, `reddit`, `tiktok`, `instagram`, `twitter`, `netflix`, `twitch`, `facebook`, `9gag`) unless explicitly in your goal or `trusted_keywords` — so trusting a browser still catches distracting sites
   3. User `trusted_apps` and `trusted_keywords`
   4. Goal keyword matching across `WM_CLASS`, `proc`, `title`, `cwd`, and `url` (exact tokens, 4+ char prefixes, and `APP_ALIASES` including `coding`, `writing`, `reading`, `studying`, `research`, `terminal`, `browser`)
3. **Grace-period state machine (`detector.py`)**: Transitions `on_task` → `grace` → `strayed` after continuous off-task time reaches `grace_sec` (default `30s`), sends escalating alerts (`normal` → `critical`, with backoff), and recovers to `on_task` after `2` consecutive on-task samples.
4. **Smart pauses**: Idle time `> 30s`, missing active windows (`0x0`), and focusing Focus Guard itself are skipped so they never cause false drift alerts.

---

## Desktop GUI

```bash
focus-guard-gui [--task "..."] [--interval 1] [--grace 30] [--sound] [--no-notify]
```

The desktop app is GTK3 on Linux and PySide6 (Qt6) on Windows; features and keyboard shortcuts are shared across both.

- **Hero status card**: Live state pill (`READY`, `ON TASK`, `OFF TASK`, `DISTRACTED`, `PAUSED`, `SNOOZED`, `IDLE — PAUSED`, `NO ACTIVE WINDOW`), active window/process, color-coded grace/recovery bar, and plain-English `"Why?"` reason.
- **Goal presets & live editing**: Enter any plain-English goal (`Enter` / `Set Goal`) or click **Coding**, **Writing**, **Studying**, or **Terminal**. Editing your goal mid-session preserves your current session counters.
- **One-click rules & `Manage rules…`**: Trust or flag the active app in one click, or open **Manage rules…** to add/remove both app and keyword rules.
- **Flexible breaks (`2m` / `5m` / `15m`)**: Pause drift detection for a timed break with automatic resume and a gentle end-of-break notification.
- **Compact HUD mode (`Ctrl+M`)**: Collapses presets, settings, and activity log into a minimal status strip.
- **Daily summary (`Daily summary…`)**: Displays time-weighted Today and 7-day focus rate, longest streak, and top distractions.
- **Actionable notifications & tray**: On Linux, `Notify 0.7` alerts include **Trust this app** and **Snooze** buttons; on Windows, native toast notifications (`windows-toasts`) are used. The system tray (`AyatanaAppIndicator3` / `Gtk.StatusIcon` on Linux, `QSystemTrayIcon` on Windows) lets you minimize to tray.

### Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+L` | Focus goal entry |
| `Ctrl+P` | Pause / Resume monitoring |
| `Ctrl+B` | Start / End timed break |
| `Ctrl+M` | Toggle Compact HUD mode |
| `Ctrl+Q` | Quit Focus Guard |
| `Esc` | Revert unsaved goal edit (in entry) or hide to tray |

---

## CLI Reference

```bash
focus-guard --version
focus-guard start --task "python terminal focus" [--interval 1] [--grace 30] [--notify] [--sound]
focus-guard status [--json]
focus-guard log [--file PATH] [--follow] [--tail] [--lines N] [--all]
focus-guard summary [--days N] [--week] [--file PATH] [--json]
focus-guard rules {list,trust,flag,trust-keyword,flag-keyword,remove}
```

| Command | Description |
|---|---|
| `start` | Monitor the active window on Linux/X11 or Windows (`--notify` / `--sound` default to off in CLI mode) |
| `status` | Show live status (checks PID liveness), current window, `"Why?"` reason, and alert state |
| `log` | Print the last 20 entries from `log.jsonl` (or `--all`, `-n N`, `--follow` via `tail -F`) |
| `summary` | Time-weighted focus rate, focused/off-task duration, longest streak, and top distractions |
| `rules` | Manage `trusted_apps`, `flagged_apps`, `trusted_keywords`, and `flagged_keywords` |

---

## Project Layout

| Path | Purpose |
|---|---|
| `focus_guard/signals.py` | Cross-platform signal collection entry point (window, process, URL, idle) |
| `focus_guard/backends/linux_x11.py` | Linux X11 (`xprop`), `/proc`, `libXss` backend |
| `focus_guard/backends/win32.py` | Windows Win32 foreground-window, process, idle, notification, and lock backend |
| `focus_guard/matcher.py` | `Task` parser, `RuleStore`, `Evaluator`, `APP_ALIASES` |
| `focus_guard/detector.py` | Grace-period & backoff state machine (`Detector`) |
| `focus_guard/monitor.py` | Shared `Monitor` orchestration (CLI + GUI) |
| `focus_guard/state.py` | Atomic `state.json`, lock, rotating `log.jsonl` |
| `focus_guard/summary.py` | Log reader and time-weighted focus analytics |
| `focus_guard/notifier.py` | Linux `Notify 0.7` / `notify-send` + `paplay` / `pw-play` / `canberra-gtk-play` |
| `focus_guard/cli.py` | CLI (`start`, `status`, `log`, `summary`, `rules`) |
| `focus_guard/gui.py` | GTK3 desktop window (Linux), Compact HUD, dialogs, and system tray; dispatches to `gui_win` on Windows |
| `focus_guard/gui_win.py` | PySide6 (Qt6) desktop window (Windows), tray, and toast integration |
| `packaging/build-deb.sh` | Builds `dist/focus-guard_<ver>_all.deb` |
| `packaging/arch/PKGBUILD` | Arch / CachyOS package definition |
| `packaging/win/` | PyInstaller spec (`focus-guard-gui.exe` + `focus-guard.exe`) and Inno Setup per-user installer |
| `install.sh` / `uninstall.sh` | Non-root user installer & uninstaller (Linux) |

---

## Development & Verification

```bash
# Linux
python3 -m py_compile focus_guard/*.py focus_guard/backends/*.py
./scripts/check_constraints.sh
DISPLAY="" python3 -m unittest discover -s tests -v

# Windows (PySide6 GUI tests run on windows-latest in CI)
pip install -e ".[win]"
python -m py_compile focus_guard/*.py focus_guard/backends/*.py
python -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
