import re

_ROW_SELECTOR = "#businessSearchResultsDiv tr[role='row']:has(td[role='gridcell'])"
_PAGER_LINKS = "#businessSearchResultsDiv > div > ul > li > a.k-link[data-page]"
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
    selectors = ["label#search-detail-count", "span.k-pager-info.k-label"]
    for selector in selectors:
        try:
            text = page.locator(selector).inner_text(timeout=1000)
        except Exception:
            continue
        digits = re.findall(r"\d+", text.replace(",", ""))
        if digits:
            if "of" in text.lower() and len(digits) >= 1:
                return int(digits[-1])
            return int(digits[0])
    return 0


def get_total_pages(page) -> int:
    try:
        links = page.locator(_PAGER_LINKS)
        values = []
        for i in range(links.count()):
            data_page = links.nth(i).get_attribute("data-page")
            if data_page and data_page.isdigit():
                values.append(int(data_page))
        return max(values) if values else 1
    except Exception:
        return 1


def get_next_page_link(page, current_page: int):
    selector = f"#businessSearchResultsDiv > div > ul > li > a.k-link[data-page='{current_page + 1}']"
    locator = page.locator(selector)
    return locator if locator.count() else None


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
