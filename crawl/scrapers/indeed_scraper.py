"""Session-backed, headed crawler for IT jobs from Indeed Vietnam."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from playwright.async_api import BrowserContext

from crawl.indeed_it_filter import classify_indeed_it_job, extract_indeed_skills
from crawl.pages.indeed_job_detail_page import IndeedJobDetailPage
from crawl.pages.indeed_job_list_page import IndeedJobListPage
from src.schemas.raw_job import RawJobPosting
from src.scrapers.base import BaseScraper
from src.scrapers.errors import CrawlCompletenessError, JobFilteredOutError
from src.scrapers.incremental import IncrementalUrlSelector, job_id_from_url
from src.scrapers.normalization import (
    clean_optional,
    extract_city,
    extract_experience,
    short_description,
)


def parse_indeed_posted_date(raw: str | None, today: date | None = None) -> date | None:
    if not raw:
        return None
    current = today or datetime.now(UTC).date()
    value = raw.casefold()
    if any(
        marker in value for marker in ("today", "just posted", "hôm nay", "vừa đăng")
    ):
        return current
    match = re.search(r"(\d+)\s*(?:day|days|ngày)", value)
    if match:
        return current - timedelta(days=int(match.group(1)))
    return None


_COUNTRY_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("United States", ("united states", "usa", "u.s.", "new york", "california")),
    ("United Kingdom", ("united kingdom", "uk", "london")),
    ("Singapore", ("singapore",)),
    ("Thailand", ("thailand", "bangkok")),
    ("Malaysia", ("malaysia", "kuala lumpur")),
    ("Japan", ("japan", "tokyo", "osaka")),
    ("South Korea", ("south korea", "seoul")),
    ("Australia", ("australia", "sydney", "melbourne")),
    ("Canada", ("canada", "toronto", "vancouver")),
    ("India", ("india", "bengaluru", "bangalore", "hyderabad")),
    ("Philippines", ("philippines", "manila")),
    ("Indonesia", ("indonesia", "jakarta")),
    ("Germany", ("germany", "berlin", "munich")),
    ("France", ("france", "paris")),
    ("Netherlands", ("netherlands", "amsterdam")),
)


def infer_indeed_country(
    location: str | None, default_country: str | None
) -> str | None:
    """Infer explicit foreign countries; otherwise retain the search scope default."""
    value = (location or "").casefold()
    for country, markers in _COUNTRY_PATTERNS:
        if any(marker in value for marker in markers):
            return country
    return default_country


class IndeedScraper(BaseScraper):
    source_name = "indeed"
    LISTING_CHECKPOINT = Path("crawl/tmp/indeed_listing_checkpoint.json")
    DETAIL_CHECKPOINT = Path("crawl/tmp/indeed_detail_checkpoint.jsonl")
    MAX_CONSECUTIVE_DETAIL_FAILURES = 5
    SEARCH_SCOPES = (
        (
            "vietnam",
            "https://jobs.vn.indeed.com/jobs",
            "it jobs",
            None,
            "Vietnam",
        ),
        (
            "global_remote",
            "https://www.indeed.com/jobs",
            "it jobs",
            "Remote",
            "United States",
        ),
    )

    def __init__(self, storage_state_path: str):
        super().__init__(storage_state_path)
        self._time_info_by_job_id: dict[str, str | None] = {}
        self._default_country_by_job_id: dict[str, str | None] = {}

    @staticmethod
    def should_block_request(resource_type: str, url: str) -> bool:
        """Skip heavy assets, but never Cloudflare challenge resources: blocking
        them can leave the 'verify you are human' page unsolved."""
        if resource_type not in {"image", "font", "media"}:
            return False
        return not ("/cdn-cgi/" in url or "challenges.cloudflare.com" in url)

    async def new_context(self, browser) -> BrowserContext:
        context = await super().new_context(browser)

        async def block_heavy_assets(route) -> None:
            if self.should_block_request(
                route.request.resource_type, route.request.url
            ):
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", block_heavy_assets)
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
            selector = IncrementalUrlSelector(
                existing_job_ids or set(), known_pages_stop
            )
            incremental = existing_job_ids is not None
            selected: list[str] = []
            checkpoint = self._load_listing_checkpoint() if max_pages is None else {}
            checkpoint_jobs = checkpoint.setdefault("jobs", {})
            checkpoint_scopes = checkpoint.setdefault("scopes", {})

            for job_id, item in checkpoint_jobs.items():
                self._time_info_by_job_id[job_id] = item.get("time_info_raw")
                self._default_country_by_job_id[job_id] = item.get("default_country")
            restored = selector.select_page(
                [item["url"] for item in checkpoint_jobs.values()]
            )
            selected.extend(restored.new_urls)
            if checkpoint_jobs:
                print(
                    f"[indeed] Resume listing checkpoint: "
                    f"{len(checkpoint_jobs)} job IDs, {len(selected)} can crawl"
                )

            for (
                scope_name,
                base_url,
                query,
                location,
                default_country,
            ) in self.SEARCH_SCOPES:
                scope_state = checkpoint_scopes.setdefault(
                    scope_name,
                    {"last_page": 0, "complete": False, "job_ids": []},
                )
                if max_pages is None and scope_state.get("complete"):
                    print(f"[indeed:{scope_name}] Resume: scope da hoan tat")
                    continue
                listing = IndeedJobListPage(page, base_url, query, location)
                scope_seen_ids = set(scope_state.get("job_ids", []))
                page_num = (
                    int(scope_state.get("last_page", 0)) + 1 if max_pages is None else 1
                )
                while max_pages is None or page_num <= max_pages:
                    await listing.goto_page(page_num)
                    summaries = await listing.get_job_summaries()
                    if not summaries:
                        if page_num == 1:
                            raise CrawlCompletenessError(
                                f"Indeed scope {scope_name} khong co URL that"
                            )
                        print(
                            f"[indeed:{scope_name}] Het pagination tai trang {page_num}"
                        )
                        if max_pages is None:
                            scope_state["complete"] = True
                            self._save_listing_checkpoint(checkpoint)
                        break

                    page_ids = {item.job_id for item in summaries}
                    if page_ids <= scope_seen_ids:
                        print(
                            f"[indeed:{scope_name}] Stop tai trang {page_num}: "
                            "listing bat dau lap job IDs"
                        )
                        if max_pages is None:
                            scope_state["complete"] = True
                            self._save_listing_checkpoint(checkpoint)
                        break
                    scope_seen_ids.update(page_ids)
                    for summary in summaries:
                        self._time_info_by_job_id[summary.job_id] = (
                            summary.time_info_raw
                        )
                        self._default_country_by_job_id[summary.job_id] = (
                            default_country
                        )
                        if max_pages is None:
                            checkpoint_jobs[summary.job_id] = {
                                "url": summary.url,
                                "time_info_raw": summary.time_info_raw,
                                "default_country": default_country,
                            }
                    selection = selector.select_page([item.url for item in summaries])
                    selected.extend(selection.new_urls)
                    print(
                        f"[indeed:{scope_name}] Trang {page_num}: "
                        f"{len(summaries)} job that, moi {len(selection.new_urls)}, "
                        f"da co {selection.known_count}, tong moi {len(selected)} URL"
                    )
                    if incremental and selection.should_stop:
                        print(
                            f"[indeed:{scope_name}] Early-stop tai trang {page_num}: "
                            f"{known_pages_stop} trang lien tiep chi co job da biet"
                        )
                        if max_pages is None:
                            scope_state["complete"] = True
                            self._save_listing_checkpoint(checkpoint)
                        break
                    if not await listing.has_next_page():
                        print(
                            f"[indeed:{scope_name}] Da crawl het pagination: "
                            f"{page_num} trang, {len(scope_seen_ids)} job IDs"
                        )
                        if max_pages is None:
                            scope_state["complete"] = True
                            scope_state["last_page"] = page_num
                            scope_state["job_ids"] = sorted(scope_seen_ids)
                            self._save_listing_checkpoint(checkpoint)
                        break
                    if max_pages is None:
                        scope_state["last_page"] = page_num
                        scope_state["job_ids"] = sorted(scope_seen_ids)
                        self._save_listing_checkpoint(checkpoint)
                    page_num += 1
            return selected
        finally:
            await page.close()

    def _load_listing_checkpoint(self) -> dict:
        if not self.LISTING_CHECKPOINT.is_file():
            return {}
        try:
            payload = json.loads(self.LISTING_CHECKPOINT.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise CrawlCompletenessError(
                f"Indeed listing checkpoint bi hong: {self.LISTING_CHECKPOINT}"
            ) from exc
        return payload if isinstance(payload, dict) else {}

    def _save_listing_checkpoint(self, payload: dict) -> None:
        self.LISTING_CHECKPOINT.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.LISTING_CHECKPOINT.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.LISTING_CHECKPOINT)

    def _load_detail_checkpoint(
        self,
    ) -> tuple[dict[str, RawJobPosting], set[str]]:
        results: dict[str, RawJobPosting] = {}
        filtered: set[str] = set()
        if not self.DETAIL_CHECKPOINT.is_file():
            return results, filtered
        with self.DETAIL_CHECKPOINT.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                job_id = str(record.get("job_id") or "")
                if record.get("status") == "ok" and record.get("job"):
                    results[job_id] = RawJobPosting.model_validate(record["job"])
                elif record.get("status") == "filtered":
                    filtered.add(job_id)
        return results, filtered

    def _append_detail_checkpoint(self, record: dict) -> None:
        self.DETAIL_CHECKPOINT.parent.mkdir(parents=True, exist_ok=True)
        with self.DETAIL_CHECKPOINT.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()

    async def scrape_all(
        self,
        browser,
        max_pages: int | None = None,
        existing_job_ids: set[str] | None = None,
        known_pages_stop: int = 3,
    ) -> list[RawJobPosting]:
        if max_pages is not None:
            return await super().scrape_all(
                browser,
                max_pages=max_pages,
                existing_job_ids=existing_job_ids,
                known_pages_stop=known_pages_stop,
            )

        # crawl_runner reads these after scrape_all to record rejected/failed jobs.
        self.rejected_jobs: list[tuple[str, str, str]] = []
        self.failed_jobs: list[tuple[str, str, str]] = []
        consecutive_failures = 0
        context = await self.new_context(browser)
        try:
            job_urls = await self.get_job_urls(
                context,
                max_pages=None,
                existing_job_ids=existing_job_ids,
                known_pages_stop=known_pages_stop,
            )
            results_by_id, filtered_ids = self._load_detail_checkpoint()
            if results_by_id or filtered_ids:
                print(
                    f"[indeed] Resume detail checkpoint: {len(results_by_id)} OK, "
                    f"{len(filtered_ids)} non-IT"
                )

            total = len(job_urls)
            for index, url in enumerate(job_urls, start=1):
                job_id = job_id_from_url(url) or url
                if job_id in results_by_id:
                    continue
                if job_id in filtered_ids:
                    self.rejected_jobs.append(
                        (job_id, url, "non-IT (resumed from detail checkpoint)")
                    )
                    continue
                percent = index / total * 100 if total else 100
                print(
                    f"\r[indeed] Chi tiet: {index}/{total} ({percent:5.1f}%)",
                    end="",
                    flush=True,
                )
                try:
                    job = await self.scrape_job_detail(context, url)
                except JobFilteredOutError as exc:
                    consecutive_failures = 0  # page parsed fine, job is just non-IT
                    filtered_ids.add(job_id)
                    self.rejected_jobs.append((job_id, url, str(exc)))
                    self._append_detail_checkpoint(
                        {"job_id": job_id, "status": "filtered"}
                    )
                    print(f"\n[indeed] Bo job non-IT: {exc}")
                    continue
                except PermissionError:
                    # Cloudflare/WAF block: stop now, checkpoints keep progress.
                    print()
                    raise
                except Exception as exc:
                    # One bad job must not kill a 1000-job crawl. Record it so the
                    # runner can retry it next run (quarantine after MAX_ATTEMPTS).
                    consecutive_failures += 1
                    self.failed_jobs.append((job_id, url, str(exc)[:300]))
                    print(f"\n[indeed] Loi crawl {url}: {exc}")
                    if consecutive_failures >= self.MAX_CONSECUTIVE_DETAIL_FAILURES:
                        raise CrawlCompletenessError(
                            f"Indeed: {consecutive_failures} job detail lien tiep "
                            "bi loi; nghi bi chan hoac doi layout. Checkpoint da "
                            "giu cac job truoc, chay lai de resume."
                        ) from exc
                    continue

                consecutive_failures = 0
                results_by_id[job_id] = job
                self._append_detail_checkpoint(
                    {
                        "job_id": job_id,
                        "status": "ok",
                        "job": job.model_dump(mode="json"),
                    }
                )

            if total:
                print()
            results = [
                results_by_id[job_id]
                for url in job_urls
                if (job_id := job_id_from_url(url) or url) in results_by_id
            ]
            if job_urls and not results:
                raise CrawlCompletenessError(
                    f"Indeed: 0/{len(job_urls)} job detail thanh cong"
                )
            if self.failed_jobs:
                print(
                    f"[indeed] CANH BAO: {len(self.failed_jobs)}/{len(job_urls)} job "
                    "loi rieng le; se thu lai o lan sau (quarantine sau nhieu lan)"
                )
            print(
                f"[indeed] Hoan tat: {len(results)}/{len(job_urls)} job IT; "
                f"bo {len(filtered_ids)} job non-IT"
            )
            return results
        finally:
            await context.close()

    def clear_checkpoints(self) -> None:
        for path in (self.LISTING_CHECKPOINT, self.DETAIL_CHECKPOINT):
            path.unlink(missing_ok=True)

    async def scrape_job_detail(
        self, context: BrowserContext, url: str
    ) -> RawJobPosting:
        page = await context.new_page()
        try:
            detail = IndeedJobDetailPage(page)
            await detail.goto(url)
            title = clean_optional(await detail.get_title())
            company = clean_optional(await detail.get_company_name())
            description = await detail.get_description_raw()
            if not title or not company or not description:
                raise ValueError("Indeed detail thieu title/company/description")

            skills = extract_indeed_skills(description)
            is_it, reason = classify_indeed_it_job(title, description, skills)
            if not is_it:
                raise JobFilteredOutError(f"{title} ({reason})")

            job_id = job_id_from_url(url)
            if not job_id:
                raise ValueError(f"Khong doc duoc Indeed job id: {url}")
            time_info_raw = self._time_info_by_job_id.get(job_id)
            posted_date = parse_indeed_posted_date(time_info_raw)
            if posted_date is None:
                posted_date = datetime.now(UTC).date()
                time_info_raw = "scraped_at fallback: Indeed did not expose posted time"
                time_info_label = "deadline"
            else:
                time_info_label = "posted"
            location = extract_city(await detail.get_location_raw())
            country = infer_indeed_country(
                location, self._default_country_by_job_id.get(job_id)
            )
            return RawJobPosting(
                job_id_nk=job_id,
                source_name="indeed",
                scraped_at=datetime.now(UTC),
                job_title=title,
                company_name=company,
                experience=extract_experience(description),
                salary_text=clean_optional(await detail.get_salary_text())
                or "Negotiation",
                location=location,
                skills=skills,
                job_type=clean_optional(await detail.get_job_type()),
                job_description=short_description(description),
                company_size=None,
                industry="Information Technology",
                country=country,
                posted_date=posted_date,
                time_info_raw=clean_optional(time_info_raw),
                time_info_label=time_info_label,
            )
        finally:
            await page.close()
