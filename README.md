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

## See it

Focus Guard runs natively on **Windows 10/11** (Qt6) and **Linux/X11** (GTK3).

<table>
  <tr>
    <td width="33%"><img src="assets/screenshots/hero.png" alt="Focus Guard hero card showing ON TASK with the goal 'python code terminal' and Why: Matched goal keyword 'code'"></td>
    <td width="33%"><img src="assets/screenshots/nudge-card.png" alt="Focus Guard drift nudge card over a neutral desktop showing youtube.com in firefox and three actions: Back to task, Trust this app, Take a 5m break"></td>
    <td width="33%"><img src="assets/screenshots/compact-hud.png" alt="Focus Guard in compact HUD mode showing only the goal row and status card"></td>
  </tr>
  <tr>
    <td align="center"><em>Hero status card on task</em></td>
    <td align="center"><em>Drift nudge card over the desktop</em></td>
    <td align="center"><em>Compact HUD (<code>Ctrl+M</code>)</em></td>
  </tr>
</table>

![Animated demo: the drift nudge card appears in the top-right of a neutral desktop, then disappears after choosing Back to task.](assets/screenshots/nudge-flow.gif)

---

## Why Focus Guard?

- **100% offline by design**: Zero `socket`, `urllib`, `http`, or `requests` imports anywhere in the codebase (enforced by CI). Window titles, process names, working directories, and logs never leave `~/.local/state/focus-guard/` on Linux (or `%LOCALAPPDATA%\focus-guard\` on Windows).
- **Lightweight & deterministic**: Linux builds purely on Python 3.12+ stdlib and system GTK3 (`python3-gi`); Windows uses PySide6 (Qt6) and `windows-toasts`. No Electron, no cloud, no ML models. Typical memory use is around 60 MB while monitoring.
- **Explainable `"Why?"` verdicts**: Every sample explains *why* you are on-task or off-task (matched goal keyword, app alias, built-in distraction, or custom rule) instead of showing an opaque score.

> **Requirements:** On Linux, an active **X11** session (`DISPLAY=:0.0`); Wayland-native windows are not supported, and startup exits with an Xorg guidance message (see [`docs/wayland.md`](docs/wayland.md)). On Windows, **Windows 10/11** (x64).

---

## Privacy

No account, no telemetry, no network code. Window titles, app names, rules, and logs stay in `~/.local/state/focus-guard/` on Linux or `%LOCALAPPDATA%\focus-guard\` on Windows. On Linux the state directory is kept owner-only (`0700`) and `log.jsonl` is written with `0600` permissions. The Updates button and Documentation/Issues links only open your browser; Tutorial, FAQ, Keyboard shortcuts, Changelog, and About are built in and work offline.

---

## Install

Download the installer for your computer. These links always serve the newest release (the full [Releases page](https://github.com/omar-m-h18/focus-guard/releases/latest) also has versioned files, wheel, and source archive):

| Your computer | Direct download |
|---|---|
| Windows 10 or 11 | [`FocusGuard-Setup.exe`](https://github.com/omar-m-h18/focus-guard/releases/latest/download/FocusGuard-Setup.exe) (recommended) |
| Ubuntu, Debian, or Mint | [`focus-guard_amd64.deb`](https://github.com/omar-m-h18/focus-guard/releases/latest/download/focus-guard_amd64.deb) |
| Arch Linux / CachyOS | Build from `packaging/arch` (terminal, advanced) |
| Other Linux distros | Use `install.sh` (terminal, advanced) |

### Windows 10 / 11 — easiest way

1. Download **[`FocusGuard-Setup.exe`](https://github.com/omar-m-h18/focus-guard/releases/latest/download/FocusGuard-Setup.exe)** and double-click it. No Python is needed.
2. If Windows shows **“Windows protected your PC”**, click **More info**, then **Run anyway**. This warning appears because the app is not code-signed yet.
3. The same link always downloads the newest installer; running it updates an existing install in place — no uninstall needed.
4. Follow the installer. **No administrator password is required.** You can leave the optional checkboxes unticked; they add a desktop shortcut, add the `focus-guard` command-line tool to your `PATH`, and start Focus Guard automatically (minimized in the system tray) when you sign in to Windows.
5. Click **Finish** — Focus Guard opens automatically. Later, open it from the **Start Menu → Focus Guard** (or the desktop shortcut if you chose one). Look for the shield icon in the system tray.
6. Enter what you are working on (or click **Coding**, **Writing**, **Studying**, or **Terminal**) and click **Set Goal**. Closing the window hides it to the system tray; use **Quit** in the tray menu (or `Ctrl+Q`) to stop it completely.

**Portable version (no installation):** Download [`FocusGuard-portable-win64.zip`](https://github.com/omar-m-h18/focus-guard/releases/latest/download/FocusGuard-portable-win64.zip), right-click it and choose **Extract All**, open the extracted `focus-guard` folder, and double-click **`focus-guard-gui.exe`**. This does not add Start Menu shortcuts, `PATH`, or auto-start — and your rules and logs still stay in `%LOCALAPPDATA%\focus-guard\`.

**Uninstall:** Open **Settings → Apps → Installed apps**, find **Focus Guard**, and click **Uninstall**. Your saved rules and logs remain in `%LOCALAPPDATA%\focus-guard\`; delete that folder if you also want them removed.

### Debian / Ubuntu / Mint (`.deb`)

Focus Guard requires an **X11** desktop session (Wayland-native windows are not supported; on Wayland, startup exits with a plain-language message asking you to pick Xorg). To check on GNOME, open **Settings → About → Windowing System**; if it says Wayland, choose an **Xorg/X11** session from the login screen menu.

1. Download **[`focus-guard_amd64.deb`](https://github.com/omar-m-h18/focus-guard/releases/latest/download/focus-guard_amd64.deb)** (the link always serves the newest version).
2. Open your **Downloads** folder, right-click some empty space, and choose **Open in Terminal**.
3. Run this command and enter your password if asked. `apt` automatically installs the GTK3 and X11 dependencies:

```bash
sudo apt install ./focus-guard_amd64.deb
```

4. Launch **Focus Guard** from your app menu, or run `focus-guard-gui` (or `focus-guard`) in a terminal.

<details>
<summary>Alternative: download and install with one terminal command</summary>

```bash
curl -LO https://github.com/omar-m-h18/focus-guard/releases/latest/download/focus-guard_amd64.deb
sudo apt install ./focus-guard_amd64.deb
```

</details>

### Arch Linux / CachyOS (`PKGBUILD`)

For Arch/CachyOS users comfortable with a terminal. Builds and installs natively, resolving `pacman` dependencies automatically (requires an X11 session):

```bash
git clone https://github.com/omar-m-h18/focus-guard.git
cd focus-guard/packaging/arch
FOCUS_GUARD_LOCAL=1 makepkg -si
```

> Release tags keep their original tree; the Arch source checksum in `packaging/arch/PKGBUILD` is refreshed on `main` right after each tag is published. Build from the `main` clone shown above (or a local checkout with `FOCUS_GUARD_LOCAL=1`); if you copy `PKGBUILD` from an older release tag and run it in remote mode, re-copy it from `main` first.

### Other Linux distros (`install.sh`)

For users comfortable with a terminal. Installs to `~/.local/bin` and `~/.local/share/applications` (no `sudo` required), checks for required system tools, and prints the dependency install command if anything is missing:

```bash
git clone https://github.com/omar-m-h18/focus-guard.git
cd focus-guard
./install.sh
# or start minimized in the tray when you sign in:
./install.sh --autostart
```

To remove later, run `./uninstall.sh` (also removes the autostart entry; preserves your saved rules, settings, and logs in `~/.local/state/focus-guard/`).

---

## Updating Focus Guard

Your rules and logs are stored separately from the app, so they are kept when you update.

- **Windows (installed):** Click **Updates** in Focus Guard — it opens the latest [FocusGuard-Setup.exe](https://github.com/omar-m-h18/focus-guard/releases/latest/download/FocusGuard-Setup.exe) download in your browser. Run the downloaded installer to update in place; no need to uninstall the old version first. Focus Guard closes during the upgrade and reopens when it finishes.
- **Windows (portable):** Click **Updates** in Focus Guard (portable builds download [`FocusGuard-portable-win64.zip`](https://github.com/omar-m-h18/focus-guard/releases/latest/download/FocusGuard-portable-win64.zip)), extract it over (or instead of) the old folder, and launch `focus-guard-gui.exe`. Your rules and logs stay in `%LOCALAPPDATA%\focus-guard\`.
- **Debian / Ubuntu / Mint:** Click **Updates** in Focus Guard to download the latest `focus-guard_amd64.deb` in your browser (or download it directly), then in your Downloads folder run `sudo apt install ./focus-guard_amd64.deb`. `apt` upgrades in place; reopen Focus Guard afterwards.
- **Other Linux distros:** **Updates** opens the [latest Releases page](https://github.com/omar-m-h18/focus-guard/releases/latest) so you can choose the right file; then use `install.sh` or your package workflow from the update section above.
- **Arch / `install.sh`:** Pull the latest repository changes, then rebuild with `FOCUS_GUARD_LOCAL=1 makepkg -si` (Arch) or re-run `./install.sh` (other distros). Reopen Focus Guard afterwards.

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
4. **Smart pauses**: Idle time `> 30s`, missing active windows (`0x0`), and focusing Focus Guard itself are skipped so they never cause false drift alerts. Idle/no-window pauses pause the grace/alert clock instead of resetting it: the countdown, strayed state, recovery samples, and repeat-alert backoff resume exactly where they left off, however long the pause lasted. A single `0x0`/idle flicker cannot restart or inflate the off-task clock.

---

## Desktop GUI

```bash
focus-guard-gui [--task "..."] [--interval 1] [--grace 30] [--sound|--no-sound] [--no-notify] [--minimized]
```

The desktop app is GTK3 on Linux and PySide6 (Qt6) on Windows; features and keyboard shortcuts are shared across both.

- **Settings**: the **Settings** popover groups **Alerts** (notifications, nudge card, sound, alert delay), **Startup** (**Close window hides to tray** toggle and an `Autostart: On/Off` status line with how to enable it), and **Tips & Help** (**Show first-run tips**, **Show tutorial**, and a pointer to the Help menu).
- **Saved settings & `--minimized`**: Focus Guard remembers your last applied goal (including presets), nudge delay, break duration, sound, notifications, and nudge-card toggle in `settings.json` in the state directory (`~/.local/state/focus-guard/` on Linux, `%LOCALAPPDATA%\focus-guard\` on Windows). Explicit CLI flags (`--task`, `--grace`, `--sound` / `--no-sound`, `--no-notify`) override saved values for that launch; `--grace` must be finite and ≥ 0, and a saved/custom delay such as `10s` is shown as its own selected nudge-delay value rather than being rounded to a preset. `--minimized` starts hidden in the system tray with monitoring active, and falls back to showing the window if no tray is available.
- **Resilience to disk problems**: a corrupt `settings.json` or `rules.json` is preserved as `<name>.corrupt-<UTC timestamp>` before defaults are used, so a later save cannot overwrite it. Rule changes are transactional and failed writes leave the previous rules intact. If settings cannot be saved, the change still applies for the session with a warning; if state/log writes fail, monitoring continues and the GUI shows a throttled warning (the CLI prints one warning to stderr).
- **Single-instance activation**: launching Focus Guard again while it is already running (including hidden in the tray after `--minimized` or autostart) asks the existing instance to present its window and exits quietly.
- **Autostart**: on Windows, ticking **Start Focus Guard automatically when signing in to Windows** in the installer runs `focus-guard-gui.exe --minimized`. On Linux, `./install.sh --autostart` writes `~/.config/autostart/focus-guard.desktop` running `focus-guard-gui --minimized`; `./uninstall.sh` removes it. The `.deb` and Arch packages do not enable autostart automatically.

- **Hero status card**: Live state pill (`READY`, `ON TASK`, `OFF TASK`, `DISTRACTED`, `PAUSED`, `SNOOZED`, `IDLE — PAUSED`, `NO ACTIVE WINDOW`), active window/process, color-coded grace/recovery bar, and plain-English `"Why?"` reason.
- **Version & About**: the window title and a selectable chip in the hero card show the running version (`v0.5.1`), and the hero card shows `Monitored Ns` elapsed since the first evaluated sample. **Help → About Focus Guard…** shows version, `Offline · no telemetry`, MIT License, data-folder path, **Copy diagnostics** (version, platform, UI, data folder only — no titles/rules/logs), **Open data folder**, Changelog, Documentation, Report an issue, and GitHub repository links.
- **Help menu (offline help hub)**: **Help** in the secondary bar opens **Tutorial…**, **FAQ…**, **Keyboard shortcuts…**, **Changelog…** (embedded release history, works offline), **Documentation** (opens README), and **About Focus Guard…**. **Show tutorial** is also in Settings.
- **Quit directly**: **Quit** in the primary control row (always visible, including Compact HUD) stops monitoring and exits Focus Guard cleanly, with the same path as `Ctrl+Q` / tray **Quit**. Closing the window still hides to the tray by default and now says `Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.`; turn off **Close window hides to tray** in **Settings → Startup** if you want the window close button to exit instead.
- **First-run tips**: a fresh launch shows a compact, dismissible **Three things to know** card (set a goal or pick a preset, closing hides to the tray while Quit/`Ctrl+Q` stops it, and the `Why?` line explains drift). **Got it** dismisses it (saved in `settings.json`); **Take the tour** opens the tutorial; the card also says `Find Tutorial, FAQ, and shortcuts under Help.` **Show first-run tips** in Settings brings it back and persists that choice, and the card is hidden in Compact HUD mode.
- **Guided tutorial & FAQ**: the optional 6-page tutorial (Set your goal; Read the status card; When you drift; Pause, break, and idle; Summary, rules, and log; Tray, quitting, and your data) never opens automatically. Re-open it from **Help → Tutorial…**, **F1**, the first-run card, or **Settings → Show tutorial**. Back/Next/Finish/Skip are keyboard accessible; Finish/Skip save `tutorial_completed_version` in `settings.json`; `Esc` closes without marking complete. **Help → FAQ…** answers common questions offline (drift, disabled Trust, pause vs break, tray/quit, privacy, data folder, Wayland, updating, alert settings, finding help).
- **Goal presets & live editing**: Enter any plain-English goal (`Enter` / `Set Goal`) or click **Coding**, **Writing**, **Studying**, or **Terminal**. Editing your goal mid-session preserves your current session counters. Re-applying the unchanged goal reports "Goal unchanged" without resetting drift timing; `Ctrl+L` focuses and selects the whole goal field; an empty field keeps **Set Goal** enabled with guidance but applying it changes nothing; `Esc` reverts unsaved edits and otherwise falls through to hide to tray. Quitting (Quit button, `Ctrl+Q`, tray Quit, or closing when **Close window hides to tray** is off) with an unapplied goal edit asks **Discard and quit / Cancel** first.
- **One-click rules & `Manage rules…`**: Trust or flag the active app in one click, or open **Manage rules…** to add/remove both app and keyword rules. The dialog has labelled, keyboard-accessible Type/Value controls, inline validation and a **Rules status** message for adds/removes/errors, accessible Remove buttons naming the rule kind and value, logical focus restoration after a rule is removed, and it preserves your scroll position. When a built-in distraction or flagged keyword is what blocks the current window, **Trust this app** is disabled and explains why (keyword rules outrank app trust); a **Trust keyword "…"** button appears next to it to add that keyword to `trusted_keywords` (and remove a matching `flagged_keywords` entry) in one click, or adjust the goal instead. After a Trust, Trust keyword, or Flag action, an **Undo** button appears in the secondary bar (also `Ctrl+Z`) to restore the previous rules — including moving an app back out of `flagged_apps` or undoing a trusted keyword; the undo is cleared once you change rules in **Manage rules…**.
- **Flexible breaks (`2m` / `5m` / `15m`)**: Pause drift detection for a timed break with automatic resume and a gentle end-of-break notification.
- **Feedback you can read at a glance**: the status line below the controls uses severity styling (info, success, warning, error) with an accessible severity description (not color alone); transient successes clear after about 5 seconds, while warnings/errors stay visible until you act.
- **Clear labels**: **Alert delay** (off-task seconds before an alert), **Focus summary…**, and **Clear activity log** (clears displayed log entries; totals and drift detection remain). The activity log shows a friendly empty state (and reminds Linux users that an X11/Xorg session is required) until entries appear.
- **Compact HUD mode (`Ctrl+M`)**: Collapses presets, settings, and activity log into a minimal status strip.
- **Focus summary (`Focus summary…`)**: a scrollable dialog with **Today** and **Last 7 days** sections showing Focus rate, Focused time, Off-task time, Longest streak, Alerts, and Top distractions as labelled rows (time-weighted, from the full retained rolling history: sparse state-change + 15 s heartbeat entries in compressed 1 MiB segments pruned at 7 days / 20 MB), a friendly empty state, and **Copy summary**.
- **Updates button**: Opens your browser to the right download for your platform — `FocusGuard-Setup.exe` for installed Windows builds, `FocusGuard-portable-win64.zip` for portable Windows builds, `focus-guard_amd64.deb` on Debian/Ubuntu/Mint-family Linux (`/etc/os-release` `ID`/`ID_LIKE`), and the GitHub Releases page on other Linux distributions — falling back to the GitHub Releases page if the direct link cannot be opened.
- **Drift nudge card**: When you stray past the grace period, Focus Guard shows an always-on-top card (top-right of the active monitor, without stealing keyboard focus) with the off-task duration, app/site label, reason, goal, and **Back to task**, **Trust this app**, and **Take a 5m break** actions. The card does not grab focus when it appears, but can be clicked or focused deliberately with `Ctrl+Shift+N`; its buttons are keyboard-operable (Enter/Space) with accessible names/descriptions. If a keyword block is driving the drift, **Trust this app** is disabled with a tooltip/accessible explanation because keyword rules outrank app trust. It hides automatically on recovery, pause, break, idle, or when you focus Focus Guard itself. Toggle it with **Show nudge card** in Settings.
- **Actionable notifications & tray**: The OS notification is a fallback when the nudge card is disabled or unavailable. Linux `Notify 0.7` and Windows (`windows-toasts`) alerts use clear drift copy, **Trust this app** / **Snooze** actions reflecting your selected break duration, and critical urgency escalation on Windows. The alert sound is on by default in the desktop GUI (`--no-sound` mutes it). The system tray (`AyatanaAppIndicator3` / `Gtk.StatusIcon` on Linux, `QSystemTrayIcon` on Windows) lets you minimize to tray.

### Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+L` | Focus and select the goal entry |
| `Ctrl+P` | Pause / Resume monitoring |
| `Ctrl+B` | Start / End timed break |
| `Ctrl+M` | Toggle Compact HUD mode |
| `Ctrl+Z` | Undo the last Trust or Flag rule change |
| `Ctrl+Shift+N` | Focus the drift nudge card when visible |
| `F1` | Open the tutorial (Help menu has Tutorial, FAQ, Keyboard shortcuts, Changelog, Documentation, About) |
| `Ctrl+Q` | Quit Focus Guard (asks first if the goal field has unapplied edits) |
| `Esc` | Revert unsaved goal edit → dismiss active nudge card → hide to tray |

The Windows Qt window also exposes matching `Alt` mnemonics across its main controls so keyboard and screen-reader users can reach every action without a mouse.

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
| `log` | Print the last 20 entries from the active `log.jsonl` (or `--all` across rotated `.N`/`.N.gz` segments, `-n N`, `--follow` via `tail -F`) |
| `summary` | Time-weighted focus rate, focused/off-task duration, longest streak, and top distractions |
| `rules` | Manage `trusted_apps`, `flagged_apps`, `trusted_keywords`, and `flagged_keywords` |

---

## Project Layout

| Path | Purpose |
|---|---|
| `focus_guard/signals.py` | Cross-platform signal collection entry point (window, process, URL, idle) |
| `focus_guard/wayland.py` | Linux Wayland session detection + plain-language Xorg guidance |
| `docs/wayland.md` | Wayland backend feasibility spike and no-go recommendation |
| `focus_guard/backends/linux_x11.py` | Linux X11 (`xprop`), `/proc`, `libXss` backend |
| `focus_guard/backends/win32.py` | Windows Win32 foreground-window, process, idle, notification, and lock backend |
| `focus_guard/matcher.py` | `Task` parser, `RuleStore`, `Evaluator`, `APP_ALIASES` |
| `focus_guard/detector.py` | Grace-period & backoff state machine (`Detector`) |
| `focus_guard/monitor.py` | Shared `Monitor` orchestration (CLI + GUI) |
| `focus_guard/state.py` | Atomic `state.json` writes, single-instance lock, bounded rotating/gzipped `log.jsonl` retention |
| `focus_guard/settings.py` | Persistent `settings.json` load/save/update with validation and atomic writes |
| `focus_guard/summary.py` | Log reader and time-weighted focus analytics |
| `focus_guard/notifier.py` | Linux `Notify 0.7` / `notify-send` + `paplay` / `pw-play` / `canberra-gtk-play` |
| `focus_guard/nudge.py` | UI-agnostic drift nudge copy (card + toast), app/site labels, and episode state |
| `focus_guard/nudge_gtk.py` | GTK3 always-on-top drift nudge card (Linux) |
| `focus_guard/nudge_qt.py` | Qt6/PySide6 always-on-top drift nudge card (Windows) |
| `focus_guard/icons.py` | Cross-platform runtime lookup for the shield icon family |
| `assets/icons/` | State-badge SVGs packaged into Linux icon themes and the Windows bundle |
| `assets/screenshots/` | README/landing page captures and nudge-flow demo GIF |
| `site/index.html` | Static product/AEO landing page draft with JSON-LD (hosting decided separately) |
| `focus_guard/cli.py` | CLI (`start`, `status`, `log`, `summary`, `rules`) |
| `focus_guard/gui.py` | GTK3 desktop window (Linux), Compact HUD, dialogs, nudge card, and system tray; dispatches to `gui_win` on Windows |
| `focus_guard/gui_win.py` | PySide6 (Qt6) desktop window (Windows), tray, nudge card, and toast integration |
| `focus_guard/help_content.py` | In-app Tutorial pages, FAQ, keyboard shortcuts, and help links (Help menu / `F1`) |
| `focus_guard/changelog.py` | In-app release history shown by **Help → Changelog…** and About |
| `focus_guard/diagnostics.py` | Version, platform, data folder, autostart status, and redacted Copy diagnostics |
| `docs/workflow.md` | Development, documentation, and release workflow playbook (start here to contribute) |
| `docs/decisions.md` | Append-only engineering decision log |
| `packaging/build-deb.sh` | Builds `dist/focus-guard_<ver>_all.deb` |
| `packaging/arch/PKGBUILD` | Arch / CachyOS package definition |
| `packaging/win/` | PyInstaller spec (`focus-guard-gui.exe` + `focus-guard.exe`) and Inno Setup per-user installer |
| `install.sh` / `uninstall.sh` | Non-root user installer & uninstaller (Linux) |

---

## Development & Run from Source

```bash
# Run the desktop app / CLI directly from a checkout (Linux)
./launch.sh
./focus-guard start --task "python terminal focus"
python3 -m focus_guard.gui --task "python coding"  # dispatches to PySide6 on Windows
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

### Verification

See [`docs/workflow.md`](docs/workflow.md) for the complete change/release workflow
(documentation update matrix, release bump checklist, tag/asset/checksum steps) and
[`docs/decisions.md`](docs/decisions.md) for why decisions were made.

```bash
# Linux
python3 -m py_compile focus_guard/*.py focus_guard/backends/*.py
./scripts/check_constraints.sh
DISPLAY="" python3 -m unittest discover -s tests -v

# Windows (PySide6 GUI tests are skipped on Linux unless PySide6 is installed)
pip install -e ".[win]"
python -m py_compile focus_guard/*.py focus_guard/backends/*.py
python -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
