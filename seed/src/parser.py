import math
import re

_ROW_SELECTOR = "#businessSearchResultsDiv tr[role='row']:has(td[role='gridcell'])"
_PAGER_INFO = "#businessSearchResultsDiv > div > span.k-pager-info.k-label"
_COL_NAME = 0
_COL_ID = 1
_COL_TYPE = 2
_COL_STATUS = 3
_COL_DATE = 4
_MIN_COLS = 5


def safe_text(element) -> str:
    try:
        return (element.inner_text() or "").strip()
    except Exception:
        return ""


def parse_results_count(page) -> int:
    """Return total item count from the pager info label.
    Label text: '101 - 110 of 1465 items'  →  1465
    """
    try:
        text = page.locator(_PAGER_INFO).inner_text(timeout=3000)
        # grab the number after 'of'
        m = re.search(r"of\s+([\d,]+)", text, re.IGNORECASE)
        if m:
            return int(m.group(1).replace(",", ""))
    except Exception:
        pass
    return 0


def _page_size_from_pager(page) -> int:
    """Infer page size from the pager label (e.g. '1 - 10 of 1465' → 10)."""
    try:
        text = page.locator(_PAGER_INFO).inner_text(timeout=3000)
        # '1 - 10 of 1465 items'
        m = re.match(r"(\d+)\s*-\s*(\d+)", text.strip())
        if m:
            return int(m.group(2)) - int(m.group(1)) + 1
    except Exception:
        pass
    return 10  # safe default


def get_total_pages(page) -> int:
    total = parse_results_count(page)
    if total == 0:
        return 1
    page_size = _page_size_from_pager(page)
    return math.ceil(total / page_size)


def get_next_page_link(page, current_page: int):
    """Click the pager link for current_page+1.
    The pager is a sliding window so we target data-page attribute directly.
    Returns the locator if found, else None (we are on the last page).
    """
    target = current_page + 1
    selector = f"#businessSearchResultsDiv > div > ul > li > a.k-link[data-page='{target}']"
    locator = page.locator(selector)
    return locator if locator.count() > 0 else None


def extract_rows_from_current_page(page, prefix: str, seen_ids: set[int]):
    rows = []
    locator = page.locator(_ROW_SELECTOR)
    for i in range(locator.count()):
        row = locator.nth(i)
        cells = row.locator("td[role='gridcell']")
        if cells.count() < _MIN_COLS:
            continue
        business_id_raw = safe_text(cells.nth(_COL_ID))
        digits = re.sub(r"\D+", "", business_id_raw)
        if not digits:
            continue
        business_id = int(digits)
        if business_id in seen_ids:
            continue
        seen_ids.add(business_id)
        rows.append(
            {
                "business_id": business_id,
                "name": safe_text(cells.nth(_COL_NAME)),
                "type": safe_text(cells.nth(_COL_TYPE)),
                "status": safe_text(cells.nth(_COL_STATUS)),
                "create_date": safe_text(cells.nth(_COL_DATE)),
                "prefix": prefix,
            }
        )
    return rows
