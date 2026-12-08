# AGENTS.md — focus-guard

Offline, privacy-first task-drift monitor for Linux/X11.

## Stack & Constraints

- **Runtime**: Python 3.12+ stdlib + `python3-gi` (`Gtk 3.0`, `Notify 0.7`, optional `AyatanaAppIndicator3`). Zero third-party Python packages; **no `pip`**.
- **Display**: X11 session required (`DISPLAY=:0.0`); Wayland is unsupported.
- **Offline only**: zero network imports (`socket`, `urllib`, `http`, `requests`) anywhere in `focus_guard/`.
- **Subprocesses**: strictly list-form (`shell=False`), no `str.format()` interpolation.
- **No privileged ops**: no `/dev/input` reads, no `sudo` / root operations.
- **State dir**: `~/.local/state/focus-guard/` (`state.json`, `log.jsonl` with 1 MiB rotation to `log.jsonl.1`, `rules.json`, `focus-guard.lock`).

## Commands

```bash
# Syntax check
python3 -m py_compile focus_guard/*.py

# Constraint verification
./scripts/check_constraints.sh

# Full unit test suite (headless)
DISPLAY="" python3 -m unittest discover -s tests -v

# CLI / GUI entrypoints
./focus-guard start --task "python terminal focus"
./focus-guard status [--json]
./focus-guard summary [--days N | --week] [--json]
./focus-guard rules {list,trust,flag,remove}
./launch.sh
python3 -m focus_guard.gui [--task "..."] [--interval 1] [--grace 30] [--sound] [--no-notify]
```

## Module Map

- `focus_guard/signals.py` — `collect()` gathers active X11 window (`xprop`), `WM_CLASS`, `_NET_WM_PID`, `/proc/<pid>/comm` + `cwd`, URL regex from title, and `libXss` `idle_ms`. Never raises.
- `focus_guard/matcher.py` — `Task` (stopword-filtered goal tokens), `RuleStore` (`rules.json`), `Evaluator` (user rules > built-in distractions > goal tokens / 3+ char prefixes / `APP_ALIASES`).
- `focus_guard/detector.py` — `Detector(grace_sec, recover_samples)` state machine (`on_task` → `grace` → `strayed`; escalates `urgency` from `"normal"` to `"critical"` on `alert_count >= 2`).
- `focus_guard/state.py` — atomic `state.json` writes, `fcntl.flock` single-instance lock (`focus-guard.lock`), `log.jsonl` append + 1 MiB rotation.
- `focus_guard/monitor.py` — shared `Monitor` loop orchestrating `signals` → `matcher` → `detector` → `state` + `notifier` for CLI and GUI.
- `focus_guard/notifier.py` — `notify()` (`Notify 0.7` with `Trust this app` / `Snooze 5m` actions, falling back to `notify-send`) and `bell()` (`paplay` / `pw-play` / `canberra-gtk-play`).
- `focus_guard/summary.py` — aggregates `log.jsonl` (+ `log.jsonl.1`) into focus rate, time breakdown, longest streak, alert count, and top distractions.
- `focus_guard/cli.py` — `main(argv=None)` argparse CLI (`start`, `status`, `log`, `summary`, `rules`).
- `focus_guard/gui.py` — `App` GTK3 window (Hero status card, goal presets, rule buttons, `Break 5m` snooze, `Daily summary…`, `Manage rules…`, collapsible activity log, optional tray).

## Testing & Gotchas

- **Headless GTK testing**: patch `gui.Gtk` / `gui.GLib` attributes with `unittest.mock.patch.object` (see `tests/test_gui.py`); **never mutate `sys.modules`** to mock `gi`.
- **State isolation**: tests must pass `rules_path`, `state_file`, and `log_file` inside `tempfile.TemporaryDirectory()` so they never touch `~/.local/state/focus-guard/`.
- **Idle > 30 s**: pauses sampling (`IDLE — PAUSED`) without incrementing off-task time or resetting state.
- **No active window (`0x0`)**: `has_active_window()` returns `False`; skip evaluation and preserve last known state.
- **GUI self-focus**: focusing the Focus Guard window itself is ignored during sampling so it does not overwrite the last external window or trigger drift.
- **`comm` 15-byte truncation**: Linux `TASK_COMM_LEN` truncates `/proc/<pid>/comm` at 15 bytes; `proc_info()` falls back to `/proc/<pid>/cmdline` basename when `len(comm) == 15`.
- **`libXss` reconnect**: `idle_ms()` caches the X11 display handle via `XOpenDisplay(None)` and reconnects/handles missing display cleanly without raising.
