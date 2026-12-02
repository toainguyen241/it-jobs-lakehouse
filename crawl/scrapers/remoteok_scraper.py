"""Crawler for the public Remote OK JSON feed requested by the user."""

from __future__ import annotations

from datetime import UTC, datetime

from playwright.async_api import BrowserContext

from crawl.remote_job_utils import (
    classify_remote_it_job,
    html_to_text,
    remoteok_salary_text,
)
from src.schemas.raw_job import RawJobPosting
from src.scrapers.base import BaseScraper
from src.scrapers.errors import JobFilteredOutError
from src.scrapers.normalization import extract_experience, short_description


class RemoteOKScraper(BaseScraper):
    source_name = "remoteok"
    FEED_URL = "https://remoteok.com/remote-recruiter-jobs.json"

    def __init__(self) -> None:
        super().__init__()
        self._items: dict[str, dict] = {}

    async def get_job_urls(
        self,
        context: BrowserContext,
        max_pages: int | None,
        existing_job_ids: set[str] | None = None,
        known_pages_stop: int = 3,
    ) -> list[str]:
        del max_pages, known_pages_stop
        response = await context.request.get(
            self.FEED_URL,
            headers={"Accept": "application/json"},
            timeout=120_000,
        )
        if not response.ok:
            raise RuntimeError(f"Remote OK JSON HTTP {response.status}")
        payload = await response.json()
        urls: list[str] = []
        for item in payload[1:]:
            job_id = str(item.get("id") or "").strip()
            url = str(item.get("url") or item.get("apply_url") or "").strip()
            if not job_id or not url or job_id in (existing_job_ids or set()):
                continue
            self._items[url] = item
            urls.append(url)
        print(f"[remoteok] JSON: {len(urls)} job moi can kiem tra")
        return urls

    async def scrape_job_detail(
        self, context: BrowserContext, url: str
    ) -> RawJobPosting:
        del context
        item = self._items[url]
        title = str(item.get("position") or "").strip()
        company = str(item.get("company") or "").strip()
        description = html_to_text(item.get("description"))
        if not title or not company or not description:
            raise ValueError("Remote OK item thieu title/company/description")
        is_it, reason, skills = classify_remote_it_job(title, description)
        if not is_it:
            raise JobFilteredOutError(f"{title} ({reason})")

        posted_at = datetime.fromisoformat(str(item["date"]))
        tags = [str(tag).strip() for tag in item.get("tags") or []]
        job_type = next(
            (
                tag
                for tag in tags
                if tag.casefold() in {"full time", "part time", "contract"}
            ),
            None,
        )
        return RawJobPosting(
            job_id_nk=str(item["id"]),
            source_name=self.source_name,  # type: ignore
            scraped_at=datetime.now(UTC),
            job_title=title,
            company_name=company,
            experience=extract_experience(description),
            salary_text=remoteok_salary_text(
                item.get("salary_min"), item.get("salary_max")
            ),
            location=str(item.get("location") or "Remote").strip(),
            skills=skills,
            job_type=job_type,
            job_description=short_description(description),
            company_size=None,
            industry="Information Technology",
            country="Worldwide",
            posted_date=posted_at.date(),
            time_info_raw=str(item.get("date")),
            time_info_label="posted",
        )
