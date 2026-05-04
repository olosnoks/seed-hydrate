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
# How long to dwell on the search page BEFORE clicking — lets Akamai JS run
# and set ak_bmsc / bm_sz cookies that are required for the XHR POST.
AKAMAI_DWELL_MIN = float(os.getenv("AKAMAI_DWELL_MIN") or "6.0")
AKAMAI_DWELL_MAX = float(os.getenv("AKAMAI_DWELL_MAX") or "12.0")
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "2.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "5.0")
PAGE_DELAY_MIN = float(os.getenv("PAGE_DELAY_MIN") or "1.5")
PAGE_DELAY_MAX = float(os.getenv("PAGE_DELAY_MAX") or "3.5")
RESULT_WAIT_TIMEOUT_MS = int(os.getenv("RESULT_WAIT_TIMEOUT_MS") or "30000")

_SEARCH_INPUT = "input#businessNameTextBox"
_GRID_ROW     = "#businessSearchResultsDiv tr[role='row']:has(td[role='gridcell'])"
_GRID_DIV     = "#businessSearchResultsDiv"
_COUNT_LABEL  = "label#search-detail-count"
_NO_RESULTS_PHRASES = ("no record", "no results", "0 items", "no business")

PROFILE_DIR = os.path.join(SESSION_DIR, "session_1")


def _is_fresh_profile(profile_dir: str) -> bool:
    import pathlib
    p = pathlib.Path(profile_dir)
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
    html = page.content()
    if "access denied" in html.lower() or "edgesuite.net" in html.lower():
        logger.warning("[%s] Akamai block detected at %s", prefix, page.url)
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
    try:
        grid_html = page.locator(_GRID_DIV).first.inner_html(timeout=500)[:400].strip()
    except Exception:
        grid_html = "?"
    logger.info(
        "[%s] %s — textbox=%r count_label=%r grid_rows=%s grid_html=%r",
        prefix, label, textbox_val, count_text, row_count, grid_html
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
            if page.locator(_GRID_ROW).count() > 0:
                logger.info("[WAIT] table rows detected")
                return
        except Exception:
            pass
        try:
            text = page.locator(_COUNT_LABEL).first.inner_text(timeout=300).strip()
            if text and text != "0":
                logger.info("[WAIT] count label: %s", text)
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
        time.sleep(0.3)
    logger.warning("[WAIT] timed out after %sms", timeout_ms)


def _click_search(page, prefix: str) -> None:
    page.wait_for_selector(_SEARCH_INPUT, state="visible", timeout=15000)

    textbox = page.locator(_SEARCH_INPUT)
    textbox.click()
    time.sleep(random.uniform(0.1, 0.3))
    textbox.fill("")

    for ch in prefix:
        textbox.type(ch, delay=random.randint(80, 180))
    logger.info("[%s] typed prefix", prefix)

    try:
        page.locator("label:has-text('Starting With')").click(timeout=2000)
        logger.info("[%s] selected Starting With", prefix)
    except Exception:
        logger.warning("[%s] could not click Starting With label", prefix)

    time.sleep(random.uniform(0.3, 0.7))

    clicked = False
    for selector in ["input[value='Search']", "button:has-text('Search')", "text=Search"]:
        try:
            btn = page.locator(selector).first
            btn.wait_for(timeout=3000)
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
        except Exception:
            page.evaluate(
                """() => {
                    const el = [...document.querySelectorAll('input,button')]
                        .find(x => (x.value || x.innerText || '').trim() === 'Search');
                    if (el) el.click();
                }"""
            )
            logger.info("[%s] submitted via JS click fallback", prefix)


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
    ) as browser:
        # --- warmup on fresh profile only ---
        if fresh:
            warmup_page = browser.new_page()
            logger.info("[%s] fresh profile — warming up at %s", prefix, WARMUP_URL)
            warmup_page.goto(WARMUP_URL, wait_until="domcontentloaded", timeout=20000)
            _human_dwell(warmup_page, "warmup")
            warmup_page.close()

        page = browser.new_page()

        page.on("console", lambda msg: logger.warning("[CONSOLE][%s] %s", msg.type, msg.text) if msg.type in ("error", "warning") else None)

        def _on_response(resp):
            url = resp.url
            status = resp.status
            if status >= 400 or "Search" in url or "business" in url.lower():
                try:
                    body = resp.body()[:300].decode("utf-8", errors="replace")
                except Exception:
                    body = ""
                logger.info("[NET] %s %s body=%r", status, url, body)

        page.on("response", _on_response)

        logger.info("[%s] navigating to search page", prefix)
        page.goto(TARGET_URL, wait_until="networkidle", timeout=45000)

        if _check_blocked(page, prefix):
            return {"prefix": prefix, "status": "blocked", "rows": []}

        # Always dwell here — Akamai's JS needs time to evaluate the browser
        # and issue valid ak_bmsc / bm_sz cookies before we POST to CorpServices.asmx
        _log_akamai_cookies(page, "before-dwell")
        _human_dwell(page, "akamai-settle", lo=AKAMAI_DWELL_MIN, hi=AKAMAI_DWELL_MAX)
        _log_akamai_cookies(page, "after-dwell")

        _click_search(page, prefix)
        _log_page_state(page, prefix, "after click")
        _wait_for_results(page)
        _log_page_state(page, prefix, "after wait")

        if _check_blocked(page, prefix):
            return {"prefix": prefix, "status": "blocked", "rows": []}

        total = parse_results_count(page)
        total_pages = get_total_pages(page)
        logger.info("[%s] total=%s pages=%s", prefix, total, total_pages)

        seen_ids: set[int] = set()
        all_rows = []
        current_page = 1

        while True:
            rows = extract_rows_from_current_page(page, prefix, seen_ids)
            all_rows.extend(rows)
            logger.info("[%s] page %s/%s — %s rows", prefix, current_page, total_pages, len(rows))

            next_link = get_next_page_link(page, current_page)
            if next_link is None:
                break

            time.sleep(random.uniform(PAGE_DELAY_MIN, PAGE_DELAY_MAX))
            next_link.click(timeout=5000, delay=random.randint(40, 140))
            page.wait_for_timeout(random.randint(1200, 2200))
            current_page += 1

        logger.info("[%s] done — %s rows", prefix, len(all_rows))
        return {"prefix": prefix, "status": "ok", "rows": all_rows, "total": total}
