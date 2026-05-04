import logging
import os

from .db import init_db
from .fetcher import fetch_prefix
from .state import (
    load_progress,
    save_progress,
    next_prefix,
    mark_done,
    mark_failed,
    mark_blocked,
    branch_prefix,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

RESULT_LIMIT = int(os.getenv("RESULT_LIMIT", "1000"))


def main():
    init_db()
    progress = load_progress()

    while True:
        prefix = next_prefix(progress)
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
            mark_blocked(progress, prefix)
            save_progress(progress)
            continue

        if status != "ok":
            logger.error("[MAIN] failed on '%s'", prefix)
            mark_failed(progress, prefix)
            save_progress(progress)
            continue

        if total >= RESULT_LIMIT and len(prefix) < 4:
            logger.info(
                "[MAIN] '%s' hit result limit (%s) — branching",
                prefix, total
            )
            branch_prefix(progress, prefix)
            save_progress(progress)
            continue

        progress["total_records"] = progress.get("total_records", 0) + total_upserted
        logger.info(
            "[MAIN] '%s' done — %s upserted (grand total: %s)",
            prefix, total_upserted, progress["total_records"]
        )
        mark_done(progress, prefix)
        save_progress(progress)


if __name__ == "__main__":
    main()
