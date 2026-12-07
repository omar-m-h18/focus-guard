# AGENTS.md — focus-guard (offline task-drift monitor)

## Quick commands
- Syntax check: `python3 -m py_compile focus_guard/*.py`
- Unit tests: `python3 -m unittest discover -s tests -v` (131 tests, all pass)
- First always run: `bash ./focus-guard/launch.sh` or `./focus-guard/scripts/check_constraints.sh`
- Status: `focus-guard status` / `--json`
- Log: `focus-guard log` / `--follow` / `--tail --lines N` / `--file PATH`
- Rules: `focus-guard rules list/trust/flag/remove`

## Entry points
- `cli.py main(argv=None)` — argparse parser; subcommands `start|status|log|rules`.
- `gui.py App(...)` — GTK3 window; mnemonics: **Alt+W** What?, **Alt+G** Set Goal, **Alt+T** Trust, **Alt+F** Flag, **Alt+M** Manage, **Alt+P** Pause, **Alt+N** Notifications, **Alt+S** Sound, **Alt+C** Clear history, **Alt+A** Activity.
- `detector.py Detector(grace_sec, recover_samples)` — grace-period state machine (on_task / strayed / grace).
- `matcher.py Evaluator` — stopword-parsed `Task`, RuleStore precedence (user > distractions > keywords > APP_ALIASES), Affinity weights title .45 / proc .35 / cwd .10 / url .10.
- `signals.py collect()` — xprop WM_NAME/_NET_WM_NAME, WM_CLASS, _NET_WM_PID, `/proc/<pid>/comm` & cwd, URL regex in title, libXss `idle_ms`. Never raises exceptions.
- `notifier.py notify(title, message)`, `bell()` — notify-send / paplay / pw-play / canberra bell.

## Rules (persistent)
- Path: `~/.local/state/focus-guard/rules.json` (trusted_apps, flagged_apps, trusted_keywords, flagged_keywords). Managed by `RuleStore.load/save`. Actions: `focus-guard rules trust <app>`, `flag <app>`, `trust/flag keyword`, `remove <kind> <value>`.

## Alerts & recovery
- Alert fires **once** per strayed sample when off-task continuous ≥ `grace_sec` (default 30s). Resumes after `recover_samples` (default 2) consecutive on-task samples. Hysteresis: alert after `D >= enter` (0.8s, `--hyst`), resume after `D <= exit` (0.6s, `--hyst_samples=3`).

## Grace selector
- Combo pick nearest of 15/30/45/60s; changing updates `detector.grace_sec` and enqueues alert.

## Idle & no-window handling
- Idle >30s pauses sampling ("monitoring paused"). No active window → skip update, stay last known state. **Focusing the GUI window itself is ignored** during sampling (preserves current status/last external window).

## Environment quirks
- apt only, no pip. Required apt packages: `x11-utils` (xprop), `wmctrl`, `libnotify-bin` (notify-send), `pulseaudio-utils` (paplay), `libxss1`, `procps`. GUI needs `python3-gi` + `gir1.2-gtk-3.0`. X11 session required (`DISPLAY=:0.0`); **Wayland unsupported**. Windows may report an unmapped window manager — process still runs and samples.

## Constraints (non-negotiable)
- Fully offline: no `socket`/`urllib`/`http`/`requests` imports. State/log live in `~/.local/state/focus-guard/` (`state.json`, `log.jsonl`); log appended at 1 Hz, no rotation.
- Subprocess calls strictly list-form, **no `shell=True`**, **no `str.format()`** interpolation.
- No `/dev/input` reads; no root/privileged ops.
- Idle >30s stops sampling; no active window stops updates.
- Focus the GUI window during sampling is ignored (preserve last external window).

## Verifying work
- `git status` clean; `git log` shows commits.
- Before editing: run `scripts/check_constraints.sh`.

## Testing
- All 131 tests in `tests/` pass via `unittest discover -s tests -v`. Covered: signals, matcher, detector, notifier, CLI, GUI, rules.
