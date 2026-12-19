# Changelog

All notable changes to **Focus Guard** are documented in this file.

## [Unreleased]

### Added
- **Drift nudge card** on Linux (GTK3) and Windows (Qt6): an always-on-top, non-focus-stealing card appears on confirmed drift with the off-task duration, app/site label, reason, goal, and **Back to task / Trust this app / Take a Xm break** actions. It hides on recovery, pause, break, idle, self-focus, and shutdown, and re-shows on repeat alerts with a **Show nudge card** Settings toggle. Shared copy and episode state live in `focus_guard/nudge.py` (`nudge_gtk.py` / `nudge_qt.py`).
- **Upgraded alert notifications**: focus-guard notifications now use drift-specific titles/bodies (`Focus Guard — You've drifted` / `Still off task`), app/site labels instead of raw window titles, and a Snooze action reflecting the selected break duration. Windows toasts map critical urgency to the `Important` scenario instead of discarding it.
- **Updates button** in both the GTK3 and PySide6 GUIs opens the GitHub Releases page in the default browser (no network code in Focus Guard).
- Plain-language install instructions and an **Updating Focus Guard** section in README and release notes.
- AUR packaging metadata (`.SRCINFO` and release tarball checksum) and WinGet manifests for `v0.2.0`.

### Fixed
- **Windows foreground detection** no longer reports `explorer.exe` after launching Focus Guard from the Start menu, taskbar, desktop, Alt+Tab, or search. Explorer shell/overlay windows are ignored, real File Explorer windows remain detectable, and Win32 calls now declare explicit 64-bit-safe `argtypes`/`restype` prototypes.

### Changed
- Desktop GUI sound alerts default to on (`--no-sound` mutes them); CLI `start` defaults remain notify/sound off. The OS notification is now the fallback when the nudge card is disabled or cannot be shown.
- Linux `Notify 0.7` drift notifications use the `focus-guard` app icon instead of the generic `appointment-soon` icon.
- Windows upgrades now close Focus Guard cleanly through Restart Manager (registers for application restart, handles session-end close requests, and exits the event loop instead of hiding to tray).
- Inno Setup installer explicitly enables `CloseApplications` and `RestartApplications`.
- CI runs only the Linux test job; Windows release packaging remains on `windows-latest`.

## [0.2.0] - 2026-12-18

Cross-platform Windows support on top of the 0.1.0 Linux/X11 release.

### Windows Support
- **Platform backend layer (`focus_guard/backends/`)**: Selects the Linux/X11 backend (`linux_x11.py`) or Win32 backend (`win32.py`) at runtime. The Windows backend reads the foreground window, process metadata (including UWP child-process resolution), and idle time through Win32 APIs, and uses a named-mutex single-instance lock.
- **PySide6 Windows GUI (`focus_guard/gui_win.py`)**: Qt6 port of the GTK3 app with the same Hero status card, plain-English `"Why?"` verdicts, goal presets, trust/flag rules, breaks, Compact HUD, daily summary, and `QSystemTrayIcon` tray. Thread-safe Qt signals bridge background sampling and `windows-toasts` callbacks.
- **Windows notifications & packaging**: Native toast notifications (`windows-toasts`) with fallback, PyInstaller bundle (`focus-guard-gui.exe` + `focus-guard.exe`), portable ZIP, and Inno Setup per-user installer with optional desktop shortcut, CLI on `PATH`, and launch-at-sign-in.
- **Cross-platform CI & releases**: Added a `windows-latest` test job (`QT_QPA_PLATFORM=offscreen`) and Windows release artifact builds published alongside the Linux `.deb`, wheel, and sdist on GitHub Releases.
- **Windows-safe tests and helpers**: Added Win32 backend and PySide6 GUI test suites, SIGBREAK-safe CLI tests, and cross-platform path handling.

### Fixes & Cleanup
- Fixed invalid GTK3 CSS property in stylesheet.
- Removed unverified memory-usage claim from README.

## [0.1.0] - 2026-12-09

Initial release of Focus Guard, an offline, privacy-first task-drift monitor for Linux/X11.

### Core Features
- **Offline X11 & Process Signal Collection (`signals.py`)**: Reads active window ID, title (`WM_NAME` / `_NET_WM_NAME`), `WM_CLASS`, `_NET_WM_PID`, `/proc/<pid>/comm` (with `/proc/<pid>/cmdline` fallback for 15-byte `comm` truncation), `/proc/<pid>/cwd`, URLs in window titles, and user idle time via `libXss` (`XScreenSaverQueryInfo`).
- **Deterministic Goal Matching & Rules (`matcher.py`)**: Stopword-aware `Task` tokenization, `APP_ALIASES` expansion, 3+ character prefix matching, built-in distraction keywords, and persistent user rules (`RuleStore` in `~/.local/state/focus-guard/rules.json`).
- **Monotonic Grace-Period State Machine (`detector.py`, `monitor.py`)**: Shared `Monitor` loop driving `on_task` → `grace` → `strayed` transitions with configurable grace delay, `recover_samples=2`, idle auto-pause (>30s), missing-window (`0x0`) preservation, and GUI self-focus ignoring.
- **Atomic Persistence & Single-Instance Lock (`state.py`, `summary.py`)**: Atomic `state.json` writes, `fcntl.flock` lock (`focus-guard.lock`), `log.jsonl` append with 1 MiB rotation (`log.jsonl.1`), and multi-day focus analytics.
- **Full CLI (`cli.py`)**: `start`, `status` (`--json`), `log` (`--tail`, `--follow`), `summary` (`--days`, `--week`, `--json`), and `rules` (`list`, `trust`, `flag`, `remove`).

### UI/UX & Product Sense
- **Hero-First GTK3 Window (`gui.py`)**: Prominent Hero status card with live state, active window/process context, and plain-English `"Why?"` explanation for every verdict.
- **Zero-Friction Onboarding & Presets**: Plain-English goal entry with `Quick start:` presets (`Coding`, `Writing`, `Studying`, `Terminal`) and `Escape` revert / `Ctrl+L` focus / `Ctrl+Q` quit shortcuts plus `Alt+` mnemonics.
- **Actionable Rule & Break Controls**: One-click `Trust "<app>"` / `Flag "<app>"` buttons, `Manage rules…` dialog, 5-minute auto-resuming `Break 5m` snooze (`End Break`), `Daily summary…` modal (1-day & 7-day breakdown), live `Nudge delay` selector (`15s`–`60s`), and collapsible `Recent activity` log.
- **Escalating Nudges & System Tray (`notifier.py`, `gui.py`)**: `Notify 0.7` notifications escalating from `normal` to `critical` urgency with `Trust this app` and `Snooze 5m` action buttons (`notify-send` fallback), sound alerts (`paplay` / `pw-play` / `canberra-gtk-play`), and optional `AyatanaAppIndicator3` / `Gtk.StatusIcon` system tray.

### Visual Design
- **State-Coded Visual Hierarchy**: Distinct visual treatments on the Hero card for `ON TASK`, `OFF TASK`, `DISTRACTED`, `PAUSED`, `IDLE — PAUSED`, `SNOOZED`, and `NO ACTIVE WINDOW`, paired with a live grace-countdown bar and persistent drift banner.
- **Custom Icon**: Added crisp 48x48 vector shield/target application icon (`assets/focus-guard.svg`).

### Packaging & Automation
- **Debian / Ubuntu Packaging**: Added `packaging/build-deb.sh` to build `dist/focus-guard_<version>_all.deb`.
- **Arch / CachyOS Packaging**: Added `packaging/arch/PKGBUILD` supporting local repo and GitHub release tarball builds.
- **User Installer**: Added non-sudo `install.sh` and `uninstall.sh` with multi-distro dependency checks (`apt`, `pacman`, `dnf`).
- **CI / Release Workflows**: Added `.github/workflows/ci.yml` and `.github/workflows/release.yml` for automated testing, constraint checks, package builds, `SHA256SUMS.txt`, and GitHub Releases.
