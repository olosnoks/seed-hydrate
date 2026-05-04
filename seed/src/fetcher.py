import os
import random
import re
import time
from dataclasses import dataclass

from camoufox.sync_api import Camoufox

from . import db, parser

TARGET_URL = os.getenv("TARGET_URL")
WARMUP_URL = os.getenv("WARMUP_URL")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
RESULT_LIMIT = int(os.getenv("RESULT_LIMIT") or "1999")
MAX_RETRIES = int(os.getenv("MAX_RETRIES") or "3")
BACKOFF_SECONDS = int(os.getenv("BACKOFF_SECONDS") or "20")
PRE_FETCH_DELAY_MIN = float(os.getenv("PRE_FETCH_DELAY_MIN") or "5.0")
PRE_FETCH_DELAY_MAX = float(os.getenv("PRE_FETCH_DELAY_MAX") or "15.0")
INTER_PAGE_DELAY_MIN = float(os.getenv("INTER_PAGE_DELAY_MIN") or "2.0")
INTER_PAGE_DELAY_MAX = float(os.getenv("INTER_PAGE_DELAY_MAX") or "5.0")
RESULT_WAIT_TIMEOUT_MS = int(os.getenv("RESULT_WAIT_TIMEOUT_MS") or "30000")
WARMUP_DWELL_MIN = float(os.getenv("WARMUP_DWELL_MIN") or "4.0")
WARMUP_DWELL_MAX = float(os.getenv("WARMUP_DWELL_MAX") or "9.0")
COOLDOWN_MINUTES = int(os.getenv("COOLDOWN_MINUTES") or "15")
ALLOW_BLOCK_PAGES = os.getenv("ALLOW_BLOCK_PAGES", "false").lower() == "true"

_SEARCH_INPUT = "input#businessNameTextBox"
_GRID_ROW = "#businessSearchResultsDiv tr[role='row']:has(td[role='gridcell'])"
_COUNT_LABEL = "label#search-detail-count"
_NO_RESULTS_PHRASES = ("no record", "no results", "0 items", "no business")


@dataclass
class FetchResult:
    status: str
    total_results: int = 0
    rows: list | None = None
    message: str = ""


def is_block_page(page):
    body = page.locator("body").inner_text(timeout=5000).lower()
    phrases = ("access denied", "pardon our interruption", "errors.edgesuite.net")
    for phrase in phrases:
        if phrase in body:
            return True, phrase
    return False, ""


def _profile_is_fresh(profile_dir: str) -> bool:
    return not os.path.exists(profile_dir) or not os.listdir(profile_dir)


def _warmup(page):
    page.goto(WARMUP_URL, wait_until="domcontentloaded")
    page.mouse.move(200, 200)
    page.mouse.wheel(0, 400)
    time.sleep(random.uniform(WARMUP_DWELL_MIN, WARMUP_DWELL_MAX))


def wait_for_result_count(page, timeout_ms: int):
    deadline = time.time() + timeout_ms / 1000
    while time.time() < deadline:
        rows = page.locator(_GRID_ROW).count()
        label_text = ""
        try:
            label_text = page.locator(_COUNT_LABEL).inner_text(timeout=500)
        except Exception:
            pass
        body_text = page.locator("body").inner_text(timeout=1000).lower()
        if rows > 0 or any(p in body_text for p in _NO_RESULTS_PHRASES) or re.search(r"\d+", label_text):
            return True
        time.sleep(0.5)
    return False


def capture_page_details(page):
    url = page.url
    title = page.title()
    body = page.locator("body").inner_text(timeout=5000)
    return url, title, body[:4000]


def fetch_prefix(prefix: str, session: dict) -> FetchResult:
    if not TARGET_URL or not WARMUP_URL:
        raise RuntimeError("TARGET_URL and WARMUP_URL are required")

    profile_dir = session["profile_dir"]
    fresh = _profile_is_fresh(profile_dir)

    for attempt in range(1, MAX_RETRIES + 1):
        page = None
        try:
            time.sleep(random.uniform(PRE_FETCH_DELAY_MIN, PRE_FETCH_DELAY_MAX))

            # Camoufox is used as a context manager — it yields a BrowserContext directly.
            # Calling new_page() on the context (not the Camoufox object) is correct.
            with Camoufox(
                headless=HEADLESS,
                persistent_context=True,
                user_data_dir=profile_dir,
                geoip=True,
            ) as context:
                page = context.new_page()
                page.add_init_script(path=os.path.join(os.path.dirname(__file__), "preload.js"))

                if fresh:
                    _warmup(page)

                page.goto(TARGET_URL, wait_until="domcontentloaded")
                blocked, reason = is_block_page(page)
                if blocked and not ALLOW_BLOCK_PAGES:
                    url, title, body = capture_page_details(page)
                    db.log_session_run(session["id"], prefix, "blocked", url, title, reason, body)
                    db.mark_session_blocked(session["id"], reason, COOLDOWN_MINUTES)
                    return FetchResult(status="blocked", message=reason)

                page.locator(_SEARCH_INPUT).fill(prefix)
                page.locator(_SEARCH_INPUT).press("Enter")

                if not wait_for_result_count(page, RESULT_WAIT_TIMEOUT_MS):
                    raise RuntimeError("timed out waiting for results")

                total_results = parser.parse_results_count(page)
                if total_results > RESULT_LIMIT:
                    url, title, body = capture_page_details(page)
                    db.log_session_run(session["id"], prefix, "branch", url, title, f"branch at {total_results}", body)
                    db.mark_session_success(session["id"])
                    return FetchResult(status="ok", total_results=total_results, rows=[])

                seen_ids = set()
                rows = parser.extract_rows_from_current_page(page, prefix, seen_ids)
                total_pages = parser.get_total_pages(page)
                current_page = 1
                while current_page < total_pages:
                    next_link = parser.get_next_page_link(page, current_page)
                    if not next_link:
                        break
                    time.sleep(random.uniform(INTER_PAGE_DELAY_MIN, INTER_PAGE_DELAY_MAX))
                    next_link.click()
                    page.wait_for_load_state("domcontentloaded")
                    wait_for_result_count(page, RESULT_WAIT_TIMEOUT_MS)
                    current_page += 1
                    rows.extend(parser.extract_rows_from_current_page(page, prefix, seen_ids))

                url, title, body = capture_page_details(page)
                db.log_session_run(session["id"], prefix, "ok", url, title, f"rows={len(rows)}", body)
                db.mark_session_success(session["id"])
                return FetchResult(status="ok", total_results=total_results, rows=rows)

        except Exception as exc:
            if attempt >= MAX_RETRIES:
                if page:
                    try:
                        url, title, body = capture_page_details(page)
                    except Exception:
                        url, title, body = TARGET_URL, "", ""
                else:
                    url, title, body = TARGET_URL, "", ""
                db.log_session_run(session["id"], prefix, "failed", url, title, str(exc), body)
                db.mark_session_failure(session["id"], str(exc))
                return FetchResult(status="failed", message=str(exc))
            time.sleep(BACKOFF_SECONDS * random.uniform(0.5, 1.5))

    return FetchResult(status="failed", message="exhausted retries")
