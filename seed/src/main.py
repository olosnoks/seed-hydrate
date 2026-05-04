import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import db, state
from .fetcher import fetch_prefix

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
)
logger = logging.getLogger(__name__)

WORKERS = int(os.getenv("WORKERS", "5"))
WORKER_STAGGER = float(os.getenv("WORKER_STAGGER", "1.0"))
RESULT_LIMIT = int(os.getenv("RESULT_LIMIT", "1999"))
MAX_SESSIONS = int(os.getenv("MAX_SESSIONS", "20"))
CIRCUIT_BREAKER_THRESHOLD = int(os.getenv("CIRCUIT_BREAKER_THRESHOLD", "5"))
CIRCUIT_BREAKER_SLEEP = int(os.getenv("CIRCUIT_BREAKER_SLEEP", "900"))
MAX_PREFIX_BLOCKS = int(os.getenv("MAX_PREFIX_BLOCKS", "3"))

_consecutive_failures = 0
_failure_lock = threading.Lock()
_prefix_block_counts = {}
_prefix_block_lock = threading.Lock()


def _record_failure():
    global _consecutive_failures
    with _failure_lock:
        _consecutive_failures += 1
        if _consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
            logger.warning("Circuit breaker open for %s seconds", CIRCUIT_BREAKER_SLEEP)
            time.sleep(CIRCUIT_BREAKER_SLEEP)
            db.reset_session_cooldowns()
            _consecutive_failures = 0


def _record_success():
    global _consecutive_failures
    with _failure_lock:
        _consecutive_failures = 0


def worker(worker_index: int):
    while True:
        prefix = state.pop_prefix()
        if prefix is None:
            logger.info("worker %s: queue exhausted", worker_index)
            return

        session = None
        try:
            session = db.acquire_session(timeout_seconds=300)
            if not session:
                logger.warning("worker %s: no session available for prefix %s", worker_index, prefix)
                state.requeue_prefix(prefix)
                time.sleep(5)
                continue

            result = fetch_prefix(prefix, session)
            if result.status == "ok" and result.total_results > RESULT_LIMIT:
                children = state.branch_prefix(prefix)
                logger.info("worker %s: branched %s into %s children", worker_index, prefix, len(children))
                _record_success()
                continue

            if result.status == "ok":
                rows = result.rows or []
                if rows:
                    inserted = db.upsert_businesses(rows)
                    state.increment_records(inserted)
                state.mark_done(prefix)
                logger.info("worker %s: done %s (%s rows)", worker_index, prefix, len(rows))
                _record_success()
                continue

            if result.status == "blocked":
                with _prefix_block_lock:
                    _prefix_block_counts[prefix] = _prefix_block_counts.get(prefix, 0) + 1
                    hits = _prefix_block_counts[prefix]
                if hits >= MAX_PREFIX_BLOCKS:
                    db.wipe_session_profile(session["profile_dir"])
                    state.mark_blocked(prefix)
                else:
                    state.requeue_prefix(prefix)
                _record_failure()
                logger.warning("worker %s: blocked on %s (%s)", worker_index, prefix, hits)
                continue

            state.mark_failed(prefix)
            _record_failure()
            logger.error("worker %s: failed %s: %s", worker_index, prefix, result.message)

        except Exception as exc:
            state.mark_failed(prefix)
            _record_failure()
            logger.exception("worker %s: unhandled error for %s: %s", worker_index, prefix, exc)
        finally:
            if session:
                db.release_session(session["id"])


def main():
    db.init_db()
    db.reset_session_cooldowns()
    state.init_progress()
    db.get_or_create_sessions(MAX_SESSIONS)

    futures = []
    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        for i in range(WORKERS):
            if i:
                time.sleep(WORKER_STAGGER)
            futures.append(executor.submit(worker, i + 1))

        for future in as_completed(futures):
            future.result()

    summary = state.snapshot()
    logger.info("seed complete: %s", summary)


if __name__ == "__main__":
    main()
