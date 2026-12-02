from __future__ import annotations

import math
import random
import re
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from playwright.async_api import Error as PlaywrightError

from src.pages.base_page import BasePage

JOB_LINK_SELECTOR = "a[href*='/viec-lam/'][href*='.html']"


class TopCVJobListPage(BasePage):
    BASE_URL = "https://www.topcv.vn/tim-viec-lam-cong-nghe-thong-tin-cr257"
    NAVIGATION_ATTEMPTS = 4
    INTER_PAGE_DELAY_MS = (3_000, 6_000)
    RATE_LIMIT_BACKOFF_STEP_MS = 60_000  # 429 waits 60s, 120s, 180s

    @classmethod
    def page_url(cls, page_num: int) -> str:
        query = urlencode(
            {
                "type_keyword": 1,
                "page": page_num,
                "category_family": "r257",
                "saturday_status": 0,
                "sba": 55,
            }
        )
        return f"{cls.BASE_URL}?{query}"

    @classmethod
    def inter_page_delay_ms(cls, page_num: int) -> int:
        """Random pause before paging forward, to avoid bursts that trigger 429."""
        if page_num <= 1:
            return 0
        low, high = cls.INTER_PAGE_DELAY_MS
        return random.randint(low, high)

    @classmethod
    def retry_delay_ms(cls, attempt: int, status: object) -> int:
        """HTTP 429 is a quota window: wait long. Other failures: short linear backoff."""
        if status == 429:
            return attempt * cls.RATE_LIMIT_BACKOFF_STEP_MS
        return attempt * 2_000

    async def goto_page(self, page_num: int) -> bool:
        target_url = self.page_url(page_num)
        pause_ms = self.inter_page_delay_ms(page_num)
        if pause_ms:
            await self.page.wait_for_timeout(pause_ms)
        for attempt in range(1, self.NAVIGATION_ATTEMPTS + 1):
            response = None
            try:
                response = await self.page.goto(
                    target_url, wait_until="domcontentloaded", timeout=45_000
                )

                if response is None or response.status != 429:
                    await self.page.wait_for_selector(JOB_LINK_SELECTOR, timeout=20_000)
            except PlaywrightError:
                pass

            actual_page = parse_qs(urlsplit(self.page.url).query).get("page", [""])[0]
            has_links = await self.page.locator(JOB_LINK_SELECTOR).count() > 0
            if actual_page == str(page_num) and has_links:
                await self.page.wait_for_timeout(750)
                return True

            status = response.status if response else "no-response"
            if attempt < self.NAVIGATION_ATTEMPTS:
                delay_ms = self.retry_delay_ms(attempt, status)
                print(
                    f"[topcv] Trang {page_num} chua san sang "
                    f"(lan {attempt}/{self.NAVIGATION_ATTEMPTS}, status={status}); "
                    f"thu lai sau {delay_ms // 1000}s"
                )
                await self.page.wait_for_timeout(delay_ms)
        return False

    async def get_job_urls(self) -> list[str]:
        return [url for url, _ in await self.get_job_summaries()]

    async def get_job_summaries(self) -> list[tuple[str, str]]:
        items = await self.page.locator(JOB_LINK_SELECTOR).evaluate_all(
            """elements => elements.map(element => ({
                href: element.href,
                title: (element.innerText || '').trim()
            }))"""
        )
        result: dict[str, str] = {}
        for item in items:
            href = item.get("href") or ""
            parts = urlsplit(href)
            if not re.search(r"/viec-lam/.+/\d+\.html$", parts.path):
                continue
            canonical = urlunsplit(
                (
                    parts.scheme or "https",
                    parts.netloc or "www.topcv.vn",
                    parts.path,
                    "",
                    "",
                )
            )
            title = str(item.get("title") or "").strip()
            if canonical not in result or (not result[canonical] and title):
                result[canonical] = title
        return list(result.items())

    async def get_total_jobs(self) -> int:
        headline = await self.safe_text("h1")
        match = re.search(r"([\d.,]+)\s+việc làm", headline or "", re.IGNORECASE)
        if not match:
            raise ValueError("Khong doc duoc tong so job TopCV")
        return int(re.sub(r"\D", "", match.group(1)))

    async def get_total_pages(self, total_jobs: int, page_size: int) -> int:
        hrefs = await self.safe_attr_all("a[href*='page=']", "href")
        pages: list[int] = []
        for href in hrefs:
            if not href.startswith("http"):
                continue
            parts = urlsplit(href)
            if parts.path != urlsplit(self.BASE_URL).path:
                continue
            raw = parse_qs(parts.query).get("page", [""])[0]
            if raw.isdigit():
                pages.append(int(raw))
        if pages:
            return max(pages)
        return math.ceil(total_jobs / max(page_size, 1))
