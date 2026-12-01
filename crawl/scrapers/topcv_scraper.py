"""Session-free crawler for IT jobs from TopCV."""

import asyncio
import math
from datetime import UTC, datetime
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext

from crawl.pages.topcv_job_detail_page import TopCVJobDetailPage
from crawl.pages.topcv_job_list_page import TopCVJobListPage
from crawl.topcv_it_filter import classify_topcv_it_job, has_obvious_non_it_title
from src.schemas.raw_job import RawJobPosting
from src.scrapers.base import BaseScraper
from src.scrapers.errors import CrawlCompletenessError, JobFilteredOutError
from src.scrapers.incremental import IncrementalUrlSelector, job_id_from_url
from src.scrapers.normalization import (
    classify_time_info,
    clean_list,
    clean_optional,
    extract_city,
    extract_experience,
    short_description,
)


class TopCVScraper(BaseScraper):
    source_name = "topcv"
    DETAIL_INTERVAL_SECONDS = 160

    def detail_delay_ms(self, now: float) -> int:
        """Remaining delay before the next detail request; never after the last one."""
        last_request = getattr(self, "_last_detail_request_at", None)
        if last_request is None:
            return 0
        remaining = self.DETAIL_INTERVAL_SECONDS - (now - last_request)
        return max(0, math.ceil(remaining * 1000))

    async def _respect_detail_rate_limit(self, page) -> None:
        loop = asyncio.get_running_loop()
        delay_ms = self.detail_delay_ms(loop.time())
        if delay_ms:
            await page.wait_for_timeout(delay_ms)
        self._last_detail_request_at = loop.time()

    async def new_context(self, browser) -> BrowserContext:
        options = self._context_options()
        options["locale"] = "vi-VN"
        context = await browser.new_context(**options)

        async def block_heavy_assets(route) -> None:
            if route.request.resource_type in {"image", "font", "media"}:
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", block_heavy_assets)
        self._detail_page = None
        return context

    async def get_job_urls(
        self,
        context: BrowserContext,
        max_pages: int | None = None,
        existing_job_ids: set[str] | None = None,
        known_pages_stop: int = 3,
    ) -> list[str]:
        page = await context.new_page()
        try:
            listing = TopCVJobListPage(page)
            if not await listing.goto_page(1):
                raise CrawlCompletenessError(
                    "TopCV trang 1 khong tai duoc sau nhieu lan thu"
                )
            total_jobs = await listing.get_total_jobs()
            first_summaries = await listing.get_job_summaries()
            first_urls = [url for url, _ in first_summaries]
            if not first_urls:
                raise CrawlCompletenessError("TopCV trang 1 khong co URL job")
            total_pages = await listing.get_total_pages(total_jobs, len(first_urls))
            pages_to_crawl = min(total_pages, max_pages or total_pages)
            print(
                f"[topcv] Website cong bo {total_jobs} job / {total_pages} trang; "
                f"se crawl {pages_to_crawl} trang"
            )

            selector = IncrementalUrlSelector(
                existing_job_ids or set(), known_pages_stop
            )
            incremental = existing_job_ids is not None
            selected: list[str] = []
            for page_num in range(1, pages_to_crawl + 1):
                if page_num > 1 and not await listing.goto_page(page_num):
                    raise CrawlCompletenessError(
                        f"TopCV trang {page_num}/{total_pages} khong tai duoc"
                    )
                summaries = (
                    first_summaries
                    if page_num == 1
                    else await listing.get_job_summaries()
                )
                page_urls = [
                    url
                    for url, title in summaries
                    if not has_obvious_non_it_title(title)
                ]
                listing_filtered = len(summaries) - len(page_urls)
                if not page_urls:
                    raise CrawlCompletenessError(
                        f"TopCV trang {page_num} khong co URL job"
                    )
                selection = selector.select_page(page_urls)
                selected.extend(selection.new_urls)
                print(
                    f"[topcv] Trang {page_num}: {len(summaries)} listing, "
                    f"bo som {listing_filtered} non-IT, "
                    f"moi {len(selection.new_urls)}, da co {selection.known_count}, "
                    f"tong moi {len(selected)} URL"
                )
                if incremental and selection.should_stop:
                    print(
                        f"[topcv] Early-stop tai trang {page_num}: "
                        f"{known_pages_stop} trang lien tiep chi co job da biet"
                    )
                    break
            return selected
        finally:
            await page.close()

    async def scrape_job_detail(
        self, context: BrowserContext, url: str
    ) -> RawJobPosting:
        page = self._detail_page
        if page is None or page.is_closed():
            page = await context.new_page()
            self._detail_page = page
        detail = TopCVJobDetailPage(page)
        await self._respect_detail_rate_limit(page)
        await detail.goto(url)
        try:
            title = await detail.get_title()
            company_name = await detail.get_company_name()
            if not title or not company_name:
                raise ValueError("Trang chi tiet thieu job_title hoac company_name")

            industry = clean_optional(await detail.get_industry())
            skills = clean_list(await detail.get_required_skills())
            is_it, reason = classify_topcv_it_job(title, industry, skills)
            if not is_it:
                raise JobFilteredOutError(f"{title} ({reason})")

            time_info_raw = await detail.get_time_info_raw()
            job_id = job_id_from_url(url)
            if not job_id:
                raise ValueError(f"Khong doc duoc job_id tu URL: {urlsplit(url).path}")
            result = RawJobPosting(
                job_id_nk=job_id,
                source_name="topcv",
                scraped_at=datetime.now(UTC),
                job_title=title.strip(),
                company_name=company_name.strip(),
                experience=extract_experience(await detail.get_experience_raw()),
                salary_text=clean_optional(await detail.get_salary_text()),
                location=extract_city(await detail.get_location_raw()),
                skills=skills,
                job_type=clean_optional(await detail.get_job_type()),
                job_description=short_description(await detail.get_description_raw()),
                company_size=clean_optional(await detail.get_company_size_raw()),
                industry=industry,
                country=clean_optional(await detail.get_country()),
                posted_date=await detail.get_posted_date(),  # type: ignore
                time_info_raw=clean_optional(time_info_raw),
                time_info_label=classify_time_info(time_info_raw),  # type: ignore
            )
            return result
        except Exception as exc:
            if not isinstance(exc, JobFilteredOutError):
                await page.close()
                self._detail_page = None
            raise
