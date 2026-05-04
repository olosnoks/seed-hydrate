import logging
import os
import string

from .db import get_db_conn, upsert_businesses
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
    conn = get_db_conn()
    progress = load_progress()

    while True:
        prefix = next_prefix(progress)
        if prefix is None:
            logger.info("[MAIN] queue exhausted — all prefixes done")
            break

        logger.info("[MAIN] processing prefix '%s'", prefix)
        result = fetch_prefix(prefix)
        status = result.get("status")
        rows = result.get("rows", [])
        total = result.get("total", 0)

        if status == "blocked":
            logger.warning("[MAIN] blocked on prefix '%s' — marking blocked", prefix)
            mark_blocked(progress, prefix)
            save_progress(progress)
            continue

        if status != "ok":
            logger.error("[MAIN] failed on prefix '%s' — marking failed", prefix)
            mark_failed(progress, prefix)
            save_progress(progress)
            continue

        if total >= RESULT_LIMIT and len(prefix) < 4:
            logger.info(
                "[MAIN] prefix '%s' hit result limit (%s) — branching into 3-letter prefixes",
                prefix, total
            )
            branch_prefix(progress, prefix)
            save_progress(progress)
            continue

        if rows:
            upsert_businesses(conn, rows)
            progress["total_records"] = progress.get("total_records", 0) + len(rows)
            logger.info(
                "[MAIN] upserted %s rows for prefix '%s' (total so far: %s)",
                len(rows), prefix, progress["total_records"]
            )

        mark_done(progress, prefix)
        save_progress(progress)


if __name__ == "__main__":
    main()
