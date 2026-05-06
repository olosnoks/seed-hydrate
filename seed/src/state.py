import json
import os
import string
import tempfile
import threading
import time
from pathlib import Path

PROGRESS_FILE = Path(os.getenv("PROGRESS_FILE", "/app/data/progress.json"))
_LOCK = threading.Lock()

# Character sets used for prefix generation and branching
ALPHA = list(string.ascii_uppercase)
DIGITS = list(string.digits)  # "0" through "9"
ALPHANUM = DIGITS + ALPHA      # "0"-"9" then "A"-"Z"


def _alpha_roots() -> list[str]:
    """Original AA-ZZ roots for letter-leading business names."""
    return [a + b for a in ALPHA for b in ALPHA]


def _integer_roots() -> list[str]:
    """
    Two-character roots for number-leading business names: 00-09, 0A-0Z,
    10-19, 1A-1Z, ... 90-99, 9A-9Z.  Single-digit roots trigger Akamai WAF.
    """
    return [d + c for d in DIGITS for c in ALPHANUM]


def _is_integer_root(prefix: str) -> bool:
    """True for any prefix whose first character is a digit."""
    return bool(prefix) and prefix[0].isdigit()


def _all_roots() -> list[str]:
    """Integer roots first, then alpha roots."""
    return _integer_roots() + _alpha_roots()


def child_charset(prefix: str) -> list[str]:
    """
    Return the character set to use when branching a prefix.
    - Numeric-leading prefixes branch into full alphanumeric set.
    - Alpha-leading prefixes branch into uppercase letters as before.
    """
    if _is_integer_root(prefix):
        return ALPHANUM
    return ALPHA


def _default_state() -> dict:
    return {
        "queue": _all_roots(),
        "done": [],
        "failed": [],
        "blocked": [],
        "total_records": 0,
    }


def _read_state() -> dict:
    if not PROGRESS_FILE.exists():
        return _default_state()
    with PROGRESS_FILE.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _atomic_write(data: dict) -> None:
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(5):
        fd, tmp_name = tempfile.mkstemp(
            dir=str(PROGRESS_FILE.parent), prefix=".tmp-progress-", text=True
        )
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
                    os.remove(tmp_name):
                except OSError:
                    pass
    raise RuntimeError("failed to persist progress file")


def init_progress() -> dict:
    with _LOCK:
        state = _read_state()
        if not state.get("queue") and not state.get("done"):
            state = _default_state()
        _atomic_write(state)
        return state


def backfill_integer_roots() -> list[str]:
    """
    One-time migration: prepend any integer roots that are not already
    present anywhere in the current state (queue / done / failed / blocked).
    Safe to call on an existing progress.json — it is a no-op when all
    integer roots are already tracked.
    Returns the list of roots that were actually added.
    """
    with _LOCK:
        state = _read_state()
        seen = (
            set(state.get("queue", []))
            | set(state.get("done", []))
            | set(state.get("failed", []))
            | set(state.get("blocked", []))
        )
        missing = [r for r in _integer_roots() if r not in seen]
        if missing:
            state["queue"] = missing + state.get("queue", [])
            _atomic_write(state)
        return missing


def rescue_blocked_integer_roots() -> list[str]:
    """
    Move blocked integer roots back to the front of the queue so they can be
    retried on the next startup. Keeps non-integer blocked prefixes untouched.
    Returns the list of rescued integer roots.
    """
    with _LOCK:
        state = _read_state()
        blocked = state.get("blocked", [])
        rescued = [p for p in blocked if _is_integer_root(p)]
        if not rescued:
            return []

        state["blocked"] = [p for p in blocked if not _is_integer_root(p)]

        existing_queue = state.get("queue", [])
        deduped_rescued = [p for p in rescued if p not in existing_queue]
        state["queue"] = deduped_rescued + existing_queue
        _atomic_write(state)
        return deduped_rescued


def snapshot() -> dict:
    with _LOCK:
        return _read_state()


def pop_prefix() -> str | None:
    with _LOCK:
        state = _read_state()
        queue = state.get("queue", [])
        if not queue:
            return None
        prefix = queue.pop(0)
        _atomic_write(state)
        return prefix


def requeue_prefix(prefix: str) -> None:
    with _LOCK:
        state = _read_state()
        queue = state.setdefault("queue", [])
        if (
            prefix not in queue
            and prefix not in state.get("done", [])
            and prefix not in state.get("failed", [])
            and prefix not in state.get("blocked", [])
        ):
            queue.insert(0, prefix)
            _atomic_write(state)


def mark_done(prefix: str) -> None:
    _mark(prefix, "done")


def mark_failed(prefix: str) -> None:
    _mark(prefix, "failed")


def mark_blocked(prefix: str) -> None:
    _mark(prefix, "blocked")


def _mark(prefix: str, bucket: str) -> None:
    with _LOCK:
        state = _read_state()
        if prefix in state.get("queue", []):
            state["queue"].remove(prefix)
        if prefix not in state[bucket]:
            state[bucket].append(prefix)
        _atomic_write(state)


def branch_prefix(prefix: str) -> list[str]:
    """
    Replace *prefix* in the queue with its children.
    Children are derived using child_charset() so that:
      - numeric-leading prefixes expand with full alphanumeric set (7A -> 7A0..7AZ)
      - alpha-leading prefixes expand with letters               (AA -> AAA..AAZ)
    """
    with _LOCK:
        state = _read_state()
        if prefix in state.get("queue", []):
            state["queue"].remove(prefix)
        seen = (
            set(state.get("queue", []))
            | set(state.get("done", []))
            | set(state.get("failed", []))
            | set(state.get("blocked", []))
        )
        children = [
            prefix + ch
            for ch in child_charset(prefix)
            if prefix + ch not in seen
        ]
        state["queue"] = children + state.get("queue", [])
        _atomic_write(state)
        return children


def increment_records(n: int) -> None:
    with _LOCK:
        state = _read_state()
        state["total_records"] = int(state.get("total_records", 0)) + int(n)
        _atomic_write(state)
