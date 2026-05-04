import logging
import os
import random
import time

from camoufox.sync_api import Camoufox

logger = logging.getLogger(__name__)

TARGET_URL = os.getenv("TARGET_URL")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "2.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "5.0")


def fetch_prefix(prefix: str) -> dict:
    if not TARGET_URL:
        raise RuntimeError("TARGET_URL env var is required")

    time.sleep(random.uniform(PRE_FETCH_DELAY_MIN, PRE_FETCH_DELAY_MAX))

    with Camoufox(headless=HEADLESS, geoip=True) as context:
        page = context.new_page()

        logger.info("[%s] navigating to %s", prefix, TARGET_URL)
        page.goto(TARGET_URL, wait_until="networkidle")

        logger.info("[%s] page title: %s", prefix, page.title())
        logger.info("[%s] page url:   %s", prefix, page.url)

        # Log all iframes on the page
        frames = page.frames
        logger.info("[%s] total frames: %s", prefix, len(frames))
        for i, frame in enumerate(frames):
            logger.info("[%s] frame[%s] url=%s name=%s", prefix, i, frame.url, frame.name)

        # Dump the outer HTML (first 3000 chars) so we can find the real input selector
        html = page.content()
        logger.info("[%s] --- PAGE HTML (first 3000 chars) ---\n%s", prefix, html[:3000])

        # Also try to dump HTML of each non-main frame
        for i, frame in enumerate(frames[1:], start=1):
            try:
                fhtml = frame.content()
                logger.info("[%s] --- FRAME[%s] HTML (first 2000 chars) ---\n%s", prefix, i, fhtml[:2000])
            except Exception as e:
                logger.warning("[%s] could not read frame[%s]: %s", prefix, i, e)

        return {"prefix": prefix, "status": "debug_dump", "url": page.url}
