# Changelog

All notable changes to **Focus Guard** are documented in this file.

## [Unreleased]

### Added
- **One-click Trust keyword**: when a built-in distraction or flagged keyword blocks the window, both GUIs now show a contextual **Trust keyword "…"** button next to the disabled Trust button (`Trust _keyword` / `Trust &keyword`). Clicking it adds the keyword to `trusted_keywords`, removes any matching `flagged_keywords` entry, re-evaluates to ON TASK, and registers the action with **Undo** (`Ctrl+Z`). It is hidden when no keyword blocker is active.
- **Undo for Trust / Flag**: after a Trust this app or Flag as distraction click, both GUIs show a contextual **Undo** button in the secondary bar (and bind `Ctrl+Z`) that restores the rules snapshot from before the action, including reversing an opposite rule (`flagged_apps` ↔ `trusted_apps`). The undo is transactional (`RuleStore.restore`), cleared by any rule change in **Manage rules…**, and reports `Undone: …` / `Nothing to undo` / `Couldn't save rules — …`.

### Added
- **Unsaved-goal guard on Quit**: window **Quit**, `Ctrl+Q`, tray **Quit**, and closing the window when **Close window hides to tray** is off now ask **Discard and quit / Cancel** when the goal field has unapplied edits. Cancel (or `Esc`) keeps the window and text and shows `Unsaved goal — press Set Goal to apply or Esc to revert`; OS session-end/installer shutdown never prompts.

### Changed
- **Development workflow documented**: added `docs/workflow.md` — the single playbook covering the fresh-chat checklist, standard change workflow, documentation update matrix (repo + in-app), verification commands (including PySide6 staging for Qt tests), release bump checklist and 8-asset verification, post-tag Arch checksum rule, tag immutability, external-action rules, documentation map, and remaining roadmap. `AGENTS.md` now points to it and records the current state; `docs/decisions.md` gained `D-2026-12-26-workflow-and-docs`; README project layout/verification links it.

## [0.5.1] - 2026-12-26

### Added
- **Settings grouping + autostart status**: the Settings popover is grouped with **Alerts**, **Startup**, and **Tips & Help** headings, and shows an **Autostart: On/Off** status line (`diagnostics.autostart_enabled()` checks the XDG autostart file on Linux or `HKCU\...\Run\FocusGuard` on Windows, injectable for tests).
- **Session elapsed timer**: the hero card now shows `Monitored 0s` / `Monitored 1m` (elapsed time since the first evaluated sample, frozen until monitoring begins) beside the session summary.
- **Activity-log empty state**: when no activity entries exist yet, a short hint explains that Focus Guard logs changes while it monitors and that Linux needs an X11/Xorg session; it hides automatically once entries arrive and returns after **Clear activity log**.

- **Quit button in the window**: both GUIs now show a visible **Quit** button (`_Quit` / `&Quit`) in the primary control row — always visible, including Compact HUD — that runs the same clean shutdown as `Ctrl+Q` and tray Quit (stops monitoring, releases the single-instance lock, removes the tray). Tooltip/accessible name explain it.
- **`Close window hides to tray` setting** (default on, persisted as `close_to_tray` in `settings.json`): turn it off and the window close button quits Focus Guard cleanly instead of only hiding to the tray. Shown under **Settings → Startup** with a saved-change feedback message.
- **Clearer minimize-to-tray message**: `Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.`

### Changed
- **Quit guidance**: Tutorial page 6 and the tray/quit FAQ now mention the **Quit** button and the new setting; README lists both.
- **Qt clear mnemonic fix**: renamed `Clear &history` to `Clear activity &log` so the Qt mnemonic does not collide with `Show nudge c&ard` while matching the visible `Clear activity log` label (GTK `_Clear activity log` unchanged).

## [0.5.0] - 2026-12-24

### Added
- **Version visibility**: window title now includes the version (`Focus Guard 0.5.0 — Ready` / `focus-guard 0.5.0 — Ready`) and the hero card shows a selectable `v0.5.0` chip; version always comes from `focus_guard.__version__`.
- **Help menu in both GUIs**: **Help** (secondary bar) with **Tutorial…**, **FAQ…**, **Keyboard shortcuts…**, **Changelog…**, **Documentation**, and **About Focus Guard…**. Settings also has **Show tutorial** and a Help-location hint.
- **Tutorial (6 pages, never auto-opens)**: Set your goal, Read the status card, When you drift, Pause/break/idle, Summary/rules/log, Tray/quitting/data. Back/Next/Finish/Skip; Skip/Finish persist `tutorial_completed_version` in `settings.json`; `Esc` closes without marking complete. First-run **Three things to know** card now has **Take the tour** and the line `Find Tutorial, FAQ, and shortcuts under Help.`; `F1` opens the tutorial; Help → Tutorial and Settings → Show tutorial re-open it.
- **Offline FAQ dialog**: 10 Q&As (drift, Trust disabled, pause vs break, tray/quit, internet/privacy, data folder, Wayland, updating, alert settings, finding help again).
- **Keyboard shortcuts dialog**: lists Enter, Esc, Ctrl+L/P/B/M/Shift+N/Q, F1 from shared `help_content.SHORTCUTS` (Qt adds an F1 shortcut matching GTK).
- **In-app Changelog dialog**: embedded release history (0.5.0 plus 0.4.1, 0.4.0, 0.3.1, 0.2.0, 0.1.0) in `focus_guard/changelog.py`; accessible from Help → Changelog and About. Works offline.
- **About Focus Guard dialog**: name, selectable version, `Offline · no telemetry`, MIT License, data folder path, **Copy diagnostics** (version/platform/UI/data path only — never titles, rules, or logs), **Open data folder**, Changelog, Documentation, Report an issue, GitHub repository links.
- **Feedback severity styling**: feedback line shows info/success/warning/error styles (`fg-feedback-*`), accessible description names severity (not color-only), transient success/info messages auto-clear after 5 s, errors/warnings persist, timers cleaned on shutdown.
- **Focused summary dialog**: Today and Last 7 days as labelled metric rows (Focus rate, Focused time, Off-task time, Longest streak, Alerts, Top distractions), **Copy summary**, friendly empty state; shared helpers in `summary.py` (`summary_rows`, `summary_display_sections`, `summary_copy_text`).

### Changed
- **Clear label alignment**: `Nudge delay:` → **Alert delay**; `Daily summary…` → **Focus summary…**; `Clear history` → **Clear activity log** (feedback now `Activity log cleared (totals and drift state unchanged)`); related tooltips/accessible descriptions updated.
- **Updates tooltip/description** now match the resolved platform/install target (installer / portable ZIP / `.deb` / Releases page) via `session.resolve_updates_target()`.
- **New pure modules**: `focus_guard/help_content.py` (tutorial/FAQ/shortcuts/URLs), `focus_guard/diagnostics.py` (redacted diagnostics), `focus_guard/changelog.py` (embedded release notes); GUI routing uses them.
- **Docs**: added `docs/decisions.md` decision log; README/AGENTS updated for Help/Tutorial/FAQ/Changelog; landing-page footer links; no network imports added.

## [0.4.1] - 2026-12-24

### Fixed
- **GTK first-run tips restored blank**: when the app started with tips dismissed, **Show first-run tips** called `Gtk.Widget.show()` on the card whose children had never been shown, leaving it empty. `_sync_hint_visibility()` now calls `show_all()` so the restored card renders its labels and **Got it** button (verified against GTK 3.24).
- **Second GUI launch with a CLI monitor running** now reports `a CLI monitor (focus-guard start) is already running — stop it to open the GUI` and exits 1 instead of silently exiting 0 with no window. Running instances record `gui`/`cli` in `instance.kind` via `Monitor(instance_kind=...)`; GUI lock-held launches still request show and exit 0 when the holder is a GUI or unknown.
- **Updates button targets match the platform/install type**: Debian/Ubuntu/Mint-family Linux opens `focus-guard_amd64.deb`; other Linux distributions open the GitHub Releases page instead of downloading a `.deb` they cannot install; portable Windows builds (frozen runtime outside known install folders) open `FocusGuard-portable-win64.zip` instead of the installer.

### Changed
- **State/log privacy hardening**: on POSIX the state directory is kept owner-only (`0700`) and `log.jsonl` is created/updated with `0600` permissions (`_ensure_private_dir`, `os.open(..., 0o600)` + `fchmod` best-effort).
- **Offline constraint check hardened**: `scripts/check_constraints.sh` now uses an embedded Python AST scan (catching `from ... import`, aliases, and indented imports) instead of a line-anchored grep; interpreter falls back from `python3` to `python` for Git Bash.
- **Release workflow least privilege**: top-level permissions are now `contents: read`; only the `publish` job overrides to `contents: write`.
- **Show-request polling** reduced from 400 ms to 1000 ms on both GUIs to avoid unnecessary wakeups.
- **Docs**: README/AGENTS note that release tags keep their original tree and the Arch `PKGBUILD` source checksum is refreshed on `main` after each tag (use the `main` clone with `FOCUS_GUARD_LOCAL=1`, or re-copy the PKGBUILD from `main`).

## [0.4.0] - 2026-12-24

### Added
- **Stable direct download links (U0)**: the release workflow now publishes stable `FocusGuard-Setup.exe` and `focus-guard_amd64.deb` copies alongside the versioned assets (both listed in `SHA256SUMS.txt`), so `releases/latest/download/<name>` always serves the newest release. README and the landing page link directly to these; the **Updates** button now opens the platform download (`FocusGuard-Setup.exe` on Windows, `focus-guard_amd64.deb` on Linux) in your browser, falling back to the GitHub Releases page if the direct link cannot be opened.
- **Keyboard/accessibility & pause-clock hardening**: Windows/Qt controls now expose matching unique `Alt` mnemonics (goal, Set Goal, Compact, Pause/Resume, Break, Trust, Flag, Summary, Manage rules, Updates, Settings, Notifications, nudge card, Sound, delay, Show first-run tips, Recent activity, Clear history, Add rule); dynamic labels keep their `&`. Drift nudge cards no longer accept focus on appearance but can be clicked or focused with `Ctrl+Shift+N` (focuses Back to task), buttons have accessible names/descriptions, and `Esc` follows precedence: revert unsaved goal edit → dismiss active nudge card → hide to tray. Idle and no-active-window pauses now pause the detector clock instead of resetting it, preserving the grace countdown, strayed state, recovery samples, and repeat-alert backoff across long pauses; a single `0x0`/idle flicker can no longer restart or inflate off-task time.
- **Manage Rules dialog polish**: both GUIs now show a dialog-local accessible **Rules status** message for adds, removals, validation ("Enter a rule value" on empty input), and save errors; the add row has associated Type/Value labels and accessible names; Remove buttons name the rule kind and value; focus moves to the next/previous rule (or the value entry when none remain) after rebuild; and the list keeps its scroll position. Settings menus now include **Show first-run tips**, which restores the dismissed tips card and persists the choice (respecting Compact HUD).
- **Persistence failure handling**: corrupt `settings.json`/`rules.json` files (invalid JSON or non-object JSON) are preserved as `<name>.corrupt-<UTC timestamp>` (with numeric suffixes on collision) before defaults are used. Rule additions/removals are transactional and restore in-memory state on write errors; GUI trust/flag and Manage Rules actions show feedback instead of crashing, and CLI rule commands report save errors with exit 1. Invalid settings saves keep the live in-session change with a warning; state/log write failures no longer stop monitoring — GUIs show a throttled warning, the CLI prints one warning to stderr, `mark_stopped` failures are contained, and shutdown in `finally` can no longer mask an original error.
- **Goal-editing and nudge-delay parity**: both GUIs now reject invalid `--grace` values (NaN/inf/negative) before launch, normalize invalid constructor delays to 30 s, and display a saved/custom delay (such as `10s`) as its own selected nudge-delay choice instead of rounding to a preset. Qt re-applying the unchanged goal reports "Goal unchanged" without resetting drift timing; GTK Ctrl+L selects the whole goal field, Escape consumes only unsaved edits (otherwise falling through to hide-to-tray), and an empty goal entry keeps Set Goal enabled with guidance while applying it remains rejected. Both GUIs share the constants in `session.py`; the GTK activity buffer now matches Qt at 150 entries.
- **Truthful Trust action under rule precedence**: when a built-in distraction keyword or flagged keyword is what blocks the current window, **Trust this app** is disabled and labeled `(blocked)` with a tooltip/accessible explanation in both GUIs and on the nudge card; the handler refuses the action with feedback instead of saving an app rule that cannot override keyword precedence. Flagged apps and ordinary mismatches remain trustable. The CLI escalation tip now suggests `focus-guard rules trust-keyword <kw>` for keyword blocks and keeps `rules trust <app>` only for app blocks. Matcher results expose structured `blocked_kind`/`blocked_value` plus `keyword_blocker()`.
- **Single-instance activation**: launching Focus Guard again while it is already running (including hidden in the tray after `--minimized` or autostart) now writes a local `show.request` handoff file and the running instance presents its window, instead of the second launch failing silently on the process lock. Stale/corrupt requests from a previous session are ignored and removed.
- **Truthful 7-day history and bounded log retention**: `log.jsonl` now records state/app/distraction transitions, alerts, a 15 s heartbeat, and inactive boundary markers (idle, no window, break, stop) instead of every 1 Hz sample. Daily/7-day summaries read all retained segments and attribute time between consecutive records (ignoring gaps over 20 s and inactive markers), so weekly summaries are no longer truncated to a few hours. Rotation keeps 1 MiB active/`.1` segments plus gzipped `.N.gz` archives pruned at 7 days or 20 MiB total; `focus-guard log --all` prints rotated segments oldest→newest.
- **Wayland startup guidance**: `focus-guard start` and `focus-guard-gui` detect Wayland sessions (including XWayland) and exit 1 with a plain-language message asking you to pick an X11/Xorg session instead of a generic display failure or silent no-window loop. Wayland feasibility research is recorded in `docs/wayland.md`.
- **First-run tips card** in both GUIs: a fresh launch shows a compact, inline, dismissible **Three things to know** card explaining goal/presets, close-to-tray versus Quit (`Ctrl+Q`), and the `Why?` line. The **Got it** button is keyboard accessible, dismissal persists via `settings.json`, and the card hides in Compact HUD mode.
- **Persisted GUI settings** in `settings.json` (state directory): the last applied goal/preset, nudge delay, break duration, sound, notifications, and nudge-card toggle are restored on launch and saved as you change them. Explicit CLI flags (`--task`, `--grace`, `--sound`/`--no-sound`, `--no-notify`) override saved values for that launch only.
- **`--minimized`** for both GUIs: start hidden in the system tray with monitoring active, falling back to showing the window when no tray is available.
- **Minimized autostart**: the Windows installer's sign-in entry runs `focus-guard-gui.exe --minimized`; Linux `./install.sh --autostart` writes `~/.config/autostart/focus-guard.desktop` running `focus-guard-gui --minimized`, and `./uninstall.sh` removes it.

### Changed
- **Documented memory footprint**: README and AGENTS.md now note that typical memory use is around 60 MB while monitoring.

## [0.3.1] - 2026-12-20

### Added
- **Drift nudge card** on Linux (GTK3) and Windows (Qt6): an always-on-top, non-focus-stealing card appears on confirmed drift with the off-task duration, app/site label, reason, goal, and **Back to task / Trust this app / Take a Xm break** actions. It hides on recovery, pause, break, idle, self-focus, and shutdown, and re-shows on repeat alerts with a **Show nudge card** Settings toggle. Shared copy and episode state live in `focus_guard/nudge.py` (`nudge_gtk.py` / `nudge_qt.py`).
- **Upgraded alert notifications**: focus-guard notifications now use drift-specific titles/bodies (`Focus Guard — You've drifted` / `Still off task`), app/site labels instead of raw window titles, and a Snooze action reflecting the selected break duration. Windows toasts map critical urgency to the `Important` scenario instead of discarding it.
- **Branded shield icon family**: added on-task, grace, strayed, paused, and snoozed SVG badges under `assets/icons/`; window/taskbar, tray states, and nudge cards now use the shield family on Linux (GTK3) and Windows (Qt6), with themed/stock icon fallbacks when assets are missing. Packaging scripts and the PyInstaller spec install the icon folder.
- **Preset affordance**: the quick-start preset matching the active goal is highlighted in both GUIs (using system selection colors on Linux and Qt palette highlight on Windows), with matching tooltip and accessible description.
- **Windows accessibility parity**: added accessible names/descriptions across the Qt GUI and nudge card, explicit logical tab order, a 640×440 minimum window size, and updated the snoozed badge to white-on-blue for AA contrast.
- **README visuals & privacy**: added a "See it" screenshot table, nudge-card demo GIF, and plain-language **Privacy** paragraph, using fresh captures under `assets/screenshots/`.
- **Landing page draft**: added `site/index.html` with offline/install/pricing-placeholder/FAQ copy, Open Graph/Twitter metadata and favicon/OG image, plus `SoftwareApplication` and `FAQPage` JSON-LD whose FAQ answers match the visible text.
- **Updates button** in both the GTK3 and PySide6 GUIs opens the GitHub Releases page in the default browser (no network code in Focus Guard).
- Plain-language install instructions and an **Updating Focus Guard** section in README and release notes.
- AUR packaging metadata (`.SRCINFO` and release tarball checksum) and WinGet manifests for `v0.2.0`.

### Fixed
- **Windows foreground detection** no longer reports `explorer.exe` after launching Focus Guard from the Start menu, taskbar, desktop, Alt+Tab, or search. Explorer shell/overlay windows are ignored, real File Explorer windows remain detectable, and Win32 calls now declare explicit 64-bit-safe `argtypes`/`restype` prototypes.

### Changed
- Snoozed hero badge now uses white text on solid blue (`#0969da`) for readable contrast in both light and dark themes.
- Desktop GUI sound alerts default to on (`--no-sound` mutes them); CLI `start` defaults remain notify/sound off. The OS notification is now the fallback when the nudge card is disabled or cannot be shown.
- Linux `Notify 0.7` drift notifications use the `focus-guard` app icon instead of the generic `appointment-soon` icon.
- Windows upgrades now close Focus Guard cleanly through Restart Manager (registers for application restart, handles session-end close requests, and exits the event loop instead of hiding to tray).
- Inno Setup installer explicitly enables `CloseApplications` and `RestartApplications`.
- CI now runs both Linux (`ubuntu-24.04`) and Windows (`windows-latest`, `QT_QPA_PLATFORM=offscreen`) test jobs; the Windows release build runs the test suite, syntax check, and constraint check before packaging.

## [0.2.0] - 2026-12-18

Cross-platform Windows support on top of the 0.1.0 Linux/X11 release.

### Windows Support
- **Platform backend layer (`focus_guard/backends/`)**: Selects the Linux/X11 backend (`linux_x11.py`) or Win32 backend (`win32.py`) at runtime. The Windows backend reads the foreground window, process metadata (including UWP child-process resolution), and idle time through Win32 APIs, and uses a named-mutex single-instance lock.
- **PySide6 Windows GUI (`focus_guard/gui_win.py`)**: Qt6 port of the GTK3 app with the same Hero status card, plain-English `"Why?"` verdicts, goal presets, trust/flag rules, breaks, Compact HUD, daily summary, and `QSystemTrayIcon` tray. Thread-safe Qt signals bridge background sampling and `windows-toasts` callbacks.
- **Windows notifications & packaging**: Native toast notifications (`windows-toasts`) with fallback, PyInstaller bundle (`focus-guard-gui.exe` + `focus-guard.exe`), portable ZIP, and Inno Setup per-user installer with optional desktop shortcut, CLI on `PATH`, and launch-at-sign-in.
- **Cross-platform releases**: Windows release artifact builds published alongside the Linux `.deb`, wheel, and sdist on GitHub Releases.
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
