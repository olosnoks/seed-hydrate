import logging
import os

from .fetcher import fetch_prefix

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

# Single test prefix — change this to try different starting letters
TEST_PREFIX = os.getenv("TEST_PREFIX", "AA")


def main():
    logger.info("=== smoke test: single prefix '%s' ===", TEST_PREFIX)
    result = fetch_prefix(TEST_PREFIX)
    logger.info("result: %s", result)
    if result["status"] == "ok":
        logger.info("SUCCESS — browser reached the site and got a response")
    else:
        logger.error("FAILED — status: %s", result["status"])


if __name__ == "__main__":
    main()
