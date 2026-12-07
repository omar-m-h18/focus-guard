"""Unit tests for focus_guard.state."""

import json
import os
import tempfile
import unittest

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
        with open(self.state_file, "w") as f:
            json.dump(["a", "b"], f)
        data, err = state.read_state(self.state_file)
        self.assertIsNone(data)
        self.assertEqual(err, "invalid")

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


if __name__ == "__main__":
    unittest.main()
