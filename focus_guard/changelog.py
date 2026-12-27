"""Embedded in-app changelog data (pure, offline).

Condensed from the repository CHANGELOG.md; keep the two in sync during releases.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ReleaseNotes:
    version: str
    date: str
    highlights: tuple[str, ...]


CHANGELOG_ENTRIES = (
    ReleaseNotes(
        "0.5.2",
        "2026-12-28",
        (
            "One-click Trust keyword button when a built-in distraction or flagged keyword blocks the window; Trust this app stays disabled and the keyword block is explained.",
            "Undo for Trust/Flag and Trust keyword actions — contextual Undo button plus Ctrl+Z restores the previous rules; Manage Rules changes clear the pending undo.",
            "Unsaved-goal guard on Quit: Quit button, Ctrl+Q, tray Quit, and window close (with close-to-tray off) ask Discard and quit / Cancel when the goal field has unapplied edits.",
            "Development workflow playbook documented in docs/workflow.md; decision log entries added.",
        ),
    ),
    ReleaseNotes(
        "0.5.1",
        "2026-12-26",
        (
            "Visible Quit button in the window (always visible, including Compact HUD) — same clean shutdown as Ctrl+Q and tray Quit.",
            "New Settings → Startup option 'Close window hides to tray' (on by default); turn it off so the window close button quits Focus Guard cleanly.",
            "Clearer minimize-to-tray message: 'Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.' Tutorial/FAQ updated.",
            "Settings grouped under Alerts / Startup / Tips & Help, with an Autostart: On/Off status line.",
            "Hero card shows a session elapsed timer (Monitored Ns/Nm); activity log shows a friendly empty state (with the X11/Xorg note on Linux).",
            "Qt Clear activity log mnemonic fixed to match the renamed label without colliding with Show nudge card.",
        ),
    ),
    ReleaseNotes(
        "0.5.0",
        "2026-12-24",
        (
            "Version is now shown in the window title and as a selectable v chip in the hero card, plus About Focus Guard with data folder and Copy diagnostics.",
            "Added Help menu with Tutorial (6 short pages), FAQ, Keyboard shortcuts, Changelog (offline in-app release history), Documentation, and About.",
            "Tutorial never auto-opens: first-run card has Take the tour and points to Help; Settings has Show tutorial; F1 opens the tutorial.",
            "Feedback line is styled by severity (info/success/warning/error) with accessible descriptions; transient successes auto-clear.",
            "Focus summary dialog now shows Today and Last 7 days as labelled metric rows, with Copy summary and an empty state.",
            "Labels aligned: Alert delay, Focus summary, Clear activity log; Updates tooltip matches the actual platform/install target.",
            "Added decision log (docs/decisions.md) and embedded in-app changelog data.",
        ),
    ),
    ReleaseNotes(
        "0.4.1",
        "2026-12-24",
        (
            "Fixed blank first-run tips card restored from a dismissed start (GTK show_all).",
            "Second GUI launch with a CLI monitor running now explains the lock instead of exiting silently; instance kind (gui/cli) is recorded.",
            "Updates opens the right target: .deb on Debian-family Linux, Releases page on other Linux, portable ZIP for portable Windows builds, installer for installed Windows.",
            "State folder is kept owner-only (0700) and log.jsonl 0600 on POSIX.",
            "Offline constraint check hardened with an AST import scan; release workflow uses contents: read except publish; show-request polling reduced to 1s.",
            "README/AGENTS note Arch PKGBUILD checksums are refreshed on main after tags.",
        ),
    ),
    ReleaseNotes(
        "0.4.0",
        "2026-12-24",
        (
            "Stable download names FocusGuard-Setup.exe and focus-guard_amd64.deb always point to the newest release; Updates opens the platform download.",
            "Persisted GUI settings (goal, delay, break, notifications, sound, nudge card) in settings.json; --minimized tray start and autostart on Windows/Linux.",
            "Truthful 7-day history: sparse transition + 15s heartbeat log, gzip archives, 7-day/20MB retention, log --all and accurate summaries.",
            "Single-instance activation presents the running window; stale show requests and CLI-lock conflict handled clearly.",
            "Idle/no-window pauses preserve grace countdown, strayed state, recovery samples and alert backoff; flicker no longer resets/inflates time.",
            "Keyboard and accessibility parity: unique Qt mnemonics, Esc precedence, Ctrl+Shift+N focuses the nudge card; Manage Rules status/labels/focus/scroll; Show first-run tips.",
            "Persistence resilience: corrupt JSON quarantined, transactional rule writes, GUI/CLI save warnings, monitoring continues after write errors.",
            "Truthful Trust under keyword precedence (disabled with explanation); goal-editing and custom-delay parity; --grace validation; first-run Three things to know card; Wayland startup guidance; documented ~60 MB footprint.",
        ),
    ),
    ReleaseNotes(
        "0.3.1",
        "2026-12-20",
        (
            "Drift nudge card on GTK/Qt with Back to task, Trust this app, and Take a break; hides on recovery/pause/break/idle/self-focus.",
            "Upgraded alert notifications with drift-specific titles, app/site labels and snooze duration; desktop sound on by default (CLI unchanged).",
            "Branded shield icon family (on/grace/strayed/paused/snoozed) and active Quick start preset highlighting.",
            "Windows accessibility parity (accessible names, tab order, 640×440 minimum, contrast fix); Windows foreground detection ignores shell surfaces; clean Restart Manager upgrades.",
            "README screenshot table/GIF/privacy notes and landing page draft (site/index.html with structured data).",
            "Updates button opens Releases page in browser (manual only).",
            "Cross-platform CI (Ubuntu + Windows offscreen tests); release publishes Linux and Windows assets; AUR packaging metadata and WinGet manifests prepared for v0.2.0.",
        ),
    ),
    ReleaseNotes(
        "0.2.0",
        "2026-12-18",
        (
            "Windows support: Win32 backend (foreground window, process metadata, idle time, named-mutex single-instance lock) and PySide6/Qt6 GUI with tray and toasts.",
            "Windows packaging: PyInstaller bundle, portable ZIP, Inno Setup per-user installer with optional desktop shortcut, CLI PATH and autostart; Restart Manager-aware upgrades.",
            "Cross-platform releases publish Windows assets alongside Linux .deb, wheel, sdist, and a shared SHA256SUMS.txt.",
            "Windows-safe tests/helpers; GTK CSS and README cleanup.",
        ),
    ),
    ReleaseNotes(
        "0.1.0",
        "2026-12-09",
        (
            "Initial Linux/X11 release: offline signal collection, deterministic goal matching/rules, monotonic grace-period detector, atomic state/log, single-instance lock, and CLI (start/status/log/summary/rules).",
            "Hero-first GTK3 window: live status pill, plain-English Why? line, active window/session meta, Quick start presets, Trust/Flag, Manage rules, Break 5m, Daily summary, Nudge delay, collapsible Recent activity.",
            "Notifications/sound with actions, optional tray (AyatanaAppIndicator3/StatusIcon), custom 48×48 shield icon.",
            "Debian/Ubuntu .deb builder, Arch PKGBUILD, user-level install.sh/uninstall.sh, CI and release workflows.",
        ),
    ),
)
