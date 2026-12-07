# focus-guard

Offline micro-tool that monitors what you are doing on Linux/X11 and detects
when you stray from your task. Rules + math only (no model, no network).

## Verdict (from research)

- This machine: Intel Core i5-2430M (2.4 GHz, no AVX2), 3.7 GiB RAM (~0.85 GiB
  free), no GPU, no pip (apt only).
- Fine-tuning a tiny model is not viable: no torch/onnxruntime in apt repos,
  LoRA of even the smallest feasible LLM needs ~2.4 GiB peak, and time is the
  binding constraint (minutes per step on this CPU).
- Handcrafted rules + lightweight grace-period state machine run at
  ~milliseconds per second, ~20 MB RSS, fully offline.

## What it monitors (per sample, 1 Hz default)

- Active window id, title, WM_CLASS
- The active window's process (comm) and cwd (via /proc)
- Any http(s) URL in the window title
- Idle time (ms since last input, via the XScreenSaver libXss extension)

## How it works (Detection)

- **Stopword-aware goal parsing** (`Task`): parses `--task` (or the GUI goal
  entry) into lowercase alphanumeric keywords, stripping common stopwords
  (e.g. `am`, `doing`, `focus`, `for`, `goal`, `on`, `the`, `to`, `with`) while
  falling back to all tokens if every word is a stopword.
- **Persistent user rules** (`RuleStore` at
  `~/.local/state/focus-guard/rules.json`): user-defined `trusted_apps`,
  `flagged_apps`, `trusted_keywords`, and `flagged_keywords` take precedence
  over built-in heuristics.
- **Built-in distraction keywords**: known distraction terms (e.g. `youtube`,
  `reddit`, `tiktok`, `instagram`, `twitter`, `netflix`, `twitch`, `facebook`,
  `9gag`) immediately flag a window as off-task, unless the keyword is part of
  your current goal.
- **Multi-signal matching** (`Evaluator`): matches goal keywords against
  `WM_CLASS`, `proc`, `title`, `cwd`, and `url` using exact token matches,
  prefix matches (for goal tokens of 3+ characters), and built-in app aliases
  (e.g. `terminal`/`cli`/`shell`, `code`/`coding`/`programming`/`editor`,
  `browser`/`web`).
- **Grace period & recovery** (`Detector`): transitions from `on_task` to
  `strayed` after `--grace` continuous seconds off-task (default `30 s`),
  firing a one-shot alert; recovers to `on_task` after `2` consecutive
  on-task samples (`recover_samples=2`), re-arming alerts.

## CLI

    ./focus-guard start --task "focus guard python terminal" [--interval 1]
        [--grace 30] [--notify] [--sound]
    ./focus-guard status [--json]
    ./focus-guard log [--file PATH] [--follow] [--tail] [--lines N]
    ./focus-guard rules {list,trust,flag,remove}

- `start`: monitors the active window at `--interval` seconds (default `1`)
  with `--grace` seconds before alerting (default `30`; `--hyst` is accepted as
  an alias). Alerts default to **off**; pass `--notify` for desktop
  notifications and/or `--sound` for the alert bell.
- `status`: prints a plain-English summary (including `State`, `Window`,
  `Process`, `Why`, `Idle`, `Alert`, `Last updated`) of
  `~/.local/state/focus-guard/state.json` (or raw JSON with `--json`).
- `log`: prints `~/.local/state/focus-guard/log.jsonl` (or `--file PATH`);
  `--follow` streams new lines via `tail -f`, and `--tail` prints the last
  `--lines` (default 10) lines.
- `rules`: manages persistent rules in `~/.local/state/focus-guard/rules.json`:
  - `rules list` — show all trusted/flagged apps and keywords
  - `rules trust <app>` — trust an app process name or `WM_CLASS`
  - `rules flag <app>` — flag an app process name or `WM_CLASS` as a distraction
  - `rules remove <kind> <value>` — remove a rule from `trusted_apps`,
    `flagged_apps`, `trusted_keywords`, or `flagged_keywords`

Dependencies (apt): `x11-utils` (`xprop`), `wmctrl`, `libnotify-bin`
(`notify-send`), `pulseaudio-utils` (`paplay`), `sound-theme-freedesktop`
(`bell.oga`), `zenity` (graphical launch error/status dialogs), `libxss1`,
`procps`; GUI needs `python3-gi` + `gir1.2-gtk-3.0`.

## Files

- focus_guard/signals.py - X11/proc/idle signal collection
- focus_guard/matcher.py - goal parsing (`Task`), persistent rules (`RuleStore`), rule/alias evaluator (`Evaluator`)
- focus_guard/detector.py - grace-period state machine (`grace_sec`, `recover_samples`)
- focus_guard/notifier.py - notify-send + paplay/pw-play/canberra bell
- focus_guard/cli.py - start/status/log/rules
- focus_guard/gui.py - GTK3 GUI (hero status card, "Why?" explanation, Trust/Flag/Manage rules, activity log)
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

    python3 -m focus_guard.gui [--task "..."] [--interval 1] [--grace 30] [--sound] [--no-notify]

Opens a GTK3 window (`Focus Guard`) with a plain-English status card, `"Why?"`
explanation, one-click rule controls, and a collapsible activity log. Requires
`python3-gi` (`Gtk 3`) and an X display (Wayland is unsupported). Closing the
window exits the process. Focusing the Focus Guard window itself is ignored
during sampling, preserving the current status and last external window.

Alert defaults: GUI desktop notifications default to **on** (disable at startup
with `--no-notify` or toggle in-app); sound alerts default to **off** (enable
at startup with `--sound` or toggle in-app); grace period defaults to `30`
seconds (`--grace` or via the in-GUI `Alert after:` selector).

In-GUI controls & shortcuts:

- **What are you working on?** + **Set Goal**: enter a plain-English goal or
  keywords and press `Enter` or click **Set Goal** to update the goal and reset
  drift detection.
- **Hero status card & "Why?"**: displays the current state (`ON TASK`,
  `DISTRACTED`, `PAUSED`, or `IDLE — PAUSED`) alongside a plain-English `"Why?"`
  explanation of the verdict.
- **Trust this app** / **Flag as distraction** / **Manage rules…**: one-click
  rule actions for the active app, plus a rules manager dialog to inspect or
  remove saved rules.
- **Pause monitoring / Resume monitoring**: toggle button to pause or resume
  sampling and drift detection.
- **Notifications** / **Sound**: checkboxes to toggle desktop notifications and
  the alert bell sound live.
- **Alert after:** (`15s` / `30s` / `45s` / `60s`): selector to adjust the
  off-task grace period live.
- **Clear history**: clears the displayed `Recent activity` log without
  resetting drift state.
- **Recent activity**: collapsible log expander showing recent window samples
  and verdicts.
- **Keyboard shortcuts**: `Ctrl+Q` quits, `Ctrl+L` focuses the goal entry,
  `Escape` (in the goal entry) reverts unsaved edits.
- **`Alt+` mnemonics**: `Alt+W` (What are you working on?), `Alt+G` (Set Goal),
  `Alt+T` (Trust this app), `Alt+F` (Flag as distraction), `Alt+M` (Manage
  rules…), `Alt+P` / `Alt+R` (Pause / Resume monitoring), `Alt+N`
  (Notifications), `Alt+S` (Sound), `Alt+C` (Clear history), `Alt+A` (Recent
  activity).
