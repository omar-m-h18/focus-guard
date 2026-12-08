# Focus Guard

**Offline, privacy-first task-drift monitor for Linux/X11.**

Focus Guard runs **100% locally** on your machine with **zero network access, zero telemetry, and no cloud or ML model** — just deterministic rules, lightweight math, and plain-English `"Why?"` explanations for every verdict at ~20 MB RSS.

- **Zero network by design**: no `socket`, `urllib`, `http`, or `requests` imports anywhere in the codebase. Your window titles, process names, working directories, and logs never leave `~/.local/state/focus-guard/`.
- **Low-overhead & deterministic**: built with Python 3.12 stdlib + GTK3 (`python3-gi`), sampling at ~milliseconds per second (~20 MB RSS) so it runs comfortably even on older hardware.
- **Explainable `"Why?"` verdicts**: every sample produces a human-readable reason (matched goal keyword, app alias, distraction keyword, or custom trust/flag rule) instead of an opaque score.

---

## 60-Second Quickstart

**1. Install system dependencies (Debian / Ubuntu):**

```bash
sudo apt install x11-utils wmctrl libnotify-bin pulseaudio-utils \
  sound-theme-freedesktop zenity libxss1 procps \
  python3-gi gir1.2-gtk-3.0 gir1.2-notify-0.7
```

> **Note:** An active **X11** session (`DISPLAY=:0.0`) is required; Wayland is unsupported.

**2. Run directly from the repository (no Python install required):**

- **GUI**: `./launch.sh` (raises an existing window via `wmctrl` if already running, and surfaces missing `python3` or `python3-gi` graphically)
- **CLI**: `./focus-guard start --task "python terminal focus"`

---

## Install Options

Focus Guard uses zero third-party Python dependencies (`dependencies = []` in `pyproject.toml`), relying on Python 3.12+ stdlib and system `python3-gi`.

### Easy Install

- **Debian / Ubuntu / Mint (`.deb`)**: download the `.deb` package from [GitHub Releases](https://github.com/omar-m-h18/focus-guard/releases) and install it:
  ```bash
  sudo apt install ./focus-guard_<ver>_all.deb
  ```
- **Arch / CachyOS**: build and install with `makepkg`, or install dependencies and run `./install.sh`:
  ```bash
  cd packaging/arch && makepkg -si
  ```
  ```bash
  sudo pacman -S --needed python python-gobject gtk3 libnotify xorg-xprop xorg-xwininfo wmctrl libpulse sound-theme-freedesktop zenity libxss procps-ng
  ./install.sh
  ```
- **Universal Linux**: install the system dependencies for your distro, then run:
  ```bash
  ./install.sh
  ```

### Desktop Launcher (`.desktop`)

```bash
cp focus-guard.desktop ~/Desktop/
chmod +x ~/Desktop/focus-guard.desktop
gio set ~/Desktop/focus-guard.desktop metadata::trusted true
cp focus-guard.desktop ~/.local/share/applications/
```

*(The `~/.local/share/applications/` copy does not require `+x`.)*

### Package Install (`pipx`)

Install with `--system-site-packages` so the GUI can import system `gi`:

```bash
pipx install --system-site-packages .
```

### Editable Virtualenv (`.venv`)

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e .
```

Both `pipx` and `.venv` installs provide the `focus-guard` (CLI) and `focus-guard-gui` (GTK3 GUI) entry points.

---

## System Pipeline

```mermaid
flowchart LR
    S["signals.py<br/>X11 window, /proc, URL, libXss idle"] --> M["matcher.py<br/>Task tokens, RuleStore, Evaluator"]
    M --> D["detector.py<br/>Grace-period state machine"]
    D --> P["state.py<br/>state.json + log.jsonl"]
    D --> N["notifier.py<br/>Notify 0.7 / notify-send + bell"]
    P --> C["CLI<br/>status, log, summary"]
    D --> G["GTK3 GUI + Tray<br/>Hero card, Why?, Break 5m, Rules"]
```

1. **Signal collection (`signals.py`)**: reads the active X11 window ID, title (`WM_NAME` / `_NET_WM_NAME`), `WM_CLASS`, `_NET_WM_PID`, process name (`/proc/<pid>/comm`, falling back to `/proc/<pid>/cmdline` when `comm` is truncated at 15 bytes) and working directory (`/proc/<pid>/cwd`), any `http(s)://` URL in the title, and input idle time (`idle_ms` via XScreenSaver `libXss`).
2. **Rule evaluation (`matcher.py`)**: parses your goal into stopword-filtered tokens (`Task`), applies persistent user rules (`RuleStore`) first, then built-in distraction keywords and multi-signal/alias matching (`Evaluator`), returning `on_task` plus a plain-English `reason`.
3. **Grace-period state machine (`detector.py`)**: transitions `on_task` → `grace` → `strayed` after continuous off-task seconds reach `grace_sec` (default `30 s`), firing an alert with escalating urgency (`normal` on the first alert, `critical` on repeated alerts) and recovering to `on_task` after `2` consecutive on-task samples (`recover_samples=2`).
4. **Persistence (`state.py`)**: atomically updates `~/.local/state/focus-guard/state.json`, holds a single-instance `fcntl.flock` lock (`focus-guard.lock`), and appends events to `~/.local/state/focus-guard/log.jsonl` (rotating to `log.jsonl.1` at 1 MiB).
5. **Surfacing (`notifier.py`, `cli.py`, `gui.py`)**: sends optional actionable desktop notifications via `Notify 0.7` (`Trust this app` / `Snooze 5m` buttons, falling back to `notify-send`) and sound alerts (`paplay` / `pw-play` / `canberra-gtk-play`), serves CLI reports, and drives the GTK3 desktop window + optional system tray.

Idle time over `30 s`, missing active windows (`0x0`), and focusing the Focus Guard GUI window itself are automatically skipped/paused so they do not trigger false drift alerts.

---

## CLI Usage

```bash
focus-guard start --task "python terminal focus" [--interval 1] [--grace 30] [--notify] [--sound]
focus-guard status [--json]
focus-guard log [--file PATH] [--follow] [--tail] [--lines N]
focus-guard summary [--days N] [--week] [--file PATH] [--json]
focus-guard rules {list,trust,flag,remove}
```

- **`start`**: monitors the active X11 window every `--interval` seconds (default `1.0`) with `--grace` seconds continuously off-task before alerting (default `30.0`; `--hyst` is accepted as an alias). Alerts default to **off** in CLI mode; pass `--notify` for desktop notifications and/or `--sound` for the alert bell.
- **`status`**: prints a plain-English snapshot (`Status`, `State`, `Window`, `Process`, `Why`, `Idle`, `Alert`, `Last updated`) from `~/.local/state/focus-guard/state.json`, or raw JSON with `--json`.
- **`log`**: prints `~/.local/state/focus-guard/log.jsonl` (or `--file PATH`). Use `--tail` (with `--lines` / `-n`, default `10`) for recent entries or `--follow` to stream live via `tail -f`.
- **`summary`**: aggregates `log.jsonl` (including rotated `log.jsonl.1`) over the trailing `--days` (default `1`) or `--week` (`7` days). Outputs focus rate (`%`), focused time, off-task time, longest streak, alert count, and top distractions — or raw JSON with `--json`.
- **`rules`**: manages persistent user rules in `~/.local/state/focus-guard/rules.json`:
  - `rules list` — show all saved rules
  - `rules trust <app>` — trust an app process name or `WM_CLASS`
  - `rules flag <app>` — flag an app process name or `WM_CLASS` as a distraction
  - `rules remove <kind> <value>` — remove a rule from `trusted_apps`, `flagged_apps`, `trusted_keywords`, or `flagged_keywords`

---

## Desktop GUI

Launch via `focus-guard-gui`, `./launch.sh`, or:

```bash
python3 -m focus_guard.gui [--task "..."] [--interval 1] [--grace 30] [--sound] [--no-notify]
```

In GUI mode, desktop notifications default to **on** (disable at startup with `--no-notify` or toggle in-app) and sound alerts default to **off** (enable with `--sound` or toggle in-app).

### GUI Features

- **Hero-first layout & `"Why?"` explanation**: the top Hero status card displays live state (`ON TASK`, `OFF TASK`, `DISTRACTED`, `PAUSED`, `IDLE — PAUSED`, `SNOOZED`, or `NO ACTIVE WINDOW`), active window/process, a live grace-countdown bar, a persistent drift alert banner when strayed, and the plain-English `"Why?"` reason.
- **Goal input & `Quick start:` presets**: enter any plain-English goal in **What are you working on?** + **Set Goal** (`Enter`), or click one-click presets: **Coding** (`python code terminal`), **Writing** (`writing docs notes`), **Studying** (`studying reading research`), or **Terminal** (`terminal shell cli`).
- **One-click rule management**: click **Trust this app** (dynamically labeled `Trust "<app>"`) or **Flag as distraction** (`Flag "<app>"`) for the last external window, or open **Manage rules…** to inspect and remove saved app/keyword rules.
- **5-minute auto-resuming break (`Break 5m`)**: pauses drift evaluation for 5 minutes (`SNOOZED (5m 00s)` countdown) and automatically resumes monitoring when the timer expires (or click **End Break** early).
- **Daily summary (`Daily summary…`)**: opens a modal dialog displaying both the 1-day and 7-day focus summaries computed from `log.jsonl`.
- **Escalating nudges & actionable notifications**: repeated strays escalate notification urgency (`normal` → `critical`), and `Notify 0.7` notifications include **Trust this app** and **Snooze 5m** action buttons.
- **Live alert controls**: toggle **Pause monitoring** / **Resume monitoring**, **Notifications**, **Sound**, and **Nudge delay:** (`15s`, `30s`, `45s`, `60s`).
- **Collapsible activity log**: expand **Recent activity** to inspect recent samples and verdicts, or click **Clear history** to clear the view without resetting drift state.
- **Optional system tray**: uses `AyatanaAppIndicator3` when available (falling back to `Gtk.StatusIcon`). When a tray icon is active, closing the window hides it to the tray; the tray menu provides **Show / Hide Window**, **Pause / Resume**, **Break 5m / End Break**, and **Quit**.

### Keyboard Shortcuts & Mnemonics

- **Shortcuts**: `Ctrl+Q` quits, `Ctrl+L` focuses the goal entry, `Escape` (in the goal entry) reverts unsaved edits.
- **Mnemonics (`Alt+`)**: `Alt+W` (What are you working on?), `Alt+G` (Set Goal), `Alt+T` (Trust this app), `Alt+F` (Flag as distraction), `Alt+M` (Manage rules…), `Alt+Y` (Daily summary…), `Alt+P` / `Alt+R` (Pause / Resume monitoring), `Alt+B` (Break 5m / End Break), `Alt+N` (Notifications), `Alt+S` (Sound), `Alt+D` (Nudge delay), `Alt+A` (Recent activity), `Alt+C` (Clear history).

---

## How Detection Works

- **Stopword-aware goal parsing (`Task`)**: extracts lowercase alphanumeric keywords, stripping common stopwords (`am`, `doing`, `focus`, `for`, `goal`, `on`, `the`, `to`, `with`, etc.), falling back to all tokens if every word is a stopword.
- **Rule precedence (`RuleStore` + `Evaluator`)**:
  1. User-saved `flagged_apps` / `trusted_apps` / `flagged_keywords` / `trusted_keywords` (`~/.local/state/focus-guard/rules.json`).
  2. Built-in distraction keywords (`youtube`, `reddit`, `tiktok`, `instagram`, `twitter`, `netflix`, `twitch`, `facebook`, `9gag`) unless explicitly part of your current goal.
  3. Goal keyword matching across `WM_CLASS`, `proc`, `title`, `cwd`, and `url` (exact tokens, 3+ char prefixes, and `APP_ALIASES` such as `terminal`/`cli`/`shell`, `code`/`coding`/`programming`/`editor`, `browser`/`web`, `docs`/`writing`/`notes`).

---

## Project Layout

- `focus_guard/signals.py` — X11 / `/proc` / `libXss` signal collection
- `focus_guard/matcher.py` — `Task` parser, `RuleStore`, `Evaluator`, `APP_ALIASES`
- `focus_guard/detector.py` — grace-period state machine (`Detector`)
- `focus_guard/monitor.py` — shared `Monitor` orchestration (CLI + GUI)
- `focus_guard/state.py` — atomic `state.json`, `focus-guard.lock`, `log.jsonl` persistence
- `focus_guard/summary.py` — log reader and focus summary analytics
- `focus_guard/notifier.py` — `Notify 0.7` / `notify-send` + `paplay` / `pw-play` / `canberra-gtk-play` alerts
- `focus_guard/cli.py` — CLI (`start`, `status`, `log`, `summary`, `rules`)
- `focus_guard/gui.py` — GTK3 desktop window and optional system tray
- `focus-guard` / `launch.sh` / `focus-guard.desktop` — CLI, GUI, and desktop launchers
- `pyproject.toml` / `LICENSE` — PEP 621 package metadata and MIT License

---

## Development & Verification

```bash
python3 -m py_compile focus_guard/*.py
./scripts/check_constraints.sh
DISPLAY="" python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
