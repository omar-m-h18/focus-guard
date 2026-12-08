# Changelog

All notable changes to **Focus Guard** are documented in this file.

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
