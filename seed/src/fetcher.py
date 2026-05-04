import logging
import os
import random
import time

from camoufox.sync_api import Camoufox

logger = logging.getLogger(__name__)

TARGET_URL = os.getenv("TARGET_URL")
WARMUP_URL = os.getenv("WARMUP_URL", "https://corp.sos.ms.gov/")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
SESSION_DIR = os.getenv("SESSION_DIR", "/app/sessions")
WARMUP_DWELL_MIN = float(os.getenv("WARMUP_DWELL_MIN") or "4.0")
WARMUP_DWELL_MAX = float(os.getenv("WARMUP_DWELL_MAX") or "9.0")
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "2.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "5.0")

# Single persistent profile for the smoke test
PROFILE_DIR = os.path.join(SESSION_DIR, "session_1")


def _is_fresh_profile(profile_dir: str) -> bool:
    """True if the profile has never been used (no cookies yet)."""
    return not os.path.exists(profile_dir) or not os.listdir(profile_dir)


def _human_dwell(page, label: str):
    dwell = random.uniform(WARMUP_DWELL_MIN, WARMUP_DWELL_MAX)
    logger.info("[%s] dwelling %.1fs", label, dwell)
    page.mouse.move(random.randint(100, 800), random.randint(100, 400))
    time.sleep(dwell / 2)
    page.mouse.wheel(0, random.randint(200, 600))
    time.sleep(dwell / 2)


def fetch_prefix(prefix: str) -> dict:
    if not TARGET_URL:
        raise RuntimeError("TARGET_URL env var is required")

    os.makedirs(PROFILE_DIR, exist_ok=True)
    fresh = _is_fresh_profile(PROFILE_DIR)

    time.sleep(random.uniform(PRE_FETCH_DELAY_MIN, PRE_FETCH_DELAY_MAX))

    with Camoufox(
        headless=HEADLESS,
        persistent_context=True,
        user_data_dir=PROFILE_DIR,
        geoip=True,
    ) as context:
        page = context.new_page()

        if fresh:
            # First ever run: warm up on the homepage to seed cookies
            logger.info("[%s] fresh profile — warming up on %s", prefix, WARMUP_URL)
            page.goto(WARMUP_URL, wait_until="domcontentloaded")
            logger.info("[%s] warmup title: %s", prefix, page.title())
            _human_dwell(page, prefix)
        else:
            logger.info("[%s] reusing existing profile at %s", prefix, PROFILE_DIR)

        # Navigate to the search page
        logger.info("[%s] navigating to target", prefix)
        page.goto(TARGET_URL, wait_until="networkidle")
        logger.info("[%s] title: %s", prefix, page.title())
        logger.info("[%s] url:   %s", prefix, page.url)

        html = page.content()
        if "access denied" in html.lower() or "edgesuite.net" in html.lower():
            logger.warning("[%s] blocked — HTML dump:\n%s", prefix, html[:1000])
            return {"prefix": prefix, "status": "blocked"}

        # Dump frames and HTML snippet so we can identify the search input
        frames = page.frames
        logger.info("[%s] frames: %s", prefix, len(frames))
        for i, f in enumerate(frames):
            logger.info("[%s] frame[%s] url=%s", prefix, i, f.url)

        logger.info("[%s] --- HTML snippet ---\n%s", prefix, html[html.lower().find("businessname") - 200 : html.lower().find("businessname") + 500] if "businessname" in html.lower() else html[:2000])

        return {"prefix": prefix, "status": "ok", "url": page.url, "title": page.title()}
