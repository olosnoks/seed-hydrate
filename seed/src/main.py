import logging
import os

from .db import init_db
from .fetcher import fetch_prefix
from .state import (
    init_progress,
    pop_prefix,
    requeue_prefix,
    mark_done,
    mark_failed,
    mark_blocked,
    branch_prefix,
    increment_records,
    snapshot,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

RESULT_LIMIT = int(os.getenv("RESULT_LIMIT", "1000"))


def main():
    init_db()
    init_progress()

    while True:
        prefix = pop_prefix()
        if prefix is None:
            logger.info("[MAIN] queue exhausted — all prefixes done")
            break

        logger.info("[MAIN] processing prefix '%s'", prefix)
        result = fetch_prefix(prefix)
        status = result.get("status")
        total = result.get("total", 0)
        total_upserted = result.get("total_upserted", 0)

        if status == "blocked":
            logger.warning("[MAIN] blocked on '%s'", prefix)
            mark_blocked(prefix)
            continue

        if status != "ok":
            logger.error("[MAIN] failed on '%s'", prefix)
            mark_failed(prefix)
            continue

        if total >= RESULT_LIMIT and len(prefix) < 4:
            logger.info("[MAIN] '%s' hit result limit (%s) — branching", prefix, total)
            branch_prefix(prefix)
            continue

        increment_records(total_upserted)
        mark_done(prefix)
        state = snapshot()
        logger.info(
            "[MAIN] '%s' done — %s upserted | queue=%s done=%s total=%s",
            prefix, total_upserted,
            len(state.get("queue", [])),
            len(state.get("done", [])),
            state.get("total_records", 0),
        )


if __name__ == "__main__":
    main()
