"""Shared state, lock, and JSONL log persistence for focus-guard."""

try:
    import fcntl
except ImportError:
    fcntl = None
import json
import os
import sys
import tempfile
import time

from .backends import backend

DEFAULT_STATE_DIR = backend.default_state_dir()
DEFAULT_STATE_FILE = os.path.join(DEFAULT_STATE_DIR, "state.json")
DEFAULT_LOG_FILE = os.path.join(DEFAULT_STATE_DIR, "log.jsonl")
DEFAULT_LOCK_FILE = os.path.join(DEFAULT_STATE_DIR, "focus-guard.lock")
DEFAULT_MAX_LOG_BYTES = 1_048_576  # 1 MB


def ensure_dirs(state_dir=None):
    """Create the state directory if it does not already exist."""
    os.makedirs(state_dir or DEFAULT_STATE_DIR, exist_ok=True)


def _replace_with_retry(src, dst, retries=5, delay=0.015):
    """Replace *dst* with *src*, retrying on ``PermissionError``."""
    attempts = max(1, retries)
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt >= attempts - 1:
                raise
            time.sleep(delay)


def _atomic_write_json(path, data):
    """Atomically write *data* as JSON to *path* using mkstemp + fsync + replace."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".state.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        _replace_with_retry(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def acquire_lock(lock_path=None):
    """Acquire an exclusive non-blocking file lock.

    Returns the open file object on success, or ``None`` if already locked or
    an ``OSError`` occurs.
    """
    path = lock_path or DEFAULT_LOCK_FILE
    if sys.platform == "win32":
        return backend.acquire_lock(path)
    parent = os.path.dirname(os.path.abspath(path))
    f = None
    try:
        os.makedirs(parent, exist_ok=True)
        f = open(path, "a+", encoding="utf-8")
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        f.seek(0)
        f.truncate()
        f.write(f"{os.getpid()}\n")
        f.flush()
        return f
    except OSError:
        if f is not None:
            try:
                f.close()
            except OSError:
                pass
        return None


def release_lock(lock_fd):
    """Release and close *lock_fd* safely, ignoring ``OSError``."""
    if sys.platform == "win32":
        backend.release_lock(lock_fd)
        return
    if lock_fd is None:
        return
    try:
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        lock_fd.close()
    except OSError:
        pass


def write_state(sample, info, status="running", state_file=None):
    """Atomically write the current monitoring state to *state_file*."""
    path = state_file or DEFAULT_STATE_FILE
    data = {
        "ts": time.time(),
        "pid": os.getpid(),
        "status": status,
        "title": sample.get("title"),
        "class": sample.get("cls"),
        "proc": sample.get("proc"),
        "cwd": sample.get("cwd"),
        "win_id": sample.get("win_id"),
        "idle_ms": sample.get("idle_ms"),
        "state": info["state"],
        "on_task": bool(info["on_task"]),
        "off_task_sec": round(info["off_task_sec"], 2),
        "reason": info.get("reason") or "",
        "alert": bool(info["alert"]),
    }
    _atomic_write_json(path, data)


def read_state(state_file=None):
    """Read and parse *state_file*.

    Returns ``(data_dict, None)`` on success, ``(None, "not_found")`` if
    missing, or ``(None, "invalid")`` on read/parse error or non-dict JSON.
    """
    path = state_file or DEFAULT_STATE_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, "not_found"
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None, "invalid"
    if not isinstance(data, dict):
        return None, "invalid"
    return data, None


def mark_stopped(state_file=None):
    """Update *state_file* in place to mark the monitor as stopped."""
    path = state_file or DEFAULT_STATE_FILE
    data, err = read_state(path)
    if err is not None or data is None:
        data = {}
    data["status"] = "stopped"
    data["ts"] = time.time()
    data["pid"] = os.getpid()
    _atomic_write_json(path, data)


def append_log(sample, info, log_file=None, max_bytes=DEFAULT_MAX_LOG_BYTES, task=None):
    """Append a JSONL record to *log_file*, rotating to ``.1`` at *max_bytes*."""
    path = log_file or DEFAULT_LOG_FILE
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    if (
        max_bytes is not None
        and max_bytes > 0
        and os.path.exists(path)
        and os.path.getsize(path) >= max_bytes
    ):
        _replace_with_retry(path, f"{path}.1")
    rec = {
        "ts": time.time(),
        "title": sample.get("title"),
        "proc": sample.get("proc"),
        "state": info["state"],
        "on_task": bool(info["on_task"]),
        "reason": info.get("reason") or "",
        "alert": bool(info["alert"]),
    }
    if task is not None:
        rec["task"] = task
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
