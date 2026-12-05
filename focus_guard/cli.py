"""focus-guard CLI: start / status / log."""

import argparse
import collections
import json
import os
import shutil
import sys
import tempfile
import time

from . import signals
from .detector import Detector
from .matcher import Affinity, Task
from .notifier import bell, notify

_STATE_DIR = os.path.expanduser("~/.local/state/focus-guard")
_STATE_FILE = os.path.join(_STATE_DIR, "state.json")
_LOG_FILE = os.path.join(_STATE_DIR, "log.jsonl")


def _ensure_dirs():
    os.makedirs(_STATE_DIR, exist_ok=True)


def _write_state(sample, info):
    data = {
        "ts": time.time(),
        "title": sample.get("title"),
        "class": sample.get("cls"),
        "proc": sample.get("proc"),
        "cwd": sample.get("cwd"),
        "win_id": sample.get("win_id"),
        "idle_ms": sample.get("idle_ms"),
        "affinity": round(info["affinity"], 4),
        "D": round(info["D"], 4),
        "E": round(info["E"], 4),
        "state": info["state"],
        "alert": bool(info["alert"]),
    }
    fd, tmp = tempfile.mkstemp(dir=_STATE_DIR, prefix=".state.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _STATE_FILE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _log(sample, info):
    rec = {
        "ts": time.time(),
        "title": sample.get("title"),
        "state": info["state"],
        "affinity": round(info["affinity"], 4),
        "D": round(info["D"], 4),
        "E": round(info["E"], 4),
        "alert": bool(info["alert"]),
    }
    with open(_LOG_FILE, "a") as f:
        f.write(json.dumps(rec) + "\n")


def _idle_active(sample):
    im = sample.get("idle_ms")
    return im is not None and im > 30000


def _nap(stopped, interval):
    """Sleep in <=0.1 s slices, breaking early if a stop was requested."""
    end = time.monotonic() + max(float(interval), 0.0)
    while time.monotonic() < end:
        if stopped["flag"]:
            return
        time.sleep(min(0.1, max(end - time.monotonic(), 0.0)))


def cmd_start(args):
    _ensure_dirs()
    task = Task(args.task)
    if not task.tokens:
        print("focus-guard: --task must contain at least one keyword", file=sys.stderr)
        return 1
    aff = Affinity(task)
    detector = Detector(
        enter=args.enter,
        exit=args.exit,
        hyst=args.hyst,
        evidence_enter=args.evidence_enter,
    )
    interval = args.interval if (args.interval is not None and args.interval > 0) else 1.0
    notify_on = args.notify
    sound_on = args.sound
    stopped = {"flag": False}

    def _stop(signum, frame):
        stopped["flag"] = True

    import signal as _signal

    _signal.signal(_signal.SIGINT, _stop)
    _signal.signal(_signal.SIGTERM, _stop)

    last_alert = False
    last_state = "on_task"
    was_idle = False
    no_win = False
    print(
        f"focus-guard: started (keywords: {', '.join(task.tokens)}; "
        f"interval={interval:g}s; notify={'on' if notify_on else 'off'}; "
        f"sound={'on' if sound_on else 'off'})"
    )
    while not stopped["flag"]:
        sample = signals.collect()
        has_win = signals.has_active_window(sample)
        is_idle = _idle_active(sample)
        if has_win and not is_idle:
            if was_idle or no_win:
                print(f"[{time.strftime('%H:%M:%S')}] active: monitoring resumed")
                was_idle = False
                no_win = False
            info = detector.update(time.time() * 1000.0, aff(sample))
            _write_state(sample, info)
            _log(sample, info)
            if info["alert"] and not last_alert:
                msg = f"Strayed from task '{args.task}': {sample.get('title') or '(none)'}"
                if info["state"] == last_state:
                    print(
                        f"[{time.strftime('%H:%M:%S')}] alert: strayed from task '{args.task}' "
                        f"(affinity={info['affinity']:.2f}, D={info['D']:.2f}, E={info['E']:.3f})"
                    )
                if notify_on and not notify("focus-guard", msg):
                    print(
                        "focus-guard: warning: desktop notification failed (notify-send unavailable or errored)",
                        file=sys.stderr,
                    )
                if sound_on and not bell():
                    print(
                        "focus-guard: warning: alert sound failed (paplay or bell sound unavailable)",
                        file=sys.stderr,
                    )
            if info["state"] != last_state:
                print(f"[{time.strftime('%H:%M:%S')}] state: {info['state']} "
                      f"(affinity={info['affinity']:.2f}, D={info['D']:.2f}, E={info['E']:.3f})")
            last_alert = info["alert"]
            last_state = info["state"]
            _nap(stopped, interval)
        else:
            if is_idle:
                if not was_idle:
                    print(f"[{time.strftime('%H:%M:%S')}] idle: monitoring paused (waiting for input)")
                    was_idle = True
                if has_win:
                    no_win = False
            else:
                was_idle = False
                if not no_win:
                    print(f"[{time.strftime('%H:%M:%S')}] window: no active window (monitoring paused)")
                    no_win = True
            _nap(stopped, interval)
            continue
    print("focus-guard: stopped")


def _format_num(value, fmt):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return format(value, fmt)
    return "unknown"


def cmd_status(args):
    if not os.path.exists(_STATE_FILE):
        print(
            f"focus-guard: no state file found at {_STATE_FILE} (not started or state lost)",
            file=sys.stderr,
        )
        return 1
    try:
        with open(_STATE_FILE) as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        print(f"focus-guard: state file unreadable or invalid: {_STATE_FILE}", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print(f"focus-guard: state file unreadable or invalid: {_STATE_FILE}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    raw_state = data.get("state")
    if raw_state == "strayed":
        state_str = "Strayed"
    elif raw_state == "on_task":
        state_str = "On task"
    else:
        state_str = str(raw_state or "unknown")

    title = data.get("title") or "(none)"
    proc = data.get("proc") or "(none)"
    cls = data.get("class") or "(none)"
    idle_ms = data.get("idle_ms")
    if isinstance(idle_ms, (int, float)) and not isinstance(idle_ms, bool):
        idle_str = f"{idle_ms / 1000.0:.1f} s"
    else:
        idle_str = "unknown"

    affinity_str = _format_num(data.get("affinity"), ".3f")
    d_str = _format_num(data.get("D"), ".3f")
    e_str = _format_num(data.get("E"), ".3f")
    alert_str = "yes" if data.get("alert") else "no"

    ts = data.get("ts")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        updated_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
        age = time.time() - ts
        if age > 60:
            updated_str = f"{updated_str} (stale: {int(age)}s ago)"
    else:
        updated_str = "unknown"

    print(f"State:        {state_str}")
    print(f"Window:       {title}")
    print(f"Process:      {proc} (class: {cls})")
    print(f"Idle:         {idle_str}")
    print(f"Affinity:     {affinity_str}")
    print(f"Drift (D):    {d_str}")
    print(f"Evidence (E): {e_str}")
    print(f"Alert:        {alert_str}")
    print(f"Last updated: {updated_str}")
    return 0


def cmd_log(args):
    import subprocess as sp

    if args.lines <= 0:
        print("focus-guard: --lines must be a positive integer", file=sys.stderr)
        return 1

    path = _LOG_FILE if args.file is None else args.file
    if not os.path.exists(path):
        print(f"focus-guard: log file not found: {path}", file=sys.stderr)
        return 1
    if not os.path.isfile(path):
        print(f"focus-guard: not a file: {path}", file=sys.stderr)
        return 1
    if args.follow:
        if not shutil.which("tail"):
            print("focus-guard: tail not found", file=sys.stderr)
            return 1
        out = sp.Popen(["tail", "-f", path])
        try:
            return out.wait()
        except KeyboardInterrupt:
            if out.poll() is None:
                out.terminate()
            try:
                out.wait(timeout=2)
            except sp.TimeoutExpired:
                out.kill()
                out.wait()
            return 0
    try:
        with open(path) as f:
            if args.tail:
                print("".join(collections.deque(f, maxlen=args.lines)), end="")
            else:
                print(f.read(), end="")
    except OSError as exc:
        print(f"focus-guard: cannot read log file {path}: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="focus-guard",
        description="Offline task-drift monitor for Linux/X11.",
        epilog=(
            "examples:\n"
            "  focus-guard start --task \"python terminal focus\" --notify --sound\n"
            "  focus-guard status\n"
            "  focus-guard status --json\n"
            "  focus-guard log --tail --lines 20\n"
            "  focus-guard log --follow"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND", help="Available commands")

    ps = sub.add_parser(
        "start",
        help="Monitor active window drift against a task",
        description="Sample the active X11 window at a fixed interval and alert when focus strays from task keywords.",
        epilog=(
            "examples:\n"
            "  focus-guard start --task \"python terminal focus\" --notify --sound\n"
            "  focus-guard start --task \"writing report\" --interval 2 --hyst 10"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ps.add_argument(
        "--task",
        required=True,
        help="Task description or space-separated keywords to stay focused on (required)",
    )
    ps.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Sampling interval in seconds (> 0, default: 1.0)",
    )
    ps.add_argument(
        "--enter",
        type=float,
        default=0.80,
        help="Drift score D threshold in [0.0, 1.0] to enter strayed state (default: 0.80)",
    )
    ps.add_argument(
        "--exit",
        type=float,
        default=0.60,
        help="Drift score D threshold in [0.0, 1.0] to return to on_task state (default: 0.60)",
    )
    ps.add_argument(
        "--hyst",
        type=float,
        default=5.0,
        help="Seconds D must remain >= --enter before marking strayed (default: 5.0)",
    )
    ps.add_argument(
        "--evidence-enter",
        type=float,
        default=0.5,
        help="Decayed evidence E threshold in [0.0, 1.0] to trigger an alert (default: 0.5)",
    )
    ps.add_argument(
        "--notify",
        action="store_true",
        help="Send a desktop notification via notify-send when an alert fires",
    )
    ps.add_argument(
        "--sound",
        action="store_true",
        help="Play the system bell via paplay when an alert fires",
    )
    ps.set_defaults(func=cmd_start)

    pst = sub.add_parser(
        "status",
        help="Show the latest recorded monitoring status",
        description="Read the latest Focus Guard state snapshot and display a human-readable summary or JSON.",
        epilog=(
            "examples:\n"
            "  focus-guard status\n"
            "  focus-guard status --json"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    pst.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON status",
    )
    pst.set_defaults(func=cmd_status)

    pl = sub.add_parser(
        "log",
        help="Inspect the Focus Guard JSONL event log",
        description="Display or stream logged sampling records from the Focus Guard JSONL log file.",
        epilog=(
            "examples:\n"
            "  focus-guard log --tail\n"
            "  focus-guard log --tail -n 25\n"
            "  focus-guard log --follow\n"
            "  focus-guard log --file /path/to/log.jsonl"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    pl.add_argument(
        "--file",
        help="Path to log file (default: ~/.local/state/focus-guard/log.jsonl)",
    )
    pl.add_argument(
        "--follow",
        action="store_true",
        help="Stream new log lines continuously (like tail -f)",
    )
    pl.add_argument(
        "--tail",
        action="store_true",
        help="Print only the trailing lines (count controlled by --lines)",
    )
    pl.add_argument(
        "-n",
        "--lines",
        type=int,
        default=10,
        help="Number of trailing lines to show with --tail (default: 10)",
    )
    pl.set_defaults(func=cmd_log)

    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 1
    rc = args.func(args)
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())