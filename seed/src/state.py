import json
import os
import string
import tempfile
import threading
import time
from pathlib import Path

PROGRESS_FILE = Path(os.getenv("PROGRESS_FILE", "/app/data/progress.json"))
_LOCK = threading.Lock()


def _default_state():
    prefixes = [a + b for a in string.ascii_uppercase for b in string.ascii_uppercase]
    return {
        "queue": prefixes,
        "done": [],
        "failed": [],
        "blocked": [],
        "total_records": 0,
    }


def _read_state():
    if not PROGRESS_FILE.exists():
        return _default_state()
    with PROGRESS_FILE.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _atomic_write(data):
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(5):
        fd, tmp_name = tempfile.mkstemp(dir=str(PROGRESS_FILE.parent), prefix=".tmp-progress-", text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, PROGRESS_FILE)
            return
        except OSError:
            time.sleep(0.2)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass
    raise RuntimeError("failed to persist progress file")


def init_progress():
    with _LOCK:
        state = _read_state()
        if not state.get("queue") and not state.get("done"):
            state = _default_state()
        _atomic_write(state)
        return state


def snapshot():
    with _LOCK:
        return _read_state()


def pop_prefix():
    with _LOCK:
        state = _read_state()
        queue = state.get("queue", [])
        if not queue:
            return None
        prefix = queue.pop(0)
        _atomic_write(state)
        return prefix


def requeue_prefix(prefix: str):
    with _LOCK:
        state = _read_state()
        queue = state.setdefault("queue", [])
        if prefix not in queue and prefix not in state.get("done", []) and prefix not in state.get("failed", []) and prefix not in state.get("blocked", []):
            queue.insert(0, prefix)
            _atomic_write(state)


def mark_done(prefix: str):
    _mark(prefix, "done")


def mark_failed(prefix: str):
    _mark(prefix, "failed")


def mark_blocked(prefix: str):
    _mark(prefix, "blocked")


def _mark(prefix: str, bucket: str):
    with _LOCK:
        state = _read_state()
        if prefix in state.get("queue", []):
            state["queue"].remove(prefix)
        if prefix not in state[bucket]:
            state[bucket].append(prefix)
        _atomic_write(state)


def branch_prefix(prefix: str):
    with _LOCK:
        state = _read_state()
        if prefix in state.get("queue", []):
            state["queue"].remove(prefix)
        seen = set(state.get("queue", [])) | set(state.get("done", [])) | set(state.get("failed", [])) | set(state.get("blocked", []))
        children = [prefix + ch for ch in string.ascii_uppercase if prefix + ch not in seen]
        state["queue"] = children + state.get("queue", [])
        _atomic_write(state)
        return children


def increment_records(n: int):
    with _LOCK:
        state = _read_state()
        state["total_records"] = int(state.get("total_records", 0)) + int(n)
        _atomic_write(state)
