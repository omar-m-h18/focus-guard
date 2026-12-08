"""Unit tests for focus_guard.cli."""

import contextlib
import io
import json
import os
import signal
import subprocess
import tempfile
import time
import types
import unittest
from unittest import mock

from focus_guard import cli, gui


class _CliTempStateMixin:
    """Redirect CLI state/log paths to an isolated TemporaryDirectory per test."""

    def setUp(self):
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.state_dir = os.path.join(self._tmpdir.name, "state")
        self.state_file = os.path.join(self.state_dir, "state.json")
        self.log_file = os.path.join(self.state_dir, "log.jsonl")
        self.rules_file = os.path.join(self.state_dir, "rules.json")
        patcher = mock.patch.multiple(
            cli,
            _STATE_DIR=self.state_dir,
            _STATE_FILE=self.state_file,
            _LOG_FILE=self.log_file,
        )
        rules_patcher = mock.patch.object(
            cli.RuleStore, "DEFAULT_PATH", self.rules_file
        )
        patcher.start()
        rules_patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(rules_patcher.stop)


class TestIdleAndStatus(_CliTempStateMixin, unittest.TestCase):
    def test_idle_active_boundaries(self):
        self.assertFalse(cli._idle_active({"idle_ms": None}))
        self.assertFalse(cli._idle_active({"idle_ms": 0}))
        self.assertFalse(cli._idle_active({"idle_ms": 30000}))
        self.assertTrue(cli._idle_active({"idle_ms": 30001}))

    def test_cmd_status_missing_file(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["status"])
        self.assertEqual(rc, 1)
        self.assertIn("no state file", err.getvalue())

    def test_write_state_and_cmd_status_json(self):
        cli._ensure_dirs()
        sample = {
            "title": "editor.py",
            "cls": "Code",
            "proc": "code",
            "cwd": "/tmp/proj",
            "win_id": "0x2a",
            "idle_ms": 500,
        }
        info = {
            "state": "on_task",
            "on_task": True,
            "off_task_sec": 0.0,
            "reason": "Matched goal keyword 'editor'",
            "alert": False,
        }
        cli._write_state(sample, info)

        # Ensure atomic temp file was cleaned up / replaced.
        self.assertEqual(os.listdir(self.state_dir), ["state.json"])

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["status", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["title"], "editor.py")
        self.assertEqual(parsed["class"], "Code")
        self.assertEqual(parsed["proc"], "code")
        self.assertEqual(parsed["cwd"], "/tmp/proj")
        self.assertEqual(parsed["win_id"], "0x2a")
        self.assertEqual(parsed["idle_ms"], 500)
        self.assertEqual(parsed["state"], "on_task")
        self.assertTrue(parsed["on_task"])
        self.assertEqual(parsed["off_task_sec"], 0.0)
        self.assertEqual(parsed["reason"], "Matched goal keyword 'editor'")
        self.assertFalse(parsed["alert"])

    def test_write_state_and_cmd_status_human_readable(self):
        cli._ensure_dirs()
        sample = {
            "title": "editor.py",
            "cls": "Code",
            "proc": "code",
            "cwd": "/tmp/proj",
            "win_id": "0x2a",
            "idle_ms": 2500,
        }
        info = {
            "state": "on_task",
            "on_task": True,
            "off_task_sec": 0.0,
            "reason": "Matched goal keyword 'editor'",
            "alert": False,
        }
        cli._write_state(sample, info)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["status"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("Status: running (pid", out)
        self.assertIn("State:", out)
        self.assertIn("On task", out)
        self.assertIn("editor.py", out)
        self.assertIn("code (class: Code)", out)
        self.assertIn("Why:", out)
        self.assertIn("Matched goal keyword 'editor'", out)
        self.assertIn("2.5 s", out)
        self.assertIn("Alert:", out)
        self.assertIn("no", out)
        self.assertIn("Last updated:", out)
        self.assertNotIn("stale", out)

    def test_cmd_status_stale_timestamp_indicator(self):
        cli._ensure_dirs()
        stale_data = {
            "ts": time.time() - 125.0,
            "title": "YouTube",
            "class": "firefox",
            "proc": "firefox",
            "idle_ms": 1000,
            "state": "strayed",
            "on_task": False,
            "off_task_sec": 12.0,
            "reason": "Distraction detected: youtube",
            "alert": True,
        }
        with open(self.state_file, "w") as f:
            json.dump(stale_data, f)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["status"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("Distracted", out)
        self.assertIn("Distraction detected: youtube", out)
        self.assertIn("yes", out)
        self.assertIn("stale:", out)

    def test_cmd_status_invalid_json(self):
        cli._ensure_dirs()
        with open(self.state_file, "w") as f:
            f.write("{not valid json")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["status"])
        self.assertEqual(rc, 1)
        self.assertIn("unreadable or invalid", err.getvalue())

    def test_cmd_status_non_object_json_returns_1(self):
        cli._ensure_dirs()
        with open(self.state_file, "w") as f:
            f.write("[]")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["status"])
        self.assertEqual(rc, 1)
        self.assertIn("unreadable or invalid", err.getvalue())


class TestLog(_CliTempStateMixin, unittest.TestCase):
    def test_cmd_log_missing_file(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["log"])
        self.assertEqual(rc, 1)
        self.assertIn("not found", err.getvalue())

    def test_cmd_log_directory_returns_1(self):
        cli._ensure_dirs()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["log", "--file", self.state_dir])
        self.assertEqual(rc, 1)
        self.assertIn("not a file", err.getvalue())

    def test_cmd_log_full_read(self):
        cli._ensure_dirs()
        content = '{"n": 1}\n{"n": 2}\n'
        with open(self.log_file, "w") as f:
            f.write(content)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["log"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), content)

    def test_cmd_log_tail_prints_last_10_lines(self):
        cli._ensure_dirs()
        lines = [f"line-{i}\n" for i in range(1, 16)]
        with open(self.log_file, "w") as f:
            f.writelines(lines)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["log", "--tail"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "".join(lines[-10:]))

    def test_cmd_log_tail_custom_lines_n(self):
        cli._ensure_dirs()
        lines = [f"line-{i}\n" for i in range(1, 16)]
        with open(self.log_file, "w") as f:
            f.writelines(lines)

        for flag in ("--lines", "-n"):
            with self.subTest(flag=flag):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = cli.main(["log", "--tail", flag, "3"])
                self.assertEqual(rc, 0)
                self.assertEqual(out.getvalue(), "".join(lines[-3:]))

    def test_cmd_log_invalid_lines_returns_1(self):
        cli._ensure_dirs()
        with open(self.log_file, "w") as f:
            f.write("line-1\n")

        for val in ("0", "-2"):
            with self.subTest(val=val):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = cli.main(["log", "--tail", "--lines", val])
                self.assertEqual(rc, 1)
                self.assertIn("positive integer", err.getvalue())

    def test_cmd_log_follow_missing_tail(self):
        cli._ensure_dirs()
        with open(self.log_file, "w") as f:
            f.write("entry\n")

        err = io.StringIO()
        with (
            mock.patch("focus_guard.cli.shutil.which", return_value=None),
            contextlib.redirect_stderr(err),
        ):
            rc = cli.main(["log", "--follow"])
        self.assertEqual(rc, 1)
        self.assertIn("tail not found", err.getvalue())

    def test_cmd_log_follow_handles_keyboard_interrupt_cleanly(self):
        cli._ensure_dirs()
        with open(self.log_file, "w") as f:
            f.write("entry\n")

        proc = mock.MagicMock()
        proc.wait.side_effect = [KeyboardInterrupt, 0]
        proc.poll.return_value = None

        with (
            mock.patch("focus_guard.cli.shutil.which", return_value="/usr/bin/tail"),
            mock.patch("subprocess.Popen", return_value=proc) as popen_mock,
        ):
            rc = cli.main(["log", "--follow"])

        self.assertEqual(rc, 0)
        popen_mock.assert_called_once_with(["tail", "-f", self.log_file])
        proc.terminate.assert_called_once_with()
        proc.kill.assert_not_called()
        self.assertEqual(proc.wait.call_count, 2)

    def test_cmd_log_follow_keyboard_interrupt_kills_on_timeout(self):
        cli._ensure_dirs()
        with open(self.log_file, "w") as f:
            f.write("entry\n")

        proc = mock.MagicMock()
        proc.wait.side_effect = [
            KeyboardInterrupt,
            subprocess.TimeoutExpired(cmd=["tail"], timeout=2),
            0,
        ]
        proc.poll.return_value = None

        with (
            mock.patch("focus_guard.cli.shutil.which", return_value="/usr/bin/tail"),
            mock.patch("subprocess.Popen", return_value=proc),
        ):
            rc = cli.main(["log", "--follow"])

        self.assertEqual(rc, 0)
        proc.terminate.assert_called_once_with()
        proc.kill.assert_called_once_with()
        self.assertEqual(proc.wait.call_count, 3)


class TestHelp(unittest.TestCase):
    def _capture_help(self, func, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            func(argv)
        self.assertEqual(ctx.exception.code, 0)
        return out.getvalue()

    def test_cli_root_and_subcommand_help_contain_descriptions(self):
        root_help = " ".join(self._capture_help(cli.main, ["--help"]).split())
        self.assertIn("Offline task-drift monitor", root_help)
        self.assertIn("examples:", root_help)

        start_help = " ".join(self._capture_help(cli.main, ["start", "--help"]).split())
        self.assertIn("Sample the active X11 window", start_help)
        self.assertIn("--grace", start_help)
        self.assertIn("--hyst", start_help)
        self.assertIn("Seconds continuously off-task before alerting", start_help)
        self.assertIn("default: 30.0", start_help)
        self.assertIn("default: 1.0", start_help)
        self.assertIn("examples:", start_help)

        status_help = " ".join(self._capture_help(cli.main, ["status", "--help"]).split())
        self.assertIn("Output raw JSON status", status_help)
        self.assertIn("--json", status_help)
        self.assertIn("examples:", status_help)

        log_help = " ".join(self._capture_help(cli.main, ["log", "--help"]).split())
        self.assertIn("--lines", log_help)
        self.assertIn("default: 10", log_help)
        self.assertIn("examples:", log_help)

        summary_help = " ".join(self._capture_help(cli.main, ["summary", "--help"]).split())
        self.assertIn("--days", summary_help)
        self.assertIn("--week", summary_help)
        self.assertIn("--file", summary_help)
        self.assertIn("--json", summary_help)
        self.assertIn("examples:", summary_help)

        rules_help = " ".join(self._capture_help(cli.main, ["rules", "--help"]).split())
        self.assertIn("list", rules_help)
        self.assertIn("trust", rules_help)
        self.assertIn("flag", rules_help)
        self.assertIn("remove", rules_help)

    def test_gui_help_contains_descriptions(self):
        gui_help = " ".join(self._capture_help(gui.main, ["--help"]).split())
        self.assertIn("GTK3 desktop task-drift monitor", gui_help)
        self.assertIn("--task", gui_help)
        self.assertIn("--interval", gui_help)
        self.assertIn("--sound", gui_help)
        self.assertIn("--no-notify", gui_help)


class TestStart(_CliTempStateMixin, unittest.TestCase):
    def _run_start(
        self,
        argv,
        samples,
        timestamps,
        notify_ok=True,
        bell_ok=True,
        wall_timestamps=None,
    ):
        """Run `cli.main(argv)` deterministically over mocked samples and time."""
        idx = {"i": 0}
        current_ts = {"val": timestamps[0] if timestamps else 1000.0}
        current_wall = {
            "val": wall_timestamps[0] if wall_timestamps else current_ts["val"]
        }
        handlers = {}
        nap_count = {"n": 0}

        def fake_signal(signum, handler):
            handlers[signum] = handler

        def fake_collect():
            i = idx["i"]
            idx["i"] += 1
            if i < len(timestamps):
                current_ts["val"] = timestamps[i]
            if wall_timestamps is not None:
                if i < len(wall_timestamps):
                    current_wall["val"] = wall_timestamps[i]
            elif i < len(timestamps):
                current_wall["val"] = timestamps[i]
            return samples[i]

        def fake_nap(stopped, _interval):
            nap_count["n"] += 1
            if nap_count["n"] >= len(samples):
                handlers[signal.SIGINT](signal.SIGINT, None)

        fake_time = types.SimpleNamespace(
            time=lambda: current_wall["val"],
            strftime=time.strftime,
            monotonic=lambda: current_ts["val"],
            sleep=lambda _s: None,
        )

        out = io.StringIO()
        err = io.StringIO()
        with (
            mock.patch("signal.signal", side_effect=fake_signal),
            mock.patch.object(cli.signals, "collect", side_effect=fake_collect),
            mock.patch.object(cli, "time", fake_time),
            mock.patch.object(cli, "_nap", side_effect=fake_nap),
            mock.patch.object(cli, "notify", return_value=notify_ok) as notify_mock,
            mock.patch.object(cli, "bell", return_value=bell_ok) as bell_mock,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            rc = cli.main(argv)

        return rc, out.getvalue(), err.getvalue(), notify_mock, bell_mock

    def test_start_tokenless_task_returns_1(self):
        for argv in (
            ["start", "--task", ""],
            ["start", "--task=---"],
            ["start", "--task", "   "],
        ):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = cli.main(argv)
                self.assertEqual(rc, 1)
                self.assertIn("at least one keyword", err.getvalue())

    def test_start_acquires_and_releases_lock_and_marks_stopped(self):
        on_task = {
            "win_id": "0x200",
            "title": "python coding",
            "cls": "Alacritty",
            "proc": "python",
            "cwd": "/home/user/coding",
            "url": None,
            "idle_ms": 50,
        }
        with (
            mock.patch.object(cli.state, "acquire_lock", wraps=cli.state.acquire_lock) as acq_mock,
            mock.patch.object(cli.state, "release_lock", wraps=cli.state.release_lock) as rel_mock,
            mock.patch.object(cli.state, "mark_stopped", wraps=cli.state.mark_stopped) as stop_mock,
        ):
            rc, _out, _err, _n, _b = self._run_start(
                ["start", "--task", "python coding"],
                [on_task],
                [1000.0],
            )
        self.assertEqual(rc, 0)
        acq_mock.assert_called_once_with(os.path.join(self.state_dir, "focus-guard.lock"))
        rel_mock.assert_called_once()
        stop_mock.assert_called_once_with(state_file=self.state_file)
        with open(self.state_file) as f:
            self.assertEqual(json.load(f)["status"], "stopped")

    def test_start_returns_1_when_lock_is_held(self):
        lock_path = os.path.join(self.state_dir, "focus-guard.lock")
        held = cli.state.acquire_lock(lock_path)
        self.assertIsNotNone(held)
        self.addCleanup(cli.state.release_lock, held)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["start", "--task", "python coding"])
        self.assertEqual(rc, 1)
        self.assertIn("another instance is already running", err.getvalue())

    def test_start_off_task_drift_strays_and_alerts_once(self):
        off_task = {
            "win_id": "0x100",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/home/user",
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        samples = [dict(off_task) for _ in range(5)]
        timestamps = [1000.0, 1001.0, 1002.0, 1003.0, 1004.0]

        rc, out, _err, notify_mock, bell_mock = self._run_start(
            ["start", "--task", "python coding", "--grace", "2.0", "--notify", "--sound"],
            samples,
            timestamps,
        )

        self.assertEqual(rc, 0)
        self.assertIn("state: strayed —", out)
        notify_mock.assert_called_once()
        bell_mock.assert_called_once_with()

        with open(self.state_file) as f:
            state = json.load(f)
        self.assertEqual(state["state"], "strayed")
        self.assertFalse(state["on_task"])
        self.assertGreaterEqual(state["off_task_sec"], 2.0)
        self.assertIn("youtube", state["reason"].lower())

        with open(self.log_file) as f:
            records = [json.loads(line) for line in f]
        self.assertEqual(len(records), 5)
        self.assertEqual(sum(1 for r in records if r["alert"]), 1)
        self.assertTrue(any(r["state"] == "strayed" and r["alert"] for r in records))
        self.assertTrue(all("reason" in r and "on_task" in r and "alert" in r for r in records))

    def test_start_on_task_stays_on_task_without_alerts(self):
        on_task = {
            "win_id": "0x200",
            "title": "python coding",
            "cls": "Alacritty",
            "proc": "python",
            "cwd": "/home/user/coding",
            "url": "https://docs.python.org/coding",
            "idle_ms": 50,
        }
        samples = [dict(on_task) for _ in range(5)]
        timestamps = [1000.0, 1001.0, 1002.0, 1003.0, 1004.0]

        rc, out, _err, notify_mock, bell_mock = self._run_start(
            ["start", "--task", "python coding", "--grace", "2.0", "--notify", "--sound"],
            samples,
            timestamps,
        )

        self.assertEqual(rc, 0)
        self.assertNotIn("state: strayed", out)
        notify_mock.assert_not_called()
        bell_mock.assert_not_called()

        with open(self.state_file) as f:
            state = json.load(f)
        self.assertEqual(state["state"], "on_task")
        self.assertTrue(state["on_task"])
        self.assertEqual(state["off_task_sec"], 0.0)
        self.assertFalse(state["alert"])

        with open(self.log_file) as f:
            records = [json.loads(line) for line in f]
        self.assertEqual(len(records), 5)
        self.assertEqual(sum(1 for r in records if r["alert"]), 0)
        self.assertTrue(all(r["state"] == "on_task" for r in records))

    def test_start_idle_skips_detector_and_log_updates(self):
        idle_sample = {
            "win_id": "0x300",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 35000,
        }
        rc, _out, _err, notify_mock, bell_mock = self._run_start(
            ["start", "--task", "python coding", "--notify", "--sound"],
            [idle_sample, idle_sample],
            [],
        )

        self.assertEqual(rc, 0)
        with open(self.state_file) as f:
            state_data = json.load(f)
        self.assertEqual(state_data["status"], "stopped")
        self.assertNotIn("state", state_data)
        self.assertFalse(os.path.exists(self.log_file))
        notify_mock.assert_not_called()
        bell_mock.assert_not_called()

    def test_start_no_active_window_skips_updates(self):
        samples = [
            {"win_id": None, "idle_ms": 0},
            {"win_id": "0x0", "idle_ms": 0},
        ]
        rc, out, _err, notify_mock, bell_mock = self._run_start(
            ["start", "--task", "python coding"],
            samples,
            [],
        )

        self.assertEqual(rc, 0)
        with open(self.state_file) as f:
            state_data = json.load(f)
        self.assertEqual(state_data["status"], "stopped")
        self.assertNotIn("state", state_data)
        self.assertFalse(os.path.exists(self.log_file))
        self.assertEqual(out.count("no active window"), 1)
        notify_mock.assert_not_called()
        bell_mock.assert_not_called()

    def test_start_prints_startup_confirmation(self):
        on_task = {
            "win_id": "0x200",
            "title": "python coding",
            "cls": "Alacritty",
            "proc": "python",
            "cwd": "/home/user/coding",
            "url": None,
            "idle_ms": 50,
        }
        rc, out, _err, _notify_mock, _bell_mock = self._run_start(
            ["start", "--task", "python coding", "--interval", "2", "--grace", "5", "--notify"],
            [on_task],
            [1000.0],
        )

        self.assertEqual(rc, 0)
        self.assertIn("focus-guard: started", out)
        self.assertIn("coding, python", out)
        self.assertIn("interval=2s", out)
        self.assertIn("grace=5s", out)
        self.assertIn("notify=on", out)
        self.assertIn("sound=off", out)

    def test_start_idle_and_resume_deduplicated(self):
        active = {
            "win_id": "0x200",
            "title": "python coding",
            "cls": "Alacritty",
            "proc": "python",
            "cwd": "/home/user/coding",
            "url": None,
            "idle_ms": 50,
        }
        idle = dict(active, idle_ms=35000)
        rc, out, _err, _notify_mock, _bell_mock = self._run_start(
            ["start", "--task", "python coding"],
            [active, idle, idle, active],
            [1000.0, 1001.0, 1002.0, 1003.0],
        )

        self.assertEqual(rc, 0)
        self.assertEqual(out.count("idle: monitoring paused (waiting for input)"), 1)
        self.assertEqual(out.count("active: monitoring resumed"), 1)

    def test_start_alert_after_strayed_prints_stdout_notice(self):
        off_task = {
            "win_id": "0x100",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/home/user",
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        samples = [dict(off_task) for _ in range(4)]
        timestamps = [1000.0, 1001.0, 1002.0, 1003.0]

        rc, out, err, notify_mock, bell_mock = self._run_start(
            [
                "start",
                "--task",
                "python coding",
                "--grace",
                "1.0",
                "--notify",
                "--sound",
            ],
            samples,
            timestamps,
        )

        self.assertEqual(rc, 0)
        self.assertIn("state: strayed —", out)
        self.assertIn("alert: strayed from task 'python coding' —", out)
        self.assertEqual(err, "")
        notify_mock.assert_called_once()
        bell_mock.assert_called_once_with()

    def test_start_escalating_alert_urgency_and_repeat_stdout(self):
        off_task = {
            "win_id": "0x100",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/home/user",
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        samples = [dict(off_task), dict(off_task)]
        timestamps = [1000.0, 1060.0]
        outcomes = [
            {
                "kind": "evaluated",
                "state_changed": True,
                "trigger_alert": True,
                "info": {
                    "state": "strayed",
                    "on_task": False,
                    "off_task_sec": 2.0,
                    "reason": "Distracting domain 'youtube.com'",
                    "alert": True,
                    "alert_count": 1,
                    "urgency": "normal",
                },
            },
            {
                "kind": "evaluated",
                "state_changed": False,
                "trigger_alert": True,
                "info": {
                    "state": "strayed",
                    "on_task": False,
                    "off_task_sec": 125.0,
                    "reason": "Distracting domain 'youtube.com'",
                    "alert": True,
                    "alert_count": 2,
                    "urgency": "critical",
                },
            },
        ]

        with mock.patch.object(cli.Monitor, "step", side_effect=outcomes):
            rc, out, err, notify_mock, _bell_mock = self._run_start(
                ["start", "--task", "python coding", "--grace", "1.0", "--notify"],
                samples,
                timestamps,
            )

        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertEqual(notify_mock.call_count, 2)
        first_call, second_call = notify_mock.call_args_list
        self.assertEqual(
            first_call,
            mock.call(
                "focus-guard",
                "Strayed from task 'python coding': Cat Videos - YouTube",
                urgency="normal",
            ),
        )
        self.assertEqual(
            second_call,
            mock.call(
                "focus-guard",
                "Still off-task (2m): Distracting domain 'youtube.com'",
                urgency="critical",
            ),
        )
        self.assertIn(
            "alert: Still off-task (2m): Distracting domain 'youtube.com'",
            out,
        )
        self.assertIn(
            "  Tip: run 'focus-guard rules trust firefox' to allow this app",
            out,
        )

    def test_start_escalation_trust_tip_edges(self):
        # alert_count=1 should not print tip; alert_count=2 falls back to cls; empty proc+cls prints no tip
        s1 = {"win_id": "0x1", "title": "Distraction", "cls": "app1", "proc": "app1", "cwd": "", "url": "", "idle_ms": 0}
        s2 = {"win_id": "0x2", "title": "Distraction", "cls": "MyApp", "proc": "", "cwd": "", "url": "", "idle_ms": 0}
        s3 = {"win_id": "0x3", "title": "Distraction", "cls": "", "proc": "  ", "cwd": "", "url": "", "idle_ms": 0}
        outcomes = [
            {
                "kind": "evaluated",
                "state_changed": True,
                "trigger_alert": True,
                "info": {"state": "strayed", "on_task": False, "off_task_sec": 2.0, "reason": "off", "alert": True, "alert_count": 1, "urgency": "normal"},
            },
            {
                "kind": "evaluated",
                "state_changed": False,
                "trigger_alert": True,
                "info": {"state": "strayed", "on_task": False, "off_task_sec": 65.0, "reason": "off", "alert": True, "alert_count": 2, "urgency": "critical"},
            },
            {
                "kind": "evaluated",
                "state_changed": False,
                "trigger_alert": True,
                "info": {"state": "strayed", "on_task": False, "off_task_sec": 125.0, "reason": "off", "alert": True, "alert_count": 3, "urgency": "critical"},
            },
        ]
        with mock.patch.object(cli.Monitor, "step", side_effect=outcomes):
            rc, out, err, _notify_mock, _bell_mock = self._run_start(
                ["start", "--task", "coding", "--grace", "1.0"],
                [s1, s2, s3],
                [1000.0, 1060.0, 1120.0],
            )
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertNotIn("rules trust app1", out)
        self.assertIn("  Tip: run 'focus-guard rules trust MyApp' to allow this app", out)
        self.assertEqual(out.count("Tip: run 'focus-guard rules trust"), 1)

    def test_start_failed_notify_and_bell_warn_on_stderr(self):
        off_task = {
            "win_id": "0x100",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/home/user",
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        samples = [dict(off_task) for _ in range(5)]
        timestamps = [1000.0, 1001.0, 1002.0, 1003.0, 1004.0]

        rc, _out, err, notify_mock, bell_mock = self._run_start(
            ["start", "--task", "python coding", "--hyst", "2.0", "--notify", "--sound"],
            samples,
            timestamps,
            notify_ok=False,
            bell_ok=False,
        )

        self.assertEqual(rc, 0)
        notify_mock.assert_called_once()
        bell_mock.assert_called_once_with()
        self.assertIn("desktop notification failed", err)
        self.assertIn("alert sound failed", err)

    def test_start_wall_clock_jump_does_not_disrupt_grace_timing(self):
        off_task = {
            "win_id": "0x100",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/home/user",
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        samples = [dict(off_task) for _ in range(4)]
        mono_timestamps = [100.0, 102.0, 104.0, 106.0]
        wall_timestamps = [5000.0, 1000.0, 999999.0, 500.0]

        rc, _out, _err, notify_mock, bell_mock = self._run_start(
            ["start", "--task", "python coding", "--grace", "5.0", "--notify", "--sound"],
            samples,
            mono_timestamps,
            wall_timestamps=wall_timestamps,
        )

        self.assertEqual(rc, 0)
        notify_mock.assert_called_once()
        bell_mock.assert_called_once_with()

        with open(self.state_file) as f:
            state_data = json.load(f)
        self.assertEqual(state_data["state"], "strayed")
        self.assertEqual(state_data["off_task_sec"], 6.0)

        with open(self.log_file) as f:
            records = [json.loads(line) for line in f]
        self.assertEqual(len(records), 4)
        self.assertEqual([r["state"] for r in records], ["on_task", "on_task", "on_task", "strayed"])
        self.assertEqual([r["alert"] for r in records], [False, False, False, True])

    def test_start_ignores_own_pid_samples(self):
        on_task = {
            "win_id": "0x200",
            "pid": os.getpid() + 1,
            "title": "python coding",
            "cls": "Alacritty",
            "proc": "python",
            "cwd": "/home/user/coding",
            "url": None,
            "idle_ms": 50,
        }
        own_pid_off_task = {
            "win_id": "0x999",
            "pid": os.getpid(),
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/home/user",
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 50,
        }
        samples = [
            on_task,
            dict(own_pid_off_task),
            dict(own_pid_off_task),
            dict(own_pid_off_task),
        ]
        timestamps = [1000.0, 1001.0, 1002.0, 1003.0]

        rc, out, err, notify_mock, bell_mock = self._run_start(
            ["start", "--task", "python coding", "--grace", "1.0", "--notify", "--sound"],
            samples,
            timestamps,
        )

        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertNotIn("strayed", out)
        self.assertNotIn("no active window", out)
        self.assertNotIn("monitoring paused", out)
        self.assertNotIn("monitoring resumed", out)
        notify_mock.assert_not_called()
        bell_mock.assert_not_called()

        with open(self.state_file) as f:
            state_data = json.load(f)
        self.assertEqual(state_data["status"], "stopped")
        self.assertEqual(state_data["state"], "on_task")
        self.assertEqual(state_data["title"], "python coding")

        with open(self.log_file) as f:
            records = [json.loads(line) for line in f]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["title"], "python coding")


class TestRules(_CliTempStateMixin, unittest.TestCase):
    def test_rules_no_action_returns_1(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["rules"])
        self.assertEqual(rc, 1)
        self.assertIn("list", out.getvalue())

    def test_rules_list_empty(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["rules", "list"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("Trusted apps: (none)", text)
        self.assertIn("Flagged apps: (none)", text)
        self.assertIn("Trusted keywords: (none)", text)
        self.assertIn("Flagged keywords: (none)", text)

    def test_rules_trust_flag_list_and_remove(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["rules", "trust", "Code"])
        self.assertEqual(rc, 0)
        self.assertIn("Trusted app: code", out.getvalue())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["rules", "flag", "Discord"])
        self.assertEqual(rc, 0)
        self.assertIn("Flagged app: discord", out.getvalue())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["rules", "list"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("Trusted apps: code", text)
        self.assertIn("Flagged apps: discord", text)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["rules", "remove", "trusted_apps", "Code"])
        self.assertEqual(rc, 0)
        self.assertIn("Removed from trusted_apps: code", out.getvalue())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["rules", "list"])
        self.assertEqual(rc, 0)
        self.assertIn("Trusted apps: (none)", out.getvalue())
        self.assertIn("Flagged apps: discord", out.getvalue())

    def test_rules_remove_missing_returns_1(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["rules", "remove", "flagged_apps", "nonexistent"])
        self.assertEqual(rc, 1)
        self.assertIn("rule not found", err.getvalue())

    def test_rules_empty_app_returns_1(self):
        for action in ("trust", "flag"):
            with self.subTest(action=action):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = cli.main(["rules", action, "   "])
                self.assertEqual(rc, 1)
                self.assertIn("must not be empty", err.getvalue())


class TestSummary(_CliTempStateMixin, unittest.TestCase):
    def _write_records(self, path, records):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")

    def test_summary_empty_log(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["summary"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), "No activity recorded in this period.")

        cli._ensure_dirs()
        with open(self.log_file, "w", encoding="utf-8") as f:
            f.write("")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["summary"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), "No activity recorded in this period.")

    def test_summary_populated_log_human_readable(self):
        now = time.time()
        records = [
            {"ts": now - 3 * 86400.0, "proc": "steam", "on_task": False, "alert": True},
            {"ts": now - 60.0, "proc": "code", "on_task": True, "alert": False},
            {"ts": now - 58.0, "proc": "code", "on_task": True, "alert": False},
            {"ts": now - 56.0, "proc": "firefox", "on_task": False, "alert": True},
        ]
        self._write_records(self.log_file, records)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["summary"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("Focus summary (last 1 day, 3 samples):", text)
        self.assertIn("Focus rate:       66.7%", text)
        self.assertIn("Focused time:     3s", text)
        self.assertIn("Off-task time:    2s", text)
        self.assertIn("Longest streak:   3s", text)
        self.assertIn("Alerts:           1", text)
        self.assertIn("Top distractions: firefox (2s)", text)

    def test_summary_week_and_custom_file(self):
        now = time.time()
        custom_log = os.path.join(self._tmpdir.name, "custom.jsonl")
        records = [
            {"ts": now - 10 * 86400.0, "proc": "vlc", "on_task": False, "alert": True},
            {"ts": now - 3 * 86400.0, "proc": "steam", "on_task": False, "alert": True},
            {"ts": now - 60.0, "proc": "code", "on_task": True, "alert": False},
        ]
        self._write_records(custom_log, records)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["summary", "--week", "--file", custom_log])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("Focus summary (last 7 days, 2 samples):", text)
        self.assertIn("Focus rate:       50.0%", text)
        self.assertIn("Top distractions: steam (1s)", text)
        self.assertNotIn("vlc", text)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["summary", "--week", "--days", "0", "--file", custom_log])
        self.assertEqual(rc, 0)
        self.assertIn("last 7 days, 2 samples", out.getvalue())

    def test_summary_json(self):
        now = time.time()
        records = [
            {"ts": now - 60.0, "proc": "code", "on_task": True, "alert": False},
            {"ts": now - 58.0, "proc": "code", "on_task": True, "alert": False},
            {"ts": now - 56.0, "proc": "firefox", "on_task": False, "alert": True},
        ]
        self._write_records(self.log_file, records)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["summary", "--days", "2", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["days"], 2)
        self.assertEqual(data["samples"], 3)
        self.assertEqual(data["on_task_samples"], 2)
        self.assertEqual(data["off_task_samples"], 1)
        self.assertEqual(data["focus_pct"], 66.7)
        self.assertEqual(data["alerts"], 1)
        self.assertEqual(data["top_distractions"], [["firefox", 1]])
        self.assertEqual(data["top_apps"], [["code", 2], ["firefox", 1]])

    def test_summary_invalid_days_returns_1(self):
        for val in ("0", "-2"):
            with self.subTest(val=val):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = cli.main(["summary", "--days", val])
                self.assertEqual(rc, 1)
                self.assertIn("--days", err.getvalue())


if __name__ == "__main__":
    unittest.main()
