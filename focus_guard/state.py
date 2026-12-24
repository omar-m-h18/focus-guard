"""Shared state, lock, and JSONL log persistence for focus-guard."""

try:
    import fcntl
except ImportError:
    fcntl = None
import gzip
import json
import os
import re
import shutil
import sys
import tempfile
import time

from .backends import backend

DEFAULT_STATE_DIR = backend.default_state_dir()
DEFAULT_STATE_FILE = os.path.join(DEFAULT_STATE_DIR, "state.json")
DEFAULT_LOG_FILE = os.path.join(DEFAULT_STATE_DIR, "log.jsonl")
DEFAULT_LOCK_FILE = os.path.join(DEFAULT_STATE_DIR, "focus-guard.lock")
DEFAULT_SHOW_REQUEST_FILE = os.path.join(DEFAULT_STATE_DIR, "show.request")
DEFAULT_INSTANCE_KIND_FILE = os.path.join(DEFAULT_STATE_DIR, "instance.kind")
DEFAULT_MAX_LOG_BYTES = 1_048_576  # 1 MB active segment
DEFAULT_LOG_HEARTBEAT_SEC = 15.0
DEFAULT_LOG_RETENTION_DAYS = 7
DEFAULT_LOG_MAX_TOTAL_BYTES = 20 * 1024 * 1024  # 20 MB active + archives


def _ensure_private_dir(path):
    """Create *path* if needed and tighten it to owner-only on POSIX."""
    os.makedirs(path, exist_ok=True)
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass


def ensure_dirs(state_dir=None):
    """Create the state directory if it does not already exist."""
    _ensure_private_dir(state_dir or DEFAULT_STATE_DIR)


def quarantine_file(path):
    """Best-effort rename of a corrupt *path* to ``<path>.corrupt-<UTC>``.

    Collisions add ``-1``, ``-2``, ... suffixes. Returns the quarantine path on
    success or ``None`` when *path* is not a regular file or cannot be moved.
    """
    if not path or not os.path.isfile(path):
        return None
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    base = f"{path}.corrupt-{stamp}"
    candidate = base
    suffix = 1
    while os.path.exists(candidate):
        candidate = f"{base}-{suffix}"
        suffix += 1
    try:
        os.replace(path, candidate)
    except OSError:
        return None
    return candidate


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
    _ensure_private_dir(parent)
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


def request_show(path=None):
    """Atomically ask the running GUI instance to present its window."""
    _atomic_write_json(
        path or DEFAULT_SHOW_REQUEST_FILE,
        {"pid": os.getpid(), "ts": time.time()},
    )


def _instance_kind_path(state_file=None):
    if state_file is None:
        return DEFAULT_INSTANCE_KIND_FILE
    return os.path.join(
        os.path.dirname(os.path.abspath(state_file)), "instance.kind"
    )


def set_instance_kind(kind, state_file=None):
    """Record the running instance kind (``gui`` or ``cli``) beside state."""
    path = _instance_kind_path(state_file)
    try:
        _atomic_write_json(path, {"kind": str(kind)})
    except OSError:
        pass


def get_instance_kind(state_file=None):
    """Return the recorded instance kind, or ``""`` when unknown/missing."""
    path = _instance_kind_path(state_file)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    kind = data.get("kind")
    return kind.strip() if isinstance(kind, str) else ""


def clear_instance_kind(state_file=None):
    """Remove the instance-kind marker, ignoring missing files."""
    try:
        os.unlink(_instance_kind_path(state_file))
    except OSError:
        pass


def consume_show_request(path=None, min_ts=None):
    """Consume and remove a show request; return True when it is actionable.

    Requests with a timestamp older than *min_ts* (left over from a previous
    session) and corrupt files are removed and ignored.
    """
    resolved = path or DEFAULT_SHOW_REQUEST_FILE
    try:
        with open(resolved, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return False
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        data = None
    try:
        os.unlink(resolved)
    except OSError:
        pass
    if not isinstance(data, dict):
        return False
    ts = data.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return False
    if min_ts is not None and float(ts) < float(min_ts):
        return False
    return True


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


def log_segment_paths(log_file=None):
    """Return rotated log segments for *log_file* as ``(index, is_gz, path)``.

    Segments are named ``<log>.N`` or ``<log>.N.gz`` (``N >= 1``), where higher
    indexes are older.
    """
    path = log_file or DEFAULT_LOG_FILE
    parent = os.path.dirname(os.path.abspath(path))
    base = os.path.basename(path)
    pattern = re.compile(r"^" + re.escape(base) + r"\.(\d+)(\.gz)?$")
    segments = []
    try:
        names = os.listdir(parent)
    except OSError:
        return []
    for name in names:
        match = pattern.match(name)
        if not match:
            continue
        segments.append(
            (int(match.group(1)), bool(match.group(2)), os.path.join(parent, name))
        )
    return segments


def _gzip_to(src, dst):
    """Compress *src* into *dst* atomically via temp file + replace."""
    parent = os.path.dirname(os.path.abspath(dst))
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".log.", suffix=".tmp")
    os.close(fd)
    try:
        with open(src, "rb") as fin, gzip.open(tmp, "wb") as fout:
            shutil.copyfileobj(fin, fout)
            fout.flush()
            os.fsync(fout.fileno())
        _replace_with_retry(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _prune_log_segments(path, max_total_bytes, retention_days):
    """Delete archives older than *retention_days* or over *max_total_bytes*."""
    segments = log_segment_paths(path)
    if retention_days and retention_days > 0:
        cutoff = time.time() - float(retention_days) * 86400.0
        kept = []
        for index, is_gz, seg_path in segments:
            try:
                mtime = os.path.getmtime(seg_path)
            except OSError:
                continue
            if mtime < cutoff:
                try:
                    os.unlink(seg_path)
                except OSError:
                    pass
            else:
                kept.append((index, is_gz, seg_path))
        segments = kept

    if not max_total_bytes or max_total_bytes <= 0:
        return

    def _size(p):
        try:
            return os.path.getsize(p)
        except OSError:
            return 0

    total = _size(path) + sum(_size(p) for _i, _g, p in segments)
    # Highest index = oldest segment; prune oldest first until within budget.
    for _index, _is_gz, seg_path in sorted(segments, reverse=True):
        if total <= max_total_bytes:
            break
        seg_size = _size(seg_path)
        try:
            os.unlink(seg_path)
        except OSError:
            continue
        total -= seg_size


def _rotate_log(path):
    """Rotate the active log to ``.1`` and gzip older ``.1`` into ``.2.gz`` etc."""
    segments = log_segment_paths(path)

    # Shift existing archives with index >= 2 up by one (highest first).
    for index, is_gz, seg_path in sorted(segments, reverse=True):
        if index < 2:
            continue
        target = f"{path}.{index + 1}{'.gz' if is_gz else ''}"
        _replace_with_retry(seg_path, target)

    # Preserve any previous .1 / .1.gz as .2.gz.
    plain_1 = f"{path}.1"
    gz_1 = f"{path}.1.gz"
    if os.path.exists(plain_1):
        _gzip_to(plain_1, f"{path}.2.gz")
        try:
            os.unlink(plain_1)
        except OSError:
            pass
    elif os.path.exists(gz_1):
        _replace_with_retry(gz_1, f"{path}.2.gz")

    _replace_with_retry(path, plain_1)


def append_log(
    sample,
    info,
    log_file=None,
    max_bytes=DEFAULT_MAX_LOG_BYTES,
    task=None,
    max_total_bytes=DEFAULT_LOG_MAX_TOTAL_BYTES,
    retention_days=DEFAULT_LOG_RETENTION_DAYS,
):
    """Append a JSONL record to *log_file* with bounded rolling retention.

    When the active file reaches *max_bytes* it rotates to ``.1``; older
    segments are gzipped and pruned by age (*retention_days*) and total size
    (*max_total_bytes*).
    """
    path = log_file or DEFAULT_LOG_FILE
    parent = os.path.dirname(os.path.abspath(path))
    _ensure_private_dir(parent)
    rotated = False
    if (
        max_bytes is not None
        and max_bytes > 0
        and os.path.exists(path)
        and os.path.getsize(path) >= max_bytes
    ):
        _rotate_log(path)
        rotated = True
    rec = {
        "ts": time.time(),
        "title": sample.get("title"),
        "proc": sample.get("proc"),
        "state": info["state"],
        "on_task": bool(info["on_task"]),
        "reason": info.get("reason") or "",
        "alert": bool(info["alert"]),
    }
    if info.get("inactive"):
        rec["inactive"] = True
    if task is not None:
        rec["task"] = task
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if sys.platform != "win32":
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            fd = None
            f.write(json.dumps(rec) + "\n")
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if rotated:
        _prune_log_segments(path, max_total_bytes, retention_days)
