import logging
import os
import random
import time

from camoufox.sync_api import Camoufox

logger = logging.getLogger(__name__)

TARGET_URL = os.getenv("TARGET_URL")
WARMUP_URL = os.getenv("WARMUP_URL")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "2.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "5.0")
RESULT_WAIT_TIMEOUT_MS = int(os.getenv("RESULT_WAIT_TIMEOUT_MS") or "30000")

_SEARCH_INPUT = "input#businessNameTextBox"
_GRID_ROW = "#businessSearchResultsDiv tr[role='row']:has(td[role='gridcell'])"
_NO_RESULTS_PHRASES = ("no record", "no results", "0 items", "no business")


def fetch_prefix(prefix: str) -> dict:
    """
    Open the SOS search page, type the prefix, wait for a response.
    Returns a simple status dict — no row parsing yet.
    """
    if not TARGET_URL:
        raise RuntimeError("TARGET_URL env var is required")

    time.sleep(random.uniform(PRE_FETCH_DELAY_MIN, PRE_FETCH_DELAY_MAX))

    with Camoufox(headless=HEADLESS, geoip=True) as context:
        page = context.new_page()

        logger.info("[%s] navigating to target", prefix)
        page.goto(TARGET_URL, wait_until="domcontentloaded")

        # Confirm the search box is present
        page.wait_for_selector(_SEARCH_INPUT, timeout=15000)
        logger.info("[%s] search box found", prefix)

        # Type the prefix and submit
        page.locator(_SEARCH_INPUT).fill(prefix)
        page.locator(_SEARCH_INPUT).press("Enter")
        logger.info("[%s] prefix submitted, waiting for response", prefix)

        # Wait until rows appear OR a no-results message appears
        deadline = time.time() + RESULT_WAIT_TIMEOUT_MS / 1000
        got_response = False
        while time.time() < deadline:
            row_count = page.locator(_GRID_ROW).count()
            body_text = page.locator("body").inner_text(timeout=1000).lower()
            if row_count > 0:
                logger.info("[%s] got %s row(s) on page", prefix, row_count)
                got_response = True
                break
            if any(p in body_text for p in _NO_RESULTS_PHRASES):
                logger.info("[%s] no results", prefix)
                got_response = True
                break
            time.sleep(0.5)

        if not got_response:
            logger.warning("[%s] timed out waiting for results", prefix)
            return {"prefix": prefix, "status": "timeout"}

        return {
            "prefix": prefix,
            "status": "ok",
            "page_url": page.url,
            "page_title": page.title(),
        }
