import logging
import os
import threading
import time

from .db import init_db
from .fetcher import fetch_prefix
from .state import (
    init_progress,
    backfill_integer_roots,
    rescue_blocked_integer_roots,
    pop_prefix,
    mark_done,
    mark_failed,
    mark_blocked,
    branch_prefix,
    increment_records,
    snapshot,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

WORKERS = int(os.getenv("WORKERS", "1"))
# Default stagger raised to 8s so workers don't all slam the site at once.
# Each worker warmup + navigate = ~6-10s, so 8s keeps them from overlapping.
WORKER_STAGGER = float(os.getenv("WORKER_STAGGER", "8.0"))


def _worker(worker_id: int):
    log = logging.getLogger(f"worker-{worker_id}")
    while True:
        prefix = pop_prefix()
        if prefix is None:
            log.info("[W%s] queue empty, exiting", worker_id)
            break

        log.info("[W%s] processing '%s'", worker_id, prefix)
        try:
            result = fetch_prefix(prefix, worker_id=worker_id)
        except Exception as exc:
            log.exception("[W%s] unhandled exception on '%s': %r", worker_id, prefix, exc)
            mark_failed(prefix)
            continue

        status = result.get("status")
        total = result.get("total", 0)
        total_upserted = result.get("total_upserted", 0)

        if status == "blocked":
            log.warning("[W%s] blocked on '%s'", worker_id, prefix)
            mark_blocked(prefix)
            continue

        if status == "needs_branch":
            log.info("[W%s] '%s' hit limit (%s) — branching", worker_id, prefix, total)
            branch_prefix(prefix)
            continue

        if status != "ok":
            log.error("[W%s] failed on '%s' status='%s'", worker_id, prefix, status)
            mark_failed(prefix)
            continue

        increment_records(total_upserted)
        mark_done(prefix)
        state = snapshot()
        log.info(
            "[W%s] '%s' done — %s upserted | queue=%s done=%s total=%s",
            worker_id, prefix, total_upserted,
            len(state.get("queue", [])),
            len(state.get("done", [])),
            state.get("total_records", 0),
        )


def main():
    init_db()
    init_progress()

    added = backfill_integer_roots()
    if added:
        logger.info("[MAIN] backfilled %s integer root(s) into queue: %s", len(added), added)
    else:
        logger.info("[MAIN] integer roots already present — no backfill needed")

    rescued = rescue_blocked_integer_roots()
    if rescued:
        logger.info("[MAIN] rescued %s blocked integer root(s) back to queue: %s", len(rescued), rescued)

    if WORKERS <= 1:
        _worker(1)
        return

    threads = []
    for i in range(1, WORKERS + 1):
        t = threading.Thread(target=_worker, args=(i,), daemon=True, name=f"seed-worker-{i}")
        threads.append(t)
        t.start()
        if i < WORKERS:
            time.sleep(WORKER_STAGGER)

    for t in threads:
        t.join()

    logger.info("[MAIN] all workers finished")


if __name__ == "__main__":
    main()
