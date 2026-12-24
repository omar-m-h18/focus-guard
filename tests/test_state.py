"""Unit tests for focus_guard.state."""

import gzip
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

from focus_guard import state


def _sample(title="Docs", cls="Navigator", proc="firefox"):
    return {
        "title": title,
        "cls": cls,
        "proc": proc,
        "cwd": "/home/omar",
        "win_id": "0x123",
        "idle_ms": 500,
    }


def _info(on_task=True, st="on_task", off_task_sec=0.0, reason="match", alert=False):
    return {
        "state": st,
        "on_task": on_task,
        "off_task_sec": off_task_sec,
        "reason": reason,
        "alert": alert,
    }


class TestStatePersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_file = os.path.join(self.tmp.name, "state.json")
        self.log_file = os.path.join(self.tmp.name, "log.jsonl")
        self.lock_file = os.path.join(self.tmp.name, "focus-guard.lock")

    def test_write_and_read_state_valid(self):
        state.write_state(
            _sample(),
            _info(on_task=False, st="grace", off_task_sec=12.345, reason="drift", alert=True),
            status="running",
            state_file=self.state_file,
        )
        data, err = state.read_state(self.state_file)
        self.assertIsNone(err)
        self.assertIsInstance(data, dict)
        self.assertEqual(data["status"], "running")
        self.assertEqual(data["pid"], os.getpid())
        self.assertEqual(data["title"], "Docs")
        self.assertEqual(data["class"], "Navigator")
        self.assertEqual(data["proc"], "firefox")
        self.assertEqual(data["state"], "grace")
        self.assertFalse(data["on_task"])
        self.assertEqual(data["off_task_sec"], 12.35)
        self.assertEqual(data["reason"], "drift")
        self.assertTrue(data["alert"])

    def test_read_state_missing(self):
        data, err = state.read_state(self.state_file)
        self.assertIsNone(data)
        self.assertEqual(err, "not_found")

    def test_read_state_invalid_json(self):
        with open(self.state_file, "w") as f:
            f.write("{not valid json")
        data, err = state.read_state(self.state_file)
        self.assertIsNone(data)
        self.assertEqual(err, "invalid")

    def test_read_state_non_dict(self):
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(["a", "b"], f)
        data, err = state.read_state(self.state_file)
        self.assertIsNone(data)
        self.assertEqual(err, "invalid")

    def test_read_state_invalid_utf8(self):
        with open(self.state_file, "wb") as f:
            f.write(b"\xff\xfe\xfd")
        data, err = state.read_state(self.state_file)
        self.assertIsNone(data)
        self.assertEqual(err, "invalid")

    def test_utf8_round_trip(self):
        state.write_state(
            _sample(title="Café — Résumé 🚀"),
            _info(reason="naïve"),
            state_file=self.state_file,
        )
        data, err = state.read_state(self.state_file)
        self.assertIsNone(err)
        self.assertEqual(data["title"], "Café — Résumé 🚀")
        self.assertEqual(data["reason"], "naïve")

        state.append_log(
            _sample(title="Café — Résumé 🚀"),
            _info(reason="naïve"),
            log_file=self.log_file,
        )
        with open(self.log_file, "r", encoding="utf-8") as f:
            rec = json.loads(f.readline())
        self.assertEqual(rec["title"], "Café — Résumé 🚀")

    def test_mark_stopped_updates_existing_and_creates_if_missing(self):
        state.write_state(_sample(), _info(), status="running", state_file=self.state_file)
        state.mark_stopped(self.state_file)
        data, err = state.read_state(self.state_file)
        self.assertIsNone(err)
        self.assertEqual(data["status"], "stopped")
        self.assertEqual(data["title"], "Docs")
        self.assertEqual(data["pid"], os.getpid())

        missing_state = os.path.join(self.tmp.name, "sub", "state.json")
        state.mark_stopped(missing_state)
        data2, err2 = state.read_state(missing_state)
        self.assertIsNone(err2)
        self.assertEqual(data2["status"], "stopped")

    def test_append_log_rotates_at_max_bytes(self):
        for i in range(5):
            state.append_log(
                _sample(title=f"Window {i} " + "x" * 40),
                _info(),
                log_file=self.log_file,
                max_bytes=200,
            )
        backup = f"{self.log_file}.1"
        self.assertTrue(os.path.exists(backup))
        self.assertTrue(os.path.exists(self.log_file))
        with open(self.log_file, "r") as f:
            lines = f.read().strip().splitlines()
        self.assertGreaterEqual(len(lines), 1)
        self.assertLess(len(lines), 5)
        rec = json.loads(lines[-1])
        self.assertIn("ts", rec)
        self.assertIn("title", rec)
        self.assertIn("proc", rec)
        self.assertIn("state", rec)
        self.assertIn("on_task", rec)
        self.assertIn("reason", rec)
        self.assertIn("alert", rec)

    def test_rotation_gzips_older_segments_in_order(self):
        for i in range(4):
            state.append_log(
                _sample(title=f"Window {i}"),
                _info(),
                log_file=self.log_file,
                max_bytes=120,
            )
        segments = {
            index: (is_gz, path)
            for index, is_gz, path in state.log_segment_paths(self.log_file)
        }
        self.assertIn(1, segments)
        self.assertIn(2, segments)
        self.assertIn(3, segments)
        self.assertFalse(segments[1][0])
        self.assertTrue(segments[2][0])
        self.assertTrue(segments[3][0])

        with gzip.open(segments[2][1], "rt", encoding="utf-8") as f:
            older = [json.loads(line) for line in f if line.strip()]
        self.assertIn("Window 1", older[0]["title"])
        with open(self.log_file, "r", encoding="utf-8") as f:
            current = [json.loads(line) for line in f if line.strip()]
        self.assertIn("Window 3", current[-1]["title"])

    def test_rotation_prunes_by_total_size_budget(self):
        for i in range(7):
            state.append_log(
                _sample(title=f"Window {i} " + "x" * 30),
                _info(),
                log_file=self.log_file,
                max_bytes=120,
                max_total_bytes=450,
                retention_days=7,
            )
        segments = state.log_segment_paths(self.log_file)
        total = os.path.getsize(self.log_file) + sum(
            os.path.getsize(path) for _i, _g, path in segments
        )
        self.assertLessEqual(total, 450)
        # Newest active record survives; oldest archives were pruned.
        with open(self.log_file, "r", encoding="utf-8") as f:
            current = [json.loads(line) for line in f if line.strip()]
        self.assertIn("Window 6", current[-1]["title"])
        self.assertTrue(segments)

    def test_rotation_prunes_expired_archives(self):
        with open(self.log_file, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ts": 1.0, "on_task": True}) + "\n")
        old_segment = f"{self.log_file}.5.gz"
        with gzip.open(old_segment, "wt", encoding="utf-8") as f:
            f.write(json.dumps({"ts": 0.0, "on_task": True}) + "\n")
        old_ts = time.time() - 8 * 86400
        os.utime(old_segment, (old_ts, old_ts))

        state.append_log(
            _sample(title="Fresh"),
            _info(),
            log_file=self.log_file,
            max_bytes=1,
            retention_days=7,
        )
        remaining = {
            index: path
            for index, _is_gz, path in state.log_segment_paths(self.log_file)
        }
        self.assertNotIn(6, remaining)
        self.assertNotIn(5, remaining)

    def test_append_log_marks_inactive_records(self):
        info = _info(on_task=False, st="idle", reason="Monitoring paused (idle)")
        info["inactive"] = True
        state.append_log(_sample(), info, log_file=self.log_file)
        with open(self.log_file, "r", encoding="utf-8") as f:
            rec = json.loads(f.readline())
        self.assertIs(rec["inactive"], True)
        self.assertEqual(rec["state"], "idle")

        state.append_log(_sample(), _info(), log_file=self.log_file)
        with open(self.log_file, "r", encoding="utf-8") as f:
            records = [json.loads(line) for line in f if line.strip()]
        self.assertNotIn("inactive", records[1])

    def test_append_log_non_positive_max_bytes_does_not_rotate(self):
        for max_bytes in (0, -10):
            log_path = os.path.join(self.tmp.name, f"log_{max_bytes}.jsonl")
            for i in range(3):
                state.append_log(
                    _sample(title=f"Win {i}"),
                    _info(),
                    log_file=log_path,
                    max_bytes=max_bytes,
                )
            self.assertFalse(os.path.exists(f"{log_path}.1"))
            with open(log_path, "r", encoding="utf-8") as f:
                self.assertEqual(len(f.read().strip().splitlines()), 3)

    def test_append_log_includes_task_only_when_provided(self):
        state.append_log(_sample(), _info(), log_file=self.log_file)
        state.append_log(
            _sample(), _info(), log_file=self.log_file, task="write unit tests"
        )
        with open(self.log_file, "r", encoding="utf-8") as f:
            records = [json.loads(line) for line in f.read().strip().splitlines()]
        self.assertEqual(len(records), 2)
        self.assertNotIn("task", records[0])
        self.assertEqual(records[1]["task"], "write unit tests")

    def test_quarantine_file_renames_and_avoids_collisions(self):
        path = os.path.join(self.tmp.name, "rules.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("corrupt")
        existing = f"{path}.corrupt-20261222T000000Z"
        with open(existing, "w", encoding="utf-8") as f:
            f.write("older")

        with mock.patch.object(
            state.time, "strftime", return_value="20261222T000000Z"
        ):
            moved = state.quarantine_file(path)

        self.assertEqual(moved, f"{existing}-1")
        self.assertFalse(os.path.exists(path))
        with open(moved, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "corrupt")
        with open(existing, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "older")
        self.assertIsNone(state.quarantine_file(os.path.join(self.tmp.name, "missing")))
        self.assertIsNone(state.quarantine_file(self.tmp.name))

    def test_quarantine_file_best_effort_on_rename_failure(self):
        path = os.path.join(self.tmp.name, "rules.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("corrupt")
        with mock.patch.object(state.os, "replace", side_effect=OSError("locked")):
            self.assertIsNone(state.quarantine_file(path))
        self.assertTrue(os.path.exists(path))

    def test_request_show_roundtrip_and_consume_once(self):
        request = os.path.join(self.tmp.name, "show.request")
        state.request_show(request)
        self.assertTrue(os.path.exists(request))
        with open(request, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["pid"], os.getpid())
        self.assertIsInstance(data["ts"], float)

        self.assertTrue(state.consume_show_request(request))
        self.assertFalse(os.path.exists(request))
        self.assertFalse(state.consume_show_request(request))

    def test_consume_show_request_removes_stale_and_corrupt_files(self):
        request = os.path.join(self.tmp.name, "show.request")
        state.request_show(request)
        self.assertFalse(
            state.consume_show_request(request, min_ts=time.time() + 60.0)
        )
        self.assertFalse(os.path.exists(request))

        with open(request, "w", encoding="utf-8") as f:
            f.write("not json")
        self.assertFalse(state.consume_show_request(request))
        self.assertFalse(os.path.exists(request))

        with open(request, "w", encoding="utf-8") as f:
            json.dump({"ts": True}, f)
        self.assertFalse(state.consume_show_request(request))
        self.assertFalse(os.path.exists(request))

    def test_request_show_default_path_constant(self):
        request = os.path.join(self.tmp.name, "default-show.request")
        with mock.patch.object(state, "DEFAULT_SHOW_REQUEST_FILE", request):
            state.request_show()
            self.assertTrue(os.path.exists(request))
            self.assertTrue(state.consume_show_request())
            self.assertFalse(os.path.exists(request))

    def test_instance_kind_roundtrip_and_clear(self):
        state_file = os.path.join(self.tmp.name, "state.json")
        kind_file = os.path.join(self.tmp.name, "instance.kind")
        self.assertEqual(state.get_instance_kind(state_file), "")

        state.set_instance_kind("cli", state_file=state_file)
        self.assertTrue(os.path.exists(kind_file))
        self.assertEqual(state.get_instance_kind(state_file), "cli")
        with open(kind_file, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"kind": "cli"})

        state.clear_instance_kind(state_file=state_file)
        self.assertFalse(os.path.exists(kind_file))
        self.assertEqual(state.get_instance_kind(state_file), "")
        # Idempotent clear + corrupt file is treated as unknown.
        state.clear_instance_kind(state_file=state_file)
        with open(kind_file, "w", encoding="utf-8") as f:
            f.write("not json")
        self.assertEqual(state.get_instance_kind(state_file), "")

    @unittest.skipIf(sys.platform == "win32", "POSIX-only")
    def test_private_state_dir_and_log_permissions(self):
        private_dir = os.path.join(self.tmp.name, "private-state")
        state.ensure_dirs(private_dir)
        self.assertEqual(stat.S_IMODE(os.stat(private_dir).st_mode), 0o700)

        log_path = os.path.join(private_dir, "log.jsonl")
        state.append_log(_sample(), _info(), log_file=log_path)
        self.assertEqual(stat.S_IMODE(os.stat(log_path).st_mode), 0o600)

        # An existing looser log file is tightened on the next append.
        os.chmod(log_path, 0o644)
        state.append_log(_sample(), _info(), log_file=log_path)
        self.assertEqual(stat.S_IMODE(os.stat(log_path).st_mode), 0o600)

    def test_acquire_and_release_lock_contention(self):
        lock1 = state.acquire_lock(self.lock_file)
        self.assertIsNotNone(lock1)
        try:
            lock2 = state.acquire_lock(self.lock_file)
            self.assertIsNone(lock2)
        finally:
            state.release_lock(lock1)

        lock3 = state.acquire_lock(self.lock_file)
        self.assertIsNotNone(lock3)
        state.release_lock(lock3)
        state.release_lock(None)

    @unittest.skipIf(sys.platform == "win32", "POSIX-only")
    def test_acquire_lock_oserror_returns_none(self):
        with mock.patch("focus_guard.state.os.makedirs", side_effect=PermissionError("ro")):
            self.assertIsNone(state.acquire_lock(self.lock_file))
        with mock.patch("builtins.open", side_effect=OSError("cannot open")):
            self.assertIsNone(state.acquire_lock(self.lock_file))

    def test_replace_with_retry_retries_on_transient_permission_error(self):
        with (
            mock.patch(
                "focus_guard.state.os.replace",
                side_effect=[PermissionError("locked1"), PermissionError("locked2"), None],
            ) as replace_mock,
            mock.patch("focus_guard.state.time.sleep") as sleep_mock,
        ):
            state._replace_with_retry("src.tmp", "dst.json", retries=5, delay=0.01)

        self.assertEqual(replace_mock.call_count, 3)
        self.assertEqual(sleep_mock.call_count, 2)
        sleep_mock.assert_called_with(0.01)

    def test_replace_with_retry_raises_after_exhausting_retries(self):
        with (
            mock.patch(
                "focus_guard.state.os.replace",
                side_effect=PermissionError("still locked"),
            ) as replace_mock,
            mock.patch("focus_guard.state.time.sleep") as sleep_mock,
        ):
            with self.assertRaises(PermissionError):
                state._replace_with_retry("src.tmp", "dst.json", retries=3, delay=0.01)

        self.assertEqual(replace_mock.call_count, 3)
        self.assertEqual(sleep_mock.call_count, 2)


if __name__ == "__main__":
    unittest.main()
