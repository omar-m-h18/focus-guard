# AGENTS.md — focus-guard

Offline task-drift monitor for Linux/X11. Python 3.12, GTK3 GUI, no pip, no
network, no root. Everything is stdlib except GTK3 (`python3-gi`).

## Commands (verified)

- Verify syntax: `python3 -m py_compile focus_guard/*.py`
- CLI: `./focus-guard start --task "python terminal focus"` (add `--notify --sound`),
  `./focus-guard status`, `./focus-guard log [--follow]`
- GUI: `python3 -m focus_guard.gui [--task "..."] [--interval 1]`
- One-click: `./launch.sh` (starts GUI, or raises the existing window via wmctrl)
- Desktop entry: `focus-guard.desktop` (copy to `~/Desktop/` + `chmod +x`, or
  `~/.local/share/applications/`)

## Architecture (entrypoints)

- `focus_guard/signals.py` — X11 active window (xprop), WM_CLASS/WM_NAME/_NET_WM_PID,
  `/proc/<pid>/comm` + cwd, URL-in-title regex, idle via libXss (ctypes)
- `focus_guard/matcher.py` — `Task` (keyword tokens), `Affinity` (weighted match:
  title .45, proc .35, cwd .10, url .10), `DriftModel` (EWMA D + decayed evidence E)
- `focus_guard/detector.py` — hysteresis (enter D>=0.8 for --hyst s; exit D<=0.6 for
  3 samples; one-shot alert when E>=0.5)
- `focus_guard/notifier.py` — notify-send + paplay bell
- `focus_guard/cli.py` — start/status/log (main), writes `~/.local/state/focus-guard/`
- `focus_guard/gui.py` — GTK3 task chooser + live list + status (main)

## Environment quirks (this machine)

- No pip; install only via apt. Required apt packages: `x11-utils` (xprop),
  `wmctrl`, `libnotify-bin` (notify-send), `pulseaudio-utils` (paplay),
  `libxss1`, `procps`; GUI needs `python3-gi` + `gir1.2-gtk-3.0`.
- X11 session required (`DISPLAY=:0.0`); the GUI will not render under Wayland.
- Windows may report as unmapped if the window manager is wedged (seen with
  xfwm4) — the process still runs and samples; don't treat that as a code bug.
- Idle > 30 s skips sampling (by design) — status/log stop updating while idle.
- When there is no active window (`win_id` None/`0x0`), the CLI/GUI skip the
  drift update (sample loop continues, no state change); the GUI has a
  `--sound` flag gating the bell.

## Constraints to preserve

- Offline guarantee: no network imports (`socket`/`urllib`/`http`/`requests`) —
  verify with a grep before adding code.
- No root/privileged ops; no `/dev/input` reads.
- Subprocess calls must stay list-form (no `shell=True`, no string interpolation).
- State/log live in `~/.local/state/focus-guard/` (state.json, log.jsonl); log is
  appended at 1 Hz with no rotation.

## Verification smoke (what "working" means)

- `py_compile` clean; CLI drift run (`--task` mismatching the active window) prints
  `state: strayed` and writes exactly one `"alert": true`; on-task run stays `on_task`
  with zero alerts; `status`/`log` read back correctly.

See `README.md` for the design rationale and drift math.