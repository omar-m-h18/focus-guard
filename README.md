# focus-guard

Offline micro-tool that monitors what you are doing on Linux/X11 and detects
when you stray from your task. Rules + math only (no model, no network).

## Verdict (from research)

- This machine: Intel Core i5-2430M (2.4 GHz, no AVX2), 3.7 GiB RAM (~0.85 GiB
  free), no GPU, no pip (apt only).
- Fine-tuning a tiny model is not viable: no torch/onnxruntime in apt repos,
  LoRA of even the smallest feasible LLM needs ~2.4 GiB peak, and time is the
  binding constraint (minutes per step on this CPU).
- Handcrafted rules + lightweight math (keyword affinity, EWMA drift score,
  hysteresis, time-decayed evidence) run at ~milliseconds per second, ~20 MB
  RSS, fully offline.

## What it monitors (per sample, 1 Hz default)

- Active window id, title, WM_CLASS
- The active window's process (comm) and cwd (via /proc)
- Any http(s) URL in the window title
- Idle time (ms since last input, via the XScreenSaver libXss extension)

## Drift math

- Task = keyword tokens (e.g. `--task "focus guard python terminal"`).
- Per-signal affinity: fraction of task keywords found in title / proc / cwd
  / url, combined with fixed weights (title .45, proc .35, cwd .10, url .10).
- Drift score `D` = EWMA (alpha=0.5) of off-taskness `1 - affinity`.
- Evidence `E` = time-decayed sum of off-taskness (half-life tau=60 s).
- Hysteresis: alert after D >= enter (default 0.8) for `--hyst` seconds
  (default 5 s); return to on-task after D <= exit (default 0.6) for
  3 consecutive samples (`Detector` internal `hyst_samples=3` default, not a
  CLI flag).

## CLI

    ./focus-guard start --task "focus guard python terminal" [--interval 1]
        [--enter 0.8] [--exit 0.6] [--hyst 5] [--evidence-enter 0.5]
        [--notify] [--sound]
    ./focus-guard status [--json]
    ./focus-guard log [--file PATH] [--follow] [--tail] [--lines N]

- `start`: alerts default to **off**; pass `--notify` for desktop
  notifications and/or `--sound` for the alert bell.
- `status`: prints a plain-English summary of
  `~/.local/state/focus-guard/state.json` (or raw JSON with `--json`).
- `log`: prints `~/.local/state/focus-guard/log.jsonl` (or `--file PATH`);
  `--follow` streams new lines via `tail -f`, and `--tail` prints the last
  `--lines` (default 10) lines.

Dependencies (apt): `x11-utils` (`xprop`), `wmctrl`, `libnotify-bin`
(`notify-send`), `pulseaudio-utils` (`paplay`), `sound-theme-freedesktop`
(`bell.oga`), `zenity` (graphical launch error/status dialogs), `libxss1`,
`procps`; GUI needs `python3-gi` + `gir1.2-gtk-3.0`.

## Files

- focus_guard/signals.py - X11/proc/idle signal collection
- focus_guard/matcher.py - keyword task, affinity, EWMA drift math
- focus_guard/detector.py - hysteresis state machine
- focus_guard/notifier.py - notify-send + bell
- focus_guard/cli.py - start/status/log
- focus_guard/gui.py - GTK3 GUI (task chooser, live window list, status)
- focus-guard - CLI launcher script
- launch.sh - GUI one-click launcher script

## One-click use

Double-click `focus-guard.desktop` (or run `./launch.sh`) — the GUI opens.
A second click raises the existing window via `wmctrl` (or shows a notice via
`zenity`/`notify-send` if it cannot be focused) instead of starting another
instance. Missing `python3` or `python3-gi` dependencies are also surfaced
graphically via `zenity`/`notify-send` when `DISPLAY` is set.

To install as a menu/desktop entry:

    cp focus-guard.desktop ~/Desktop/
    chmod +x ~/Desktop/focus-guard.desktop
    gio set ~/Desktop/focus-guard.desktop metadata::trusted true
    cp focus-guard.desktop ~/.local/share/applications/

(The `~/.local/share/applications/` copy needs no +x.)

## GUI

    python3 -m focus_guard.gui [--task "..."] [--interval 1] [--sound] [--no-notify]

Opens a GTK3 window (`Focus Guard`) with live window samples, drift metrics,
and accessible controls. Requires `python3-gi` (`Gtk 3`) and an X display
(Wayland is unsupported). Closing the window exits the process.

Alert defaults: GUI desktop notifications default to **on** (disable at startup
with `--no-notify` or toggle in-app); sound alerts default to **off** (enable
at startup with `--sound` or toggle in-app).

In-GUI controls & shortcuts:

- **Task keywords** + **Apply task**: type space-separated keywords and press
  `Enter` or click **Apply task** to update the task and reset drift detection.
- **Pause monitoring / Resume monitoring**: toggle button to pause or resume
  sampling and drift detection.
- **Notifications** / **Sound**: checkboxes to toggle desktop notifications and
  the alert bell sound live.
- **Clear history**: clears the displayed window sample list without resetting
  drift state.
- **Keyboard shortcuts**: `Ctrl+Q` quits, `Ctrl+L` focuses the task keywords
  entry, `Escape` (in the task entry) reverts unsaved edits.
- **`Alt+` mnemonics**: `Alt+T` (Task keywords), `Alt+A` (Apply task),
  `Alt+P` / `Alt+R` (Pause / Resume monitoring), `Alt+N` (Notifications),
  `Alt+S` (Sound), `Alt+C` (Clear history), `Alt+H` (Window history).
