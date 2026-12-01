"""Page Object for Indeed Vietnam IT search results."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from playwright.async_api import Error as PlaywrightError

from src.pages.base_page import BasePage

JOB_LINK_SELECTOR = "a.jcs-JobTitle[data-jk]"
BLOCK_MARKERS = (
    "request blocked",
    "access denied",
    "verify you are human",
    "additional verification required",
)


@dataclass(frozen=True)
class IndeedJobSummary:
    url: str
    job_id: str
    title: str
    time_info_raw: str | None


class IndeedJobListPage(BasePage):
    NAVIGATION_ATTEMPTS = 3
    REQUEST_DELAY_MS = 5_000

    def __init__(
        self,
        page,
        base_url: str = "https://jobs.vn.indeed.com/jobs",
        query_text: str = "it jobs",
        location: str | None = None,
    ):
        super().__init__(page)
        self.base_url = base_url
        self.query_text = query_text
        self.location = location

    def page_url(self, page_num: int) -> str:
        query = {"q": self.query_text}
        if self.location:
            query["l"] = self.location
        if page_num > 1:
            query["start"] = str((page_num - 1) * 10)
        return f"{self.base_url}?{urlencode(query)}"

    async def goto_page(self, page_num: int) -> None:
        target_url = self.page_url(page_num)
        for attempt in range(1, self.NAVIGATION_ATTEMPTS + 1):
            response = None
            try:
                response = await self.page.goto(
                    target_url, wait_until="domcontentloaded", timeout=60_000
                )
                await self.page.wait_for_timeout(2_000)
            except PlaywrightError:
                pass

            body = (await self.page.locator("body").inner_text()).lower()
            if any(marker in body for marker in BLOCK_MARKERS):
                raise PermissionError(
                    f"Indeed Cloudflare/WAF tai trang {page_num}; "
                    "checkpoint da giu trang truoc, hay resume bang browser moi"
                )
            if await self.page.locator(JOB_LINK_SELECTOR).count():
                await self.page.wait_for_timeout(self.REQUEST_DELAY_MS)
                return
            if attempt < self.NAVIGATION_ATTEMPTS:
                status = response.status if response else "no-response"
                print(
                    f"[indeed] Trang {page_num} chua san sang "
                    f"(lan {attempt}/{self.NAVIGATION_ATTEMPTS}, status={status}); retry"
                )
                await self.page.wait_for_timeout(attempt * 3_000)
        raise TimeoutError(f"Indeed trang {page_num} khong co job cards")

    async def get_job_summaries(self) -> list[IndeedJobSummary]:
        raw_items = await self.page.locator(JOB_LINK_SELECTOR).evaluate_all(
            """nodes => nodes.map(node => {
                const card = node.closest('div.job_seen_beacon');
                const date = card && card.querySelector('.date');
                return {
                    href: node.href,
                    jobId: node.getAttribute('data-jk'),
                    title: (node.innerText || '').trim(),
                    timeInfo: date ? (date.innerText || '').trim() : null
                };
            })"""
        )
        result: dict[str, IndeedJobSummary] = {}
        for item in raw_items:
            href = str(item.get("href") or "")
            job_id = str(item.get("jobId") or "").strip()
            title = str(item.get("title") or "").strip()
            path = urlsplit(href).path

            if path not in {"/rc/clk", "/pagead/clk"}:
                continue
            if not re.fullmatch(r"[0-9a-f]{16}", job_id):
                continue
            host = urlsplit(self.base_url).netloc
            canonical = f"https://{host}/viewjob?jk={job_id}"
            result[job_id] = IndeedJobSummary(
                url=canonical,
                job_id=job_id,
                title=title,
                time_info_raw=str(item.get("timeInfo") or "").strip() or None,
            )
        return list(result.values())

    async def has_next_page(self) -> bool:
        next_link = self.page.locator("[data-testid='pagination-page-next']")
        if not await next_link.count():
            return False
        if await next_link.first.get_attribute("aria-disabled") == "true":
            return False
        return bool(await next_link.first.get_attribute("href"))
