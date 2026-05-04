import logging
import os
import random
import time

from camoufox.sync_api import Camoufox

logger = logging.getLogger(__name__)

TARGET_URL = os.getenv("TARGET_URL")
WARMUP_URL = os.getenv("WARMUP_URL", "https://corp.sos.ms.gov/")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
WARMUP_DWELL_MIN = float(os.getenv("WARMUP_DWELL_MIN") or "4.0")
WARMUP_DWELL_MAX = float(os.getenv("WARMUP_DWELL_MAX") or "9.0")
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "2.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "5.0")


def _human_dwell(page, label: str):
    """Simulate a human reading the page before moving on."""
    dwell = random.uniform(WARMUP_DWELL_MIN, WARMUP_DWELL_MAX)
    logger.info("[%s] dwelling %.1fs on %s", label, dwell, page.url)
    # Move mouse and scroll to look alive
    page.mouse.move(random.randint(100, 800), random.randint(100, 400))
    time.sleep(dwell / 2)
    page.mouse.wheel(0, random.randint(200, 600))
    time.sleep(dwell / 2)


def fetch_prefix(prefix: str) -> dict:
    if not TARGET_URL:
        raise RuntimeError("TARGET_URL env var is required")

    time.sleep(random.uniform(PRE_FETCH_DELAY_MIN, PRE_FETCH_DELAY_MAX))

    with Camoufox(headless=HEADLESS, geoip=True) as context:
        page = context.new_page()

        # --- Step 1: Warmup on the homepage to establish cookies/session ---
        logger.info("[%s] warming up on %s", prefix, WARMUP_URL)
        page.goto(WARMUP_URL, wait_until="domcontentloaded")
        logger.info("[%s] warmup page title: %s", prefix, page.title())
        _human_dwell(page, prefix)

        # --- Step 2: Navigate to the search page ---
        logger.info("[%s] navigating to target", prefix)
        page.goto(TARGET_URL, wait_until="networkidle")
        logger.info("[%s] target page title: %s", prefix, page.title())
        logger.info("[%s] target url: %s", prefix, page.url)

        # Check for block page
        html = page.content()
        if "access denied" in html.lower() or "edgesuite.net" in html.lower():
            logger.warning("[%s] still blocked after warmup", prefix)
            logger.info("[%s] --- BLOCKED PAGE HTML ---\n%s", prefix, html[:2000])
            return {"prefix": prefix, "status": "blocked"}

        # --- Success: dump page info ---
        frames = page.frames
        logger.info("[%s] total frames: %s", prefix, len(frames))
        for i, frame in enumerate(frames):
            logger.info("[%s] frame[%s] url=%s name=%s", prefix, i, frame.url, frame.name)

        logger.info("[%s] --- PAGE HTML (first 3000 chars) ---\n%s", prefix, html[:3000])

        return {"prefix": prefix, "status": "ok", "url": page.url, "title": page.title()}
