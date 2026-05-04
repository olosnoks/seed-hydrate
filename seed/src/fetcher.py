import logging
import os
import random
import time

from camoufox.sync_api import Camoufox

from .parser import (
    extract_rows_from_current_page,
    get_next_page_link,
    get_total_pages,
    parse_results_count,
)

logger = logging.getLogger(__name__)

TARGET_URL = os.getenv("TARGET_URL")
WARMUP_URL = os.getenv("WARMUP_URL", "https://corp.sos.ms.gov/")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
SESSION_DIR = os.getenv("SESSION_DIR", "/app/sessions")

WARMUP_DWELL_MIN = float(os.getenv("WARMUP_DWELL_MIN") or "4.0")
WARMUP_DWELL_MAX = float(os.getenv("WARMUP_DWELL_MAX") or "9.0")
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "2.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "5.0")
PAGE_DELAY_MIN = float(os.getenv("PAGE_DELAY_MIN") or "1.5")
PAGE_DELAY_MAX = float(os.getenv("PAGE_DELAY_MAX") or "3.5")

_SEARCH_INPUT = "input#businessNameTextBox"
_SEARCH_BUTTON = "input#businessNameSearchButton"
_RESULTS_DIV = "#businessSearchResultsDiv"
PROFILE_DIR = os.path.join(SESSION_DIR, "session_1")


def _is_fresh_profile(profile_dir: str) -> bool:
    return not os.path.exists(profile_dir) or not os.listdir(profile_dir)


def _human_dwell(page, label: str):
    dwell = random.uniform(WARMUP_DWELL_MIN, WARMUP_DWELL_MAX)
    logger.info("[%s] dwelling %.1fs", label, dwell)
    page.mouse.move(random.randint(100, 800), random.randint(100, 400))
    time.sleep(dwell / 2)
    page.mouse.wheel(0, random.randint(200, 600))
    time.sleep(dwell / 2)


def _check_blocked(page, prefix: str) -> bool:
    html = page.content()
    if "access denied" in html.lower() or "edgesuite.net" in html.lower():
        logger.warning("[%s] Akamai block detected at %s", prefix, page.url)
        return True
    return False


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

        # Warmup only on a brand-new profile
        if fresh:
            logger.info("[%s] fresh profile — warming up on %s", prefix, WARMUP_URL)
            page.goto(WARMUP_URL, wait_until="domcontentloaded")
            _human_dwell(page, prefix)

        # Navigate to search page
        logger.info("[%s] navigating to search page", prefix)
        page.goto(TARGET_URL, wait_until="networkidle")

        if _check_blocked(page, prefix):
            return {"prefix": prefix, "status": "blocked", "rows": []}

        # Wait for search input
        try:
            page.wait_for_selector(_SEARCH_INPUT, timeout=15000)
        except Exception:
            logger.error("[%s] search input not found — page title: %s", prefix, page.title())
            return {"prefix": prefix, "status": "no_input", "rows": []}

        # Type the prefix and submit
        logger.info("[%s] typing prefix and submitting search", prefix)
        page.fill(_SEARCH_INPUT, prefix)
        time.sleep(random.uniform(0.4, 0.9))  # brief pause like a human
        page.click(_SEARCH_BUTTON)

        # Wait for results grid
        try:
            page.wait_for_selector(_RESULTS_DIV, timeout=20000)
        except Exception:
            logger.warning("[%s] results div never appeared — 0 results", prefix)
            return {"prefix": prefix, "status": "ok", "rows": [], "total": 0}

        total = parse_results_count(page)
        total_pages = get_total_pages(page)
        logger.info("[%s] total results: %s across %s page(s)", prefix, total, total_pages)

        seen_ids: set[int] = set()
        all_rows = []
        current_page = 1

        while True:
            rows = extract_rows_from_current_page(page, prefix, seen_ids)
            all_rows.extend(rows)
            logger.info("[%s] page %s/%s — %s rows (running total: %s)",
                        prefix, current_page, total_pages, len(rows), len(all_rows))

            next_link = get_next_page_link(page, current_page)
            if next_link is None:
                break

            time.sleep(random.uniform(PAGE_DELAY_MIN, PAGE_DELAY_MAX))
            next_link.click()
            page.wait_for_load_state("networkidle")
            current_page += 1

        logger.info("[%s] done — %s total rows collected", prefix, len(all_rows))
        return {"prefix": prefix, "status": "ok", "rows": all_rows, "total": total}
