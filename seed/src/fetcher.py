import logging
import os
import random
import re
import time
from pathlib import Path

from camoufox.sync_api import Camoufox

from .db import upsert_businesses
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
RESULT_LIMIT = int(os.getenv("RESULT_LIMIT", "1000"))

WARMUP_DWELL_MIN = float(os.getenv("WARMUP_DWELL_MIN") or "4.0")
WARMUP_DWELL_MAX = float(os.getenv("WARMUP_DWELL_MAX") or "9.0")
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "2.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "5.0")
# Support both PAGE_DELAY_MIN and INTER_PAGE_DELAY_MIN for .env compatibility
PAGE_DELAY_MIN = float(os.getenv("PAGE_DELAY_MIN") or os.getenv("INTER_PAGE_DELAY_MIN") or "1.5")
PAGE_DELAY_MAX = float(os.getenv("PAGE_DELAY_MAX") or os.getenv("INTER_PAGE_DELAY_MAX") or "3.5")
RESULT_WAIT_TIMEOUT_MS = int(os.getenv("RESULT_WAIT_TIMEOUT_MS") or "20000")
ALWAYS_WARMUP = os.getenv("ALWAYS_WARMUP", "true").lower() == "true"
# Extra random pause after warmup before navigating to the search page.
# Spreads workers out so they don't all hit the target URL in a synchronized wave.
POST_WARMUP_JITTER_MIN = float(os.getenv("POST_WARMUP_JITTER_MIN") or "3.0")
POST_WARMUP_JITTER_MAX = float(os.getenv("POST_WARMUP_JITTER_MAX") or "8.0")

_SEARCH_INPUT = "input#businessNameTextBox"
_GRID_ROW     = "#businessSearchResultsDiv tr[role='row']:has(td[role='gridcell'])"
_GRID_DIV     = "#businessSearchResultsDiv"
_COUNT_LABEL  = "label#search-detail-count"
_NO_RESULTS_PHRASES = ("no record", "no results", "0 items", "no business")

_PRELOAD_JS_PATH = Path(__file__).parent / "preload.js"
_PRELOAD_JS: str | None = None


def _get_preload_js() -> str | None:
    global _PRELOAD_JS
    if _PRELOAD_JS is None:
        try:
            _PRELOAD_JS = _PRELOAD_JS_PATH.read_text(encoding="utf-8")
        except Exception as exc:
            logger.warning("[PRELOAD] could not read %s: %r", _PRELOAD_JS_PATH, exc)
    return _PRELOAD_JS


def _profile_dir(worker_id: int) -> str:
    return os.path.join(SESSION_DIR, f"session_{worker_id}")


def _is_fresh_profile(profile_dir: str) -> bool:
    p = Path(profile_dir)
    if not p.exists():
        return True
    return not any(p.iterdir())


def _human_dwell(page, label: str, lo: float = None, hi: float = None):
    lo = lo if lo is not None else WARMUP_DWELL_MIN
    hi = hi if hi is not None else WARMUP_DWELL_MAX
    dwell = random.uniform(lo, hi)
    logger.info("[%s] dwelling %.1fs", label, dwell)
    try:
        page.mouse.move(random.randint(100, 800), random.randint(100, 400))
    except Exception:
        pass
    time.sleep(dwell / 2)
    try:
        page.evaluate("window.scrollBy(0, " + str(random.randint(100, 300)) + ")")
    except Exception:
        pass
    time.sleep(dwell / 2)


def _check_blocked(page, prefix: str) -> bool:
    try:
        body = page.locator("body").inner_text()[:5000].lower()
    except Exception:
        body = ""
    try:
        title = page.title().strip().lower()
    except Exception:
        title = ""
    if "access denied" in title or "access denied" in body:
        logger.warning("[%s] Akamai block detected at %s", prefix, page.url)
        return True
    if "pardon our interruption" in title or "pardon our interruption" in body:
        logger.warning("[%s] Akamai interrupt detected at %s", prefix, page.url)
        return True
    if "errors.edgesuite.net" in body:
        logger.warning("[%s] Akamai edgesuite detected at %s", prefix, page.url)
        return True
    return False


def _log_page_state(page, prefix: str, label: str) -> None:
    try:
        textbox_val = page.locator(_SEARCH_INPUT).input_value()
    except Exception:
        textbox_val = "?"
    try:
        count_text = page.locator(_COUNT_LABEL).first.inner_text(timeout=500).strip()
    except Exception:
        count_text = "?"
    try:
        row_count = page.locator(_GRID_ROW).count()
    except Exception:
        row_count = -1
    logger.info(
        "[%s] %s — textbox=%r count_label=%r grid_rows=%s",
        prefix, label, textbox_val, count_text, row_count
    )


def _log_akamai_cookies(page, label: str) -> None:
    try:
        cookies = page.context.cookies()
        ak_cookies = {c["name"]: c["value"][:40] for c in cookies if c["name"] in ("ak_bmsc", "bm_sz", "bm_sv")}
        logger.info("[AKAMAI] %s cookies: %s", label, ak_cookies)
    except Exception as exc:
        logger.warning("[AKAMAI] could not read cookies: %r", exc)


def _wait_for_results(page, timeout_ms: int = RESULT_WAIT_TIMEOUT_MS) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        try:
            body = page.locator("body").inner_text()
            if "Result(s) Count:" in body:
                tail = body.split("Result(s) Count:", 1)[1][:100]
                if re.search(r"\d", tail):
                    logger.info("[WAIT] result count populated: %r", tail[:40].strip())
                    return
                if "no record" in tail.lower():
                    logger.info("[WAIT] no records text detected")
                    return
        except Exception:
            pass
        try:
            if page.locator(_GRID_ROW).count() > 0:
                logger.info("[WAIT] grid rows detected")
                return
        except Exception:
            pass
        try:
            grid_text = page.locator(_GRID_DIV).first.inner_text(timeout=300).lower()
            if any(p in grid_text for p in _NO_RESULTS_PHRASES):
                logger.info("[WAIT] no-results text detected")
                return
        except Exception:
            pass
        time.sleep(0.4)
    logger.warning("[WAIT] timed out after %sms", timeout_ms)


def _click_search(page, prefix: str) -> None:
    textbox = page.locator(_SEARCH_INPUT)
    textbox.wait_for(timeout=15000)
    time.sleep(random.uniform(0.25, 0.9))
    textbox.click()
    time.sleep(random.uniform(0.1, 0.3))
    textbox.fill("")
    time.sleep(random.uniform(0.1, 0.3))
    for ch in prefix:
        textbox.type(ch, delay=random.randint(80, 180))
    logger.info("[%s] typed prefix", prefix)
    try:
        page.locator("label:has-text('Starting With')").click(timeout=2000)
        logger.info("[%s] selected Starting With", prefix)
    except Exception:
        logger.warning("[%s] could not click Starting With label", prefix)
    time.sleep(random.uniform(0.4, 1.2))
    clicked = False
    for selector in ["input[value='Search']", "button:has-text('Search')", "text=Search"]:
        try:
            btn = page.locator(selector).first
            btn.wait_for(timeout=3000)
            time.sleep(random.uniform(0.2, 0.6))
            btn.click(timeout=3000, delay=random.randint(50, 160))
            logger.info("[%s] clicked Search via %s", prefix, selector)
            clicked = True
            break
        except Exception:
            continue
    if not clicked:
        try:
            textbox.press("Enter")
            logger.info("[%s] submitted via Enter", prefix)
            clicked = True
        except Exception:
            pass
    if not clicked:
        page.evaluate(
            """() => {
                const el = [...document.querySelectorAll('input,button')]
                    .find(x => (x.value || x.innerText || '').trim() === 'Search');
                if (el) el.click();
            }"""
        )
        logger.info("[%s] submitted via JS click fallback", prefix)


def fetch_prefix(prefix: str, worker_id: int = 1) -> dict:
    if not TARGET_URL:
        raise RuntimeError("TARGET_URL env var is required")

    profile_dir = _profile_dir(worker_id)
    os.makedirs(profile_dir, exist_ok=True)
    fresh = _is_fresh_profile(profile_dir)
    time.sleep(random.uniform(PRE_FETCH_DELAY_MIN, PRE_FETCH_DELAY_MAX))

    with Camoufox(
        headless=HEADLESS,
        persistent_context=True,
        user_data_dir=profile_dir,
        geoip=True,
        i_know_what_im_doing=True,
    ) as browser:
        preload = _get_preload_js()

        if ALWAYS_WARMUP or fresh:
            warmup_page = browser.new_page()
            if preload:
                try:
                    warmup_page.add_init_script(preload)
                except Exception as exc:
                    logger.warning("[PRELOAD] warmup inject failed: %r", exc)
            logger.info(
                "[W%s][%s] %s profile — warming up at %s",
                worker_id,
                prefix,
                "fresh" if fresh else "existing",
                WARMUP_URL,
            )
            warmup_page.goto(WARMUP_URL, wait_until="domcontentloaded", timeout=20000)
            _human_dwell(warmup_page, "warmup")
            _log_akamai_cookies(warmup_page, "after-warmup")
            warmup_page.close()
            # Jitter pause after warmup so workers don't all arrive at the
            # search page in a synchronized wave that triggers Akamai rate limits.
            jitter = random.uniform(POST_WARMUP_JITTER_MIN, POST_WARMUP_JITTER_MAX)
            logger.info("[W%s][%s] post-warmup jitter %.1fs", worker_id, prefix, jitter)
            time.sleep(jitter)

        page = browser.new_page()

        if preload:
            try:
                page.add_init_script(preload)
            except Exception as exc:
                logger.warning("[PRELOAD] inject failed: %r", exc)

        # Only log browser errors, suppress noisy warnings
        page.on("console", lambda msg: logger.warning("[CONSOLE][%s] %s", msg.type, msg.text) if msg.type == "error" else None)

        def _on_response(resp):
            status = resp.status
            url = resp.url
            if status >= 400:
                logger.warning("[NET] %s %s", status, url)
            elif "BusinessNameSearch" in url:
                logger.info("[NET] %s %s", status, url)

        page.on("response", _on_response)

        logger.info("[W%s][%s] navigating to search page", worker_id, prefix)
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=30000)

        if _check_blocked(page, prefix):
            return {"prefix": prefix, "status": "blocked", "total": 0}

        _log_akamai_cookies(page, "after-load")
        time.sleep(random.uniform(1.5, 3.0))
        _log_akamai_cookies(page, "after-pause")

        _click_search(page, prefix)
        _log_page_state(page, prefix, "after click")
        _wait_for_results(page)
        _log_page_state(page, prefix, "after wait")

        if _check_blocked(page, prefix):
            return {"prefix": prefix, "status": "blocked", "total": 0}

        total = parse_results_count(page)
        total_pages = get_total_pages(page)
        logger.info("[W%s][%s] total=%s pages=%s", worker_id, prefix, total, total_pages)

        if total >= RESULT_LIMIT:
            logger.info("[W%s][%s] total %s >= RESULT_LIMIT %s — needs branch", worker_id, prefix, total, RESULT_LIMIT)
            return {"prefix": prefix, "status": "needs_branch", "total": total}

        seen_ids: set[int] = set()
        total_upserted = 0
        current_page = 1

        while True:
            rows = extract_rows_from_current_page(page, prefix, seen_ids)
            if rows:
                upsert_businesses(rows)
                total_upserted += len(rows)
                logger.info("[W%s][%s] page %s/%s — upserted %s rows (running total: %s)", worker_id, prefix, current_page, total_pages, len(rows), total_upserted)
            else:
                logger.info("[W%s][%s] page %s/%s — 0 rows", worker_id, prefix, current_page, total_pages)

            next_link = get_next_page_link(page, current_page)
            if next_link is None:
                break

            time.sleep(random.uniform(PAGE_DELAY_MIN, PAGE_DELAY_MAX))
            next_link.click(timeout=5000, delay=random.randint(40, 140))
            page.wait_for_timeout(random.randint(1200, 2200))
            current_page += 1

        logger.info("[W%s][%s] done — %s rows upserted", worker_id, prefix, total_upserted)
        return {"prefix": prefix, "status": "ok", "total": total, "total_upserted": total_upserted}
