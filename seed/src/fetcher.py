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
_RESULTS_ROWS = "#businessSearchResultsDiv tbody tr[role='row']"
PROFILE_DIR = os.path.join(SESSION_DIR, "session_1")

# JS: wait until the Kendo grid widget is bound to the results div
_KENDO_READY = """
    () => {
        try {
            return typeof jQuery !== 'undefined' &&
                   jQuery('#businessSearchResultsDiv').data('kendoGrid') !== undefined;
        } catch(e) { return false; }
    }
"""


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


def _submit_search(page, prefix: str):
    """Set the search input value and fire the keypress Enter that Kendo listens for."""
    page.evaluate("""
        (prefix) => {
            var el = document.querySelector('input#businessNameTextBox');
            el.value = prefix;
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new KeyboardEvent('keypress', {
                key: 'Enter', keyCode: 13, bubbles: true
            }));
        }
    """, prefix)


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
            logger.info("[%s] fresh profile — warming up on %s", prefix, WARMUP_URL)
            page.goto(WARMUP_URL, wait_until="domcontentloaded")
            _human_dwell(page, prefix)

        logger.info("[%s] navigating to search page", prefix)
        page.goto(TARGET_URL, wait_until="networkidle")

        if _check_blocked(page, prefix):
            return {"prefix": prefix, "status": "blocked", "rows": []}

        # Wait for Kendo grid widget to be fully bound
        logger.info("[%s] waiting for Kendo grid widget", prefix)
        try:
            page.wait_for_function(_KENDO_READY, timeout=20000)
        except Exception:
            logger.warning("[%s] Kendo grid not detected, proceeding anyway", prefix)

        logger.info("[%s] submitting search", prefix)
        _submit_search(page, prefix)

        # Wait for Kendo AJAX to complete
        page.wait_for_load_state("networkidle", timeout=20000)

        try:
            page.wait_for_selector(_RESULTS_ROWS, timeout=10000)
        except Exception:
            logger.warning("[%s] no result rows appeared — 0 results", prefix)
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
