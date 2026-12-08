"""focus-guard CLI: start / status / log / summary / rules."""

import argparse
import collections
import json
import os
import shutil
import sys
import tempfile
import time

from . import signals, state, summary
from .matcher import RuleStore, Task
from .monitor import Monitor
from .notifier import bell, notify

_STATE_DIR = state.DEFAULT_STATE_DIR
_STATE_FILE = state.DEFAULT_STATE_FILE
_LOG_FILE = state.DEFAULT_LOG_FILE


def _ensure_dirs():
    state.ensure_dirs(_STATE_DIR)


def _write_state(sample, info):
    state.write_state(sample, info, state_file=_STATE_FILE)


def _log(sample, info):
    state.append_log(sample, info, log_file=_LOG_FILE)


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
    lock_fd = state.acquire_lock(os.path.join(_STATE_DIR, "focus-guard.lock"))
    if lock_fd is None:
        print("focus-guard: another instance is already running", file=sys.stderr)
        return 1
    mon = Monitor(
        args.task,
        grace_sec=args.grace,
        state_file=_STATE_FILE,
        log_file=_LOG_FILE,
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

    pause_kind = None
    print(
        f"focus-guard: started (keywords: {', '.join(mon.task.tokens)}; "
        f"interval={interval:g}s; grace={mon.detector.grace_sec:g}s; "
        f"notify={'on' if notify_on else 'off'}; "
        f"sound={'on' if sound_on else 'off'})"
    )
    try:
        while not stopped["flag"]:
            sample = signals.collect()
            outcome = mon.step(sample, now_mono=time.monotonic())
            kind = outcome["kind"]
            if kind == "self_window":
                pass
            elif kind == "no_window":
                if pause_kind != "no_window":
                    print(f"[{time.strftime('%H:%M:%S')}] waiting: no active window detected")
                    pause_kind = "no_window"
            elif kind == "idle":
                if pause_kind != "idle":
                    print(f"[{time.strftime('%H:%M:%S')}] idle: monitoring paused (waiting for input)")
                    pause_kind = "idle"
            elif kind == "evaluated":
                if pause_kind is not None:
                    print(f"[{time.strftime('%H:%M:%S')}] active: monitoring resumed")
                    pause_kind = None
                info = outcome["info"]
                reason = info.get("reason") or ""
                suffix = f" — {reason}" if reason else ""
                if outcome["state_changed"]:
                    print(f"[{time.strftime('%H:%M:%S')}] state: {info['state']}{suffix}")
                if outcome["trigger_alert"]:
                    if info.get("alert_count", 1) >= 2:
                        msg = (
                            f"Still off-task ({max(1, int(info.get('off_task_sec', 0) // 60))}m): "
                            f"{info.get('reason', '')}"
                        )
                    else:
                        msg = f"Strayed from task '{args.task}': {sample.get('title') or '(none)'}"
                    if outcome["state_changed"]:
                        print(
                            f"[{time.strftime('%H:%M:%S')}] alert: strayed from task '{args.task}'{suffix}"
                        )
                    else:
                        print(f"[{time.strftime('%H:%M:%S')}] alert: {msg}")
                    if info.get("alert_count", 1) >= 2:
                        app_name = (sample.get("proc") or sample.get("cls") or "").strip()
                        if app_name:
                            print(
                                f"  Tip: run 'focus-guard rules trust {app_name}' to allow this app"
                            )
                    if notify_on and not notify(
                        "focus-guard", msg, urgency=info.get("urgency", "normal")
                    ):
                        print(
                            "focus-guard: warning: desktop notification failed (notify-send unavailable or errored)",
                            file=sys.stderr,
                        )
                    if sound_on and not bell():
                        print(
                            "focus-guard: warning: alert sound failed (paplay or bell sound unavailable)",
                            file=sys.stderr,
                        )
            _nap(stopped, interval)
    finally:
        mon.mark_stopped()
        state.release_lock(lock_fd)
    print("focus-guard: stopped")


def cmd_status(args):
    data, err = state.read_state(state_file=_STATE_FILE)
    if err == "not_found":
        print(
            f"focus-guard: no state file found at {_STATE_FILE} (not started or state lost)",
            file=sys.stderr,
        )
        return 1
    if err is not None or data is None:
        print(f"focus-guard: state file unreadable or invalid: {_STATE_FILE}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    raw_state = data.get("state")
    if raw_state == "strayed":
        state_str = "Distracted"
    elif raw_state == "on_task":
        state_str = "On task"
    else:
        state_str = str(raw_state or "unknown")

    title = data.get("title") or "(none)"
    proc = data.get("proc") or "(none)"
    cls = data.get("class") or "(none)"
    reason = data.get("reason") or "(none)"
    idle_ms = data.get("idle_ms")
    if isinstance(idle_ms, (int, float)) and not isinstance(idle_ms, bool):
        idle_str = f"{idle_ms / 1000.0:.1f} s"
    else:
        idle_str = "unknown"

    alert_str = "yes" if data.get("alert") else "no"

    ts = data.get("ts")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        updated_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
        age = time.time() - ts
        if age > 60:
            updated_str = f"{updated_str} (stale: {int(age)}s ago)"
    else:
        updated_str = "unknown"

    run_status = data.get("status")
    pid = data.get("pid")
    if run_status is not None or pid is not None:
        status_label = run_status if run_status is not None else "unknown"
        pid_suffix = f" (pid {pid})" if pid is not None else ""
        print(f"Status: {status_label}{pid_suffix}")
    print(f"State:        {state_str}")
    print(f"Window:       {title}")
    print(f"Process:      {proc} (class: {cls})")
    print(f"Why:          {reason}")
    print(f"Idle:         {idle_str}")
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


def cmd_summary(args):
    if not args.week and args.days <= 0:
        print("focus-guard: --days must be a positive integer", file=sys.stderr)
        return 1
    days = 7 if args.week else args.days
    path = _LOG_FILE if args.file is None else args.file
    records = summary.read_log_records(log_file=path)
    report = summary.summarize(records, days=days)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(summary.format_summary(report))
    return 0


def cmd_rules_list(_args):
    rules = RuleStore().list_rules()
    labels = (
        ("trusted_apps", "Trusted apps"),
        ("flagged_apps", "Flagged apps"),
        ("trusted_keywords", "Trusted keywords"),
        ("flagged_keywords", "Flagged keywords"),
    )
    for kind, label in labels:
        items = rules.get(kind, [])
        joined = ", ".join(items) if items else "(none)"
        print(f"{label}: {joined}")
    return 0


def cmd_rules_trust(args):
    if not RuleStore().trust_app(args.app):
        print("focus-guard: app name must not be empty", file=sys.stderr)
        return 1
    print(f"Trusted app: {args.app.strip().lower()}")
    return 0


def cmd_rules_flag(args):
    if not RuleStore().flag_app(args.app):
        print("focus-guard: app name must not be empty", file=sys.stderr)
        return 1
    print(f"Flagged app: {args.app.strip().lower()}")
    return 0


def cmd_rules_remove(args):
    if not RuleStore().remove_rule(args.kind, args.value):
        print(
            f"focus-guard: rule not found in {args.kind}: {args.value}",
            file=sys.stderr,
        )
        return 1
    print(f"Removed from {args.kind}: {args.value.strip().lower()}")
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
            "  focus-guard log --follow\n"
            "  focus-guard summary --week\n"
            "  focus-guard rules list"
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
            "  focus-guard start --task \"writing report\" --interval 2 --grace 10"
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
        "--grace",
        "--hyst",
        dest="grace",
        type=float,
        default=30.0,
        help="Seconds continuously off-task before alerting (default: 30.0)",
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

    psum = sub.add_parser(
        "summary",
        help="Summarize recorded focus activity over a trailing window",
        description="Aggregate Focus Guard JSONL log records and print a focus summary or JSON report.",
        epilog=(
            "examples:\n"
            "  focus-guard summary\n"
            "  focus-guard summary --week\n"
            "  focus-guard summary --days 3 --json\n"
            "  focus-guard summary --file /path/to/log.jsonl"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    psum.add_argument(
        "--days",
        type=int,
        default=1,
        help="Number of trailing days to summarize (default: 1)",
    )
    psum.add_argument(
        "--week",
        action="store_true",
        help="Shortcut for --days 7",
    )
    psum.add_argument(
        "--file",
        help="Custom JSONL log path (defaults to log.jsonl)",
    )
    psum.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON summary",
    )
    psum.set_defaults(func=cmd_summary)

    pr = sub.add_parser(
        "rules",
        help="Manage trusted and flagged app/keyword rules",
        description="List, add, or remove user-defined app and keyword rules.",
    )
    pr.set_defaults(func=lambda _args: (pr.print_help(), 1)[1])
    rsub = pr.add_subparsers(dest="rules_cmd", metavar="ACTION", help="Rule actions")

    pr_list = rsub.add_parser("list", help="List all trusted and flagged rules")
    pr_list.set_defaults(func=cmd_rules_list)

    pr_trust = rsub.add_parser("trust", help="Trust an app name or window class")
    pr_trust.add_argument("app", help="App process name or WM_CLASS to trust")
    pr_trust.set_defaults(func=cmd_rules_trust)

    pr_flag = rsub.add_parser("flag", help="Flag an app name or window class as a distraction")
    pr_flag.add_argument("app", help="App process name or WM_CLASS to flag")
    pr_flag.set_defaults(func=cmd_rules_flag)

    pr_remove = rsub.add_parser("remove", help="Remove a rule")
    pr_remove.add_argument("kind", choices=RuleStore.RULE_KINDS, help="Rule category")
    pr_remove.add_argument("value", help="Rule value to remove")
    pr_remove.set_defaults(func=cmd_rules_remove)

    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 1
    rc = args.func(args)
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())