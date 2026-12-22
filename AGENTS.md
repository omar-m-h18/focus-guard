# AGENTS.md — focus-guard

Offline, privacy-first task-drift monitor for Linux/X11 and Windows 10/11.

## Stack & Constraints

- **Runtime (Linux)**: Python 3.12+ stdlib + `python3-gi` (`Gtk 3.0`, `Notify 0.7`, optional `AyatanaAppIndicator3`). Zero third-party Python packages on Linux; **no `pip`**.
- **Runtime (Windows)**: Python 3.12+ with `PySide6` (Qt6 GUI) and `windows-toasts` (toast notifications), installed via `pip install ".[win]"`. Selected automatically when `sys.platform == "win32"`.
- **Display**: Linux requires an X11 session (`DISPLAY=:0.0`); Wayland is unsupported. `focus_guard/wayland.py` detects Wayland at startup (`XDG_SESSION_TYPE=wayland` or `WAYLAND_DISPLAY` unless `XDG_SESSION_TYPE=x11`); `focus-guard start` and `focus-guard-gui` exit 1 with a plain-language Xorg guidance message. Windows 10/11 (x64) is supported via the Win32 backend.
- **Offline only**: zero network imports (`socket`, `urllib`, `http`, `requests`) anywhere in `focus_guard/`.
- **Subprocesses**: strictly list-form (`shell=False`), no `str.format()` interpolation.
- **No privileged ops**: no `/dev/input` reads, no `sudo` / root operations.
- **State dir**: `~/.local/state/focus-guard/` on Linux, `%LOCALAPPDATA%\focus-guard\` on Windows (`state.json`, `settings.json`, `log.jsonl` with 1 MiB rotation to `.1` and gzipped `.N.gz` archives pruned at 7 days / 20 MB total, `rules.json`, `focus-guard.lock`).

## External Actions & Legal Agreements (hard rule)

- **Ask first, per action.** Never create forks, open/comment on/close pull requests or issues on other repositories, push to repos other than this repo's `origin`, publish packages to registries (WinGet, AUR, PyPI, etc.), post public messages, or change account settings without the user's explicit confirmation for that exact action and target.
- **Phase approval is limited.** Approval to do a local task or cut a release does not authorize automatically continuing into the next phase's external submissions (e.g. B5 WinGet/AUR). Stop at the boundary and ask.
- **Never accept legal terms** (CLA, EULA, terms of service) on the user's behalf; only the user may sign or agree.
- **If an unapproved external action happens:** disclose it immediately, stop, close/revert the external artifacts as far as possible, fix any local fallout, and record it in `docs/incidents/` (see `docs/incidents/2026-12-20-winget-pr.md`).

## Commands

```bash
# Syntax check
python3 -m py_compile focus_guard/*.py

# Constraint verification
./scripts/check_constraints.sh

# Full unit test suite (headless, Linux)
DISPLAY="" python3 -m unittest discover -s tests -v

# Windows test suite (also runs in CI on windows-latest; PySide6 module skips on Linux)
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v

# CLI / GUI entrypoints
./focus-guard start --task "python terminal focus"
./focus-guard status [--json]
./focus-guard summary [--days N | --week] [--json]
./focus-guard rules {list,trust,flag,remove}
./launch.sh
python3 -m focus_guard.gui [--task "..."] [--interval 1] [--grace 30] [--sound|--no-sound] [--no-notify] [--minimized]
```

## Module Map

- `focus_guard/backends/` — platform selection (`__init__.py`), `linux_x11.py` (X11/`/proc`/`libXss`), and `win32.py` (Win32 foreground window, process, idle, notifications, named-mutex lock).
- `focus_guard/signals.py` — cross-platform `collect()` wrapper over the selected backend; active window, `WM_CLASS`, PID, `/proc/<pid>/comm` + `cwd` on Linux, URL regex from title, and `idle_ms`. Never raises on Linux; Windows uses Win32 APIs.
- `focus_guard/wayland.py` — pure-stdlib Linux session detection (`is_wayland_env`, `is_wayland_session`, `X11_REQUIRED_MESSAGE`); no backend change. `docs/wayland.md` holds the Wayland spike and no-go recommendation.
- `focus_guard/matcher.py` — `Task` (stopword-filtered goal tokens), `RuleStore` (`rules.json`), `Evaluator` (user rules > built-in distractions > goal tokens / 3+ char prefixes / `APP_ALIASES`). Off-task rule results include `blocked_kind`/`blocked_value` (`flagged_app`, `flagged_keyword`, `builtin_distraction`); `keyword_blocker(result)` returns the blocking keyword only for `builtin_distraction`/`flagged_keyword` (the blocks app trust cannot override).
- `focus_guard/detector.py` — `Detector(grace_sec, recover_samples)` state machine (`on_task` → `grace` → `strayed`; escalates `urgency` from `"normal"` to `"critical"` on `alert_count >= 2`).
- `focus_guard/state.py` — atomic `state.json` writes, `fcntl.flock` single-instance lock (`focus-guard.lock`), `log.jsonl` append with sparse event logging support (`inactive` markers), 1 MiB rotation to `.1`, gzipped `.N.gz` archives, and age/size pruning (`DEFAULT_LOG_HEARTBEAT_SEC=15`, `DEFAULT_LOG_RETENTION_DAYS=7`, `DEFAULT_LOG_MAX_TOTAL_BYTES=20 MiB`). `log_segment_paths` lists rotated segments. `request_show`/`consume_show_request` implement the local `show.request` activation handoff (`request_show` writes `{pid, ts}` atomically; `consume_show_request(min_ts=...)` consumes/deletes and ignores corrupt or older-than-`min_ts` files). `quarantine_file(path)` best-effort renames a corrupt regular file to `<path>.corrupt-<UTC timestamp>[-N]` without overwriting existing backups.
- `focus_guard/session.py` — shared UI constants/formatting (`DEFAULT_TASK`, `DEFAULT_GRACE_SEC`, `GRACE_CHOICES`, `SNOOZE_CHOICES`, `SNOOZE_SEC`, `MAX_ITEMS`, `GOAL_PRESETS`, first-run hint strings), `normalize_grace_sec`, `format_session_text`, `truncate_app_name`.
- `focus_guard/settings.py` — `settings.json` (state dir) persistence: `DEFAULTS`, `load_settings`/`save_settings`/`update_settings`, strict type/value validation (invalid → defaults), atomic writes via `state._atomic_write_json`. Corrupt JSON or non-object JSON is quarantined via `state.quarantine_file` before returning defaults; valid JSON with invalid individual values is not quarantined. Keys: `task`, `grace_sec`, `break_minutes`, `sound`, `notify`, `show_nudge_card`, `first_run_hint_dismissed`, `locale`.
- `focus_guard/monitor.py` — shared `Monitor` loop orchestrating `signals` → `matcher` → `detector` → `state` + `notifier` for CLI and GUI. `_evaluate_sample` catches `OSError` from `write_state`/`append_log`, records `last_persist_error` (cleared at start of each evaluated sample), and keeps evaluating; inactive log markers and `mark_stopped` also record persistence errors without propagating. `RuleStore` (`matcher.py`) loads invalid/non-object JSON via quarantine and `_add_rule`/`remove_rule` restore the previous in-memory rules if `save()` raises.
- `focus_guard/notifier.py` — `notify()` (`Notify 0.7` with `Trust this app` / `Snooze <duration>` actions and `snooze_label`, falling back to `notify-send`) and `bell()` (`paplay` / `pw-play` / `canberra-gtk-play`).
- `focus_guard/nudge.py` — pure drift-nudge copy builder (`build_nudge_copy`: card + fallback toast text, app/site label, duration formatting, optional `blocked_keyword` → `trust_enabled=False` + `trust_hint`) and `NudgeEpisode` show/dismiss/repeat state.
- `focus_guard/nudge_gtk.py` — `NudgeWindow` GTK3 always-on-top card (receives `Gtk`/`Gdk` modules, no top-level `gi` import).
- `focus_guard/nudge_qt.py` — `NudgeWindow` PySide6/Qt6 always-on-top card (imported only from `gui_win`).
- `focus_guard/icons.py` — pure asset lookup for the shield icon family (`asset_dirs()` checks PyInstaller `sys._MEIPASS/assets`, repo `assets/`, `/usr/share/focus-guard/assets`, and `/usr/share/icons/hicolor/scalable/apps`).
- `assets/icons/` — `focus-guard-{on,grace,strayed,paused,snoozed}.svg` state badges; packaging scripts and `packaging/win/focus-guard.spec` install them. Base `assets/focus-guard.svg` stays unchanged.
- `site/index.html` — static landing page draft (JSON-LD + visible FAQ parity validated by `tests/test_site.py`); `assets/screenshots/` holds README/landing captures.
- `focus_guard/summary.py` — reads `log.jsonl` plus all rotated `.N`/`.N.gz` segments oldest→newest and computes forward interval-attributed focus rate, time breakdown, longest streak, alert count, and top distractions (inactive markers end intervals and are excluded from sample counts; gaps over `DEFAULT_MAX_GAP_SEC=20s` count as unknown).
- `focus_guard/cli.py` — `main(argv=None)` argparse CLI (`start`, `status`, `log`, `summary`, `rules`).
- `focus_guard/gui.py` — `App` GTK3 window (Hero status card, goal presets, rule buttons, `Break 5m` snooze, `Daily summary…`, `Manage rules…`, `Updates`, collapsible activity log, optional tray, drift nudge card + toast fallback). Dispatches `main()` to `gui_win` on Windows.
- `focus_guard/gui_win.py` — `WinApp` PySide6 (Qt6) window mirroring the GTK3 UX with `QSystemTrayIcon`, nudge card, toast notifications, `Updates`, and Qt signal bridges. Handles `commitDataRequest` for clean installer/session shutdown; `win32.register_restart()` registers for Restart Manager restart.
- `packaging/win/` — PyInstaller spec (`focus-guard-gui.exe` + `focus-guard.exe`) and Inno Setup per-user installer (`CloseApplications=yes`, `RestartApplications=yes`).

## Testing & Gotchas

- **Headless GTK testing**: patch `gui.Gtk` / `gui.GLib` attributes with `unittest.mock.patch.object` (see `tests/test_gui.py`); **never mutate `sys.modules`** to mock `gi`. The test mixin also patches `gui.NudgeWindow` with `_FakeNudgeWindow` so card assertions never touch real GTK.
- **Drift nudge card**: The nudge card is the primary visible drift alert; the OS notification is the fallback when the card is disabled (`Show nudge card` setting) or presentation fails. Card shows on `trigger_alert`, updates live while strayed, hides on recovery/pause/break/idle/self-focus, and re-shows on repeat alerts; "Back to task" dismisses until the next repeat alert. GTK and Qt use the shared copy/state in `nudge.py`; `nudge_gtk.py` must stay free of top-level `gi` imports. GUI entry points default sound on (`--no-sound` mutes); CLI defaults remain off.
- **Saved settings & autostart (B2)**: `gui.py` and `gui_win.py` `main()` load `settings.json`; effective value precedence is explicit CLI flag > saved setting > `DEFAULTS` (`--task`/`--grace` default to `None` sentinels; `--sound` is `BooleanOptionalAction` with `default=None`). `App`/`WinApp` receive `settings`, `settings_path`, `start_minimized`; they persist goal/preset, nudge delay, break duration, sound, notify, and nudge-card toggles through `_persist_setting` (path None in direct constructors keeps tests isolated). `--minimized` starts hidden with tray active and falls back to a visible window when no tray exists. Inno Setup autostart runs `--minimized`; `install.sh --autostart` writes `~/.config/autostart/focus-guard.desktop` and `uninstall.sh` removes it.
- **Persistence failure surfacing (Phase 5)**: `_persist_setting` returns `True`/`False`; on failure it keeps the live value in `self._settings` and sets feedback to `Couldn't save settings — change is active for this session only` (grace/task handlers only show their normal success message when persistence succeeded). Rule handlers (`_on_trust_app`, `_on_flag_app`, and Manage Rules add/remove in both GUIs) catch `OSError` and show `Couldn't save rules — <error>` without crashing; CLI rule commands catch `OSError` and print `focus-guard: cannot save rules: <error>` with exit 1. Both GUIs call `_maybe_warn_persist_error(now_mono)` after `monitor.step`/`reevaluate`; when `monitor.last_persist_error` is an `OSError` they set feedback to `Couldn't save Focus Guard data — monitoring continues`, throttled by `PERSIST_WARNING_SEC=60`. CLI `start` prints one `focus-guard: warning: could not save state or activity log: ...` to stderr when `last_persist_error` appears and wraps `mon.mark_stopped()` in its finally so it cannot mask an original exception.
- **Goal editing & grace hardening (Phase 4)**: `session.py` is the single source for `GRACE_CHOICES`, `SNOOZE_CHOICES`, `SNOOZE_SEC`, `GOAL_PRESETS`, `MAX_ITEMS` (GTK activity buffer now 150), `DEFAULT_GRACE_SEC`, and `normalize_grace_sec()` (invalid/NaN/inf/negative → 30.0). Both GUIs reject non-finite or negative `--grace` with `--grace must be a finite number >= 0` before Wayland/lock/app creation, build grace combos from `_grace_values` (presets plus the current custom value shown with `:g` and selected), and `_on_grace_changed` reads the exact value and persists it. GTK `_sync_goal_dirty_state` treats an empty entry as dirty (Set Goal enabled with guidance) while `_apply_task` still rejects blanks; `_on_task_key_press` consumes Escape only when `_goal_dirty`, otherwise returns False to fall through to `_accel_escape_hide`; `_accel_focus_goal` (Ctrl+L) also selects the full entry. Qt `_apply_task` mirrors GTK's unchanged-goal guard (`Goal unchanged: …`) without calling `Monitor.set_task`.
- **Brand icons**: `gui.py` and `gui_win.py` resolve state badge icons through `icons.py` (theme name → bundled/app asset path → fallback themed/stock icon). The GTK test mixin patches `gui._theme_has_icon` false and `icons.base_icon_path`/`state_icon_path` to None by default so fallback tests stay deterministic; dedicated `TestBrandIcons` tests override them.
- **Single-instance activation (Phase 2)**: `gui.main`/`gui_win.main` capture `started_at = time.time()` before `state.acquire_lock()`. If the lock is held, they call `state.request_show()` and exit `0` (stderr message + exit `1` only if the request write raises `OSError`). `App`/`WinApp` accept `started_at` and schedule a 400 ms timer (`_activation_timeout_id` via GLib, `_activation_timer` via Qt) calling `_poll_show_request`, which consumes a request newer than `started_at` and calls `_show_window()`; corrupt/stale requests are removed without showing. GTK `_on_destroy` cleans up both sample and activation timeout IDs (deduplicating identical mocked IDs); Qt `shutdown()` stops both timers.
- **Sparse log & retention (Phase 1)**: `Monitor` appends `log.jsonl` only on state/on_task/app/distraction-label changes, on alert triggers, and on a 15 s heartbeat while evaluated. Inactive boundary markers (`inactive: true`; states `idle`, `no_window`, `snoozed`, `stopped`) are written once per pause kind and only after evaluated activity; they end summary intervals without counting as samples. `summary.summarize` attributes each active record's interval to the next record (capped by `DEFAULT_MAX_GAP_SEC`), ignores gaps > cap, and excludes zero-duration distractions when other time exists. `cli log --all` prints rotated `.N`/`.N.gz` segments oldest→newest before the active file; default/follow read only the active file. Tests assert sparse log counts; `mark_stopped` writes a single stopped marker when activity was logged.
- **First-run hint (D2)**: both GUIs show an inline, dismissible "Three things to know" card (`session.FIRST_RUN_HINT_*`) when `first_run_hint_dismissed` is false; **Got it** persists `first_run_hint_dismissed: true` via settings. GTK uses `hint_card.set_no_show_all(True)` plus `hint_card.hide()` so `show_all()`/tray restore cannot resurrect a dismissed hint; Qt calls `hint_card.setVisible(...)`. `_sync_hint_visibility()` hides it in Compact HUD and leaves it hidden after dismissal; Qt tab chain starts at `hint_dismiss_btn`.
- **Preset restore & Arabic/RTL**: persisted last-goal/preset restore is wired through `settings.py` with preset active styling; Arabic/RTL (`i18n.py`, D7/B7) is still pending.
- **Headless Qt testing**: run with `QT_QPA_PLATFORM=offscreen` (PySide6 not installed in standard Linux CI; `test_gui_win` skips cleanly when PySide6 is absent). Patch `QtWidgets.QDialog.exec` with `new=fake_exec` (a plain function receives `self`), not `autospec=True, side_effect=...` — the latter calls the side effect with no arguments under PySide6.
- **Built-in distraction precedence**: `DISTRACTION_KEYWORDS` (e.g. `youtube`) outrank `trusted_apps`, so trusting a browser keeps distracting sites flagged; only flagged user rules outrank built-ins. To keep the UI truthful, both `App` and `WinApp` store the last evaluation in `_last_result`; when `keyword_blocker(last_result)` returns a keyword, `_update_app_buttons()` disables Trust and labels it `(blocked)` with a tooltip/accessible explanation, `_on_trust_app()` refuses with feedback without changing rules, nudge copy gets `blocked_keyword` and disables the card's Trust button (with tooltip/accessible hint), and the CLI escalation tip suggests `rules trust-keyword <kw>` instead of `rules trust <app>`. Flagged apps and ordinary no-match remain trustable; clear `_last_result` on no-window and goal changes.
- **CI scope**: `.github/workflows/ci.yml` runs Linux (`ubuntu-24.04`) and Windows (`windows-latest`, `QT_QPA_PLATFORM=offscreen`) test jobs; `release.yml` runs the Windows tests before PyInstaller/Inno Setup packaging when a `v*` tag is pushed. PySide6 GUI tests skip cleanly on Linux without PySide6.
- **State isolation**: tests must pass `rules_path`, `state_file`, and `log_file` inside `tempfile.TemporaryDirectory()` so they never touch `~/.local/state/focus-guard/`.
- **Idle > 30 s**: pauses sampling (`IDLE — PAUSED`) without incrementing off-task time or resetting state.
- **No active window (`0x0`)**: `has_active_window()` returns `False`; skip evaluation and preserve last known state.
- **GUI self-focus**: focusing the Focus Guard window itself is ignored during sampling so it does not overwrite the last external window or trigger drift.
- **`comm` 15-byte truncation**: Linux `TASK_COMM_LEN` truncates `/proc/<pid>/comm` at 15 bytes; `proc_info()` falls back to `/proc/<pid>/cmdline` basename when `len(comm) == 15`.
- **`libXss` reconnect**: `idle_ms()` caches the X11 display handle via `XOpenDisplay(None)` and reconnects/handles missing display cleanly without raising.
- **Windows shell windows**: `win32.active_window()` returns `0x0` for Explorer shell/overlay surfaces (`Shell_TrayWnd`, `Progman`, `WorkerW`, `MultitaskingViewFrame`, Start/search hosts, etc.). This prevents launching Focus Guard from the Start menu, taskbar, desktop, Alt+Tab, or search from freezing `explorer.exe` as the active app; real File Explorer windows (`CabinetWClass`) still count.
- **Win32 prototypes**: `win32.py` declares explicit `argtypes`/`restype` for `user32`/`kernel32` calls so 64-bit `HWND`/`HANDLE` values are not truncated by ctypes defaults.
