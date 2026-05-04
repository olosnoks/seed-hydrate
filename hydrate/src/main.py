import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import db
from .enricher import enrich
from .models import BusinessInput

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
)
logger = logging.getLogger(__name__)

HYDRATE_WORKERS = int(os.getenv("HYDRATE_WORKERS", "4"))
HYDRATE_BATCH_SIZE = int(os.getenv("HYDRATE_BATCH_SIZE", "50"))
HYDRATE_IDLE_SLEEP = int(os.getenv("HYDRATE_IDLE_SLEEP", "30"))
HYDRATE_MAX_ATTEMPTS = int(os.getenv("HYDRATE_MAX_ATTEMPTS", "3"))
_STOP = threading.Event()


def worker(worker_id: int):
    idle_cycles = 0
    while not _STOP.is_set():
        batch = db.claim_batch(HYDRATE_BATCH_SIZE, f"worker-{worker_id}")
        if not batch:
            idle_cycles += 1
            if idle_cycles >= 10:
                logger.info("worker %s: idle exit", worker_id)
                return
            time.sleep(HYDRATE_IDLE_SLEEP)
            continue

        idle_cycles = 0
        for row in batch:
            business = BusinessInput(
                business_id=row["business_id"],
                name=row["name"] or "",
                type=row["type"] or "",
                status=row["status_text"] or "",
                create_date=row["create_date"] or "",
            )
            try:
                result = enrich(business)
                db.mark_done(business.business_id, result.__dict__)
            except Exception as exc:
                attempts = row.get("attempts", 0) + 1
                if attempts >= HYDRATE_MAX_ATTEMPTS:
                    db.mark_failed(business.business_id, str(exc))
                else:
                    db.release_for_retry(business.business_id, str(exc))
                logger.exception("worker %s failed business %s: %s", worker_id, business.business_id, exc)


def main():
    db.init_db()
    futures = []
    with ThreadPoolExecutor(max_workers=HYDRATE_WORKERS) as executor:
        for i in range(HYDRATE_WORKERS):
            futures.append(executor.submit(worker, i + 1))
        for future in as_completed(futures):
            future.result()
    logger.info("hydrate complete")


if __name__ == "__main__":
    main()
