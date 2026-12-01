"""Session-backed, headed crawler for IT jobs from TopDev."""

import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import BrowserContext
from playwright.async_api import Error as PlaywrightError

from crawl.pages.topdev_job_detail_page import TopDevJobDetailPage
from crawl.pages.topdev_job_list_page import TopDevJobListPage
from crawl.topdev_it_filter import classify_topdev_it_job
from src.schemas.raw_job import RawJobPosting
from src.scrapers.base import BaseScraper
from src.scrapers.errors import (
    CrawlCompletenessError,
    JobFilteredOutError,
    SalarySessionError,
)
from src.scrapers.incremental import IncrementalUrlSelector
from src.scrapers.normalization import (
    classify_time_info,
    clean_list,
    clean_optional,
    extract_city,
    extract_experience,
    short_description,
)


class TopDevScraper(BaseScraper):
    source_name = "topdev"

    async def new_context(self, browser) -> BrowserContext:
        state_path = Path(self.storage_state_path)  # type: ignore
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state.pop("topdev_session_storage", None)
        state.pop("topdev_salary_probe_url", None)
        options = self._context_options()
        options["storage_state"] = state
        return await browser.new_context(**options)

    async def check_salary_session(self, context: BrowserContext) -> None:
        """Check the first page, see false positive from job public salary."""
        list_tab = await context.new_page()
        detail_tab = await context.new_page()
        try:
            listing = TopDevJobListPage(list_tab)
            await listing.goto_page(1)
            urls = await listing.get_job_urls()
            if not urls:
                raise CrawlCompletenessError(
                    "TopDev khong co URL job de kiem tra session"
                )
            prompts = list_tab.get_by_text("Login to view salary", exact=True)
            if await prompts.count():
                raise SalarySessionError(
                    "TopDev session khong hop le: danh sach route moi van an salary"
                )

            checked = 0
            for url in urls:
                detail = TopDevJobDetailPage(detail_tab)
                await detail.goto(url)
                salary = clean_optional(await detail.get_salary_text())
                checked += 1
                if salary and "login to view salary" in salary.lower():
                    title = await detail.get_title()
                    raise SalarySessionError(
                        "TopDev session khong hop le: "
                        f"job mau {title or url!r} van an salary"
                    )
                print(
                    f"[topdev] Session sample {checked}/{len(urls)}: "
                    f"salary_text={salary or 'NULL'}"
                )

            print(
                f"[topdev] SESSION OK - {checked}/{len(urls)} job page dau "
                "khong con login prompt"
            )
        finally:
            await detail_tab.close()
            await list_tab.close()

    async def get_job_urls(
        self,
        context: BrowserContext,
        max_pages: int | None = None,
        existing_job_ids: set[str] | None = None,
        known_pages_stop: int = 3,
    ) -> list[str]:
        page = await context.new_page()
        try:
            list_page = TopDevJobListPage(page)
            job_urls: list[str] = []
            seen_urls: set[str] = set()
            incremental = existing_job_ids is not None
            selector = IncrementalUrlSelector(
                existing_job_ids or set(), known_pages_stop
            )
            listing_count = 0
            expected_jobs = 0
            first_page_urls: list[str] = []
            last_listing_error: PlaywrightError | None = None
            for attempt in range(1, 5):
                try:
                    await list_page.goto_page(1)
                    first_page_urls = await list_page.get_job_urls()
                    expected_jobs = await list_page.get_total_jobs()
                    if first_page_urls and expected_jobs:
                        break
                except PlaywrightError as exc:
                    last_listing_error = exc
                if attempt < 4:
                    delay_ms = attempt * 10_000
                    print(
                        f"[topdev] Trang 1 thieu listing/headline "
                        f"(lan {attempt}/4); retry sau {delay_ms // 1000}s"
                    )
                    await page.wait_for_timeout(delay_ms)
            if not first_page_urls or not expected_jobs:
                raise CrawlCompletenessError(
                    "TopDev trang 1 khong tai duoc listing/headline sau 4 lan"
                ) from last_listing_error
            expected_pages = (expected_jobs + len(first_page_urls) - 1) // len(
                first_page_urls
            )
            pages_to_crawl = min(expected_pages, max_pages or expected_pages)
            print(
                f"[topdev] Website cong bo {expected_jobs} job / "
                f"{expected_pages} trang; se crawl {pages_to_crawl} trang"
            )
            page_size = len(first_page_urls)
            print("[topdev] Da nap crawl/storage_state/topdev_state.json")
            underfilled_pages: list[tuple[int, int, int]] = []
            for page_num in range(1, pages_to_crawl + 1):
                expected_on_page = min(
                    page_size,
                    max(expected_jobs - (page_num - 1) * page_size, 0),
                )
                page_urls: list[str] = []
                for attempt in range(1, 4):
                    await list_page.goto_page(page_num)
                    page_urls = await list_page.wait_for_job_urls(
                        expected_on_page, timeout_ms=5_000
                    )
                    if len(page_urls) >= expected_on_page:
                        break
                    print(
                        f"[topdev] Trang {page_num} moi co "
                        f"{len(page_urls)}/{expected_on_page} job; "
                        f"retry {attempt}/3"
                    )
                if len(page_urls) < expected_on_page:
                    underfilled_pages.append(
                        (page_num, len(page_urls), expected_on_page)
                    )
                listing_count += len(page_urls)
                canonical_urls: list[str] = []
                page_seen_urls: set[str] = set()
                for url in page_urls:
                    parts = urlsplit(url)
                    canonical = urlunsplit(
                        (parts.scheme, parts.netloc, parts.path, "", "")
                    )
                    seen_urls.add(canonical)
                    if canonical not in page_seen_urls:
                        page_seen_urls.add(canonical)
                        canonical_urls.append(canonical)
                selection = selector.select_page(canonical_urls)
                job_urls.extend(selection.new_urls)
                print(
                    f"[topdev] Trang {page_num}: {len(page_urls)} job, "
                    f"moi {len(selection.new_urls)}, "
                    f"da co {selection.known_count}, tong moi {len(job_urls)} URL"
                )
                if incremental and selection.should_stop:
                    print(
                        f"[topdev] Early-stop tai trang {page_num}: "
                        f"{known_pages_stop} trang lien tiep chi co job da biet"
                    )
                    break
            if not incremental and max_pages is None:
                duplicate_count = listing_count - len(seen_urls)
                if listing_count == expected_jobs:
                    print(
                        f"[topdev] Da doi chieu du {listing_count}/{expected_jobs} "
                        f"listing; {len(seen_urls)} URL unique, "
                        f"bo {duplicate_count} URL trung"
                    )
                else:
                    page_summary = ", ".join(
                        f"trang {number}: {actual}/{expected}"
                        for number, actual, expected in underfilled_pages
                    )
                    print(
                        f"[topdev] CANH BAO: website={expected_jobs}, "
                        f"doc duoc={listing_count} listing; "
                        f"van tiep tuc crawl {len(seen_urls)} URL unique. "
                        f"Trang thieu: {page_summary or 'website thay doi khi dang crawl'}"
                    )
            return job_urls
        finally:
            await page.close()

    async def scrape_job_detail(
        self, context: BrowserContext, url: str
    ) -> RawJobPosting:
        page = await context.new_page()
        try:
            detail = TopDevJobDetailPage(page)
            await detail.goto(url)
            title = await detail.get_title()
            company_name = await detail.get_company_name()
            if not title or not company_name:
                raise ValueError("Trang chi tiet thieu job_title hoac company_name")
            skills = clean_list(await detail.get_required_skills())
            is_it, reason = classify_topdev_it_job(title, skills)
            if not is_it:
                raise JobFilteredOutError(f"{title} ({reason})")
            time_info_raw = await detail.get_time_info_raw()
            return RawJobPosting(
                job_id_nk=urlsplit(url).path.rstrip("/").split("/")[-1],
                source_name="topdev",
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
                industry=clean_optional(await detail.get_industry()),
                country=clean_optional(await detail.get_country()),
                posted_date=await detail.get_posted_date(),  # type: ignore
                time_info_raw=clean_optional(time_info_raw),
                time_info_label=classify_time_info(time_info_raw),  # type: ignore
            )
        finally:
            await page.close()
