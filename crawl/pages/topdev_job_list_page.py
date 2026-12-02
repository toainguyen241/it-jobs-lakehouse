"""TopDevJobListPage — Page Object for the TopDev job listing page."""

from __future__ import annotations

import asyncio
import math
import re

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from src.pages.base_page import BasePage

JOB_LINK_SELECTOR = "a[href^='/viec-lam/']:not([href*='/tim-kiem'])"
JOB_CARD_WAIT_TIMEOUT_MS = 10_000


class TopDevJobListPage(BasePage):
    BASE_URL = "https://topdev.vn/viec-lam/tim-kiem"

    async def goto_page(self, page_num: int) -> None:
        await self.page.goto(f"{self.BASE_URL}?page={page_num}")

        try:
            await self.page.wait_for_selector(
                JOB_LINK_SELECTOR, timeout=JOB_CARD_WAIT_TIMEOUT_MS
            )
        except PlaywrightTimeoutError:
            pass

    async def get_job_urls(self) -> list[str]:
        """Returns a list of job detail URLs, with duplicates removed."""
        hrefs = await self.safe_attr_all(JOB_LINK_SELECTOR, "href")

        seen: set[str] = set()
        result: list[str] = []
        for h in hrefs:
            if not h:
                continue
            full_url = h if h.startswith("http") else f"https://topdev.vn{h}"
            if full_url not in seen:
                seen.add(full_url)
                result.append(full_url)
        return result

    async def wait_for_job_urls(
        self, expected_count: int, timeout_ms: int = 10_000
    ) -> list[str]:
        """Allow the SPA to render the required number of jobs; if a timeout occurs, return the most complete snapshot available."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_ms / 1000
        best_urls: list[str] = []
        while True:
            urls = await self.get_job_urls()
            if len(urls) > len(best_urls):
                best_urls = urls
            if len(urls) >= expected_count or loop.time() >= deadline:
                return best_urls
            await self.page.wait_for_timeout(300)

    async def has_jobs(self) -> bool:
        return len(await self.get_job_urls()) > 0

    async def get_total_jobs(self) -> int:
        await self.page.wait_for_function(
            """() => [...document.body.innerText.matchAll(/([\\d,.]+)\\s+(?:kết quả|results)/gi)]
                .some(match => Number(match[1].replace(/\\D/g, '')) > 0)""",
            timeout=10_000,
        )
        body = await self.safe_text("body")
        matches = re.findall(
            r"([\d,.]+)\s+(?:kết quả|results)",
            body or "",
            re.I,  # noqa: FURB167
        )
        totals = [int(re.sub(r"\D", "", value)) for value in matches]
        if not totals:
            raise ValueError("Khong doc duoc tong so job TopDev")
        return max(totals)

    async def get_total_pages(self) -> int:
        page_size = len(await self.get_job_urls())
        if page_size < 1:
            raise ValueError("Khong doc duoc page size TopDev")
        return math.ceil(await self.get_total_jobs() / page_size)

    async def has_next_page(self) -> bool:
        await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await self.page.wait_for_timeout(500)
        next_link = self.page.get_by_label("Go to next page")
        if not await next_link.count():
            return False
        class_name = (await next_link.first.get_attribute("class")) or ""
        class_tokens = set(class_name.split())
        aria_disabled = await next_link.first.get_attribute("aria-disabled")
        return (
            "pointer-events-none" not in class_tokens
            and "opacity-0" not in class_tokens
            and aria_disabled != "true"
        )
