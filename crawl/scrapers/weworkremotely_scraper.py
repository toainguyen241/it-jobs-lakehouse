"""Crawler for the public We Work Remotely."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

from playwright.async_api import BrowserContext

from crawl.remote_job_utils import (
    classify_remote_it_job,
    extract_salary_text,
    html_to_text,
    normalize_remote_country,
    split_wwr_title,
)
from src.schemas.raw_job import RawJobPosting
from src.scrapers.base import BaseScraper
from src.scrapers.errors import JobFilteredOutError
from src.scrapers.normalization import extract_experience, short_description


class WeWorkRemotelyScraper(BaseScraper):
    source_name = "weworkremotely"
    FEED_URLS = (
        "https://weworkremotely.com/remote-jobs.rss",
        "https://weworkremotely.com/categories/remote-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
    )

    def __init__(self) -> None:
        super().__init__()
        self._items: dict[str, dict[str, str]] = {}

    async def get_job_urls(
        self,
        context: BrowserContext,
        max_pages: int | None,
        existing_job_ids: set[str] | None = None,
        known_pages_stop: int = 3,
    ) -> list[str]:
        del max_pages, known_pages_stop
        urls: list[str] = []
        seen_urls: set[str] = set()
        for feed_url in self.FEED_URLS:
            response = await context.request.get(feed_url, timeout=120_000)
            if not response.ok:
                raise RuntimeError(f"WWR RSS HTTP {response.status}: {feed_url}")
            root = ET.fromstring(await response.body())
            for item in root.findall("./channel/item"):
                record = {child.tag.split("}")[-1]: child.text or "" for child in item}
                url = record.get("link") or record.get("guid")
                job_id = self.job_id_from_url(url)  # type: ignore
                if (
                    not url
                    or not job_id
                    or url in seen_urls
                    or job_id in (existing_job_ids or set())
                ):
                    continue
                seen_urls.add(url)
                self._items[url] = record
                urls.append(url)
        print(f"[weworkremotely] RSS combined: {len(urls)} unique job can kiem tra")
        return urls

    @staticmethod
    def job_id_from_url(url: str) -> str:
        return urlparse(url).path.rstrip("/").split("/")[-1]

    async def scrape_job_detail(
        self, context: BrowserContext, url: str
    ) -> RawJobPosting:
        del context
        item = self._items[url]
        company, title = split_wwr_title(item.get("title"))
        description = html_to_text(item.get("description"))
        is_it, reason, skills = classify_remote_it_job(title, description)
        if not is_it:
            raise JobFilteredOutError(f"{title} ({reason})")
        if not company:
            raise ValueError(
                f"WWR item thieu company trong title: {item.get('title')!r}"
            )

        posted_at = parsedate_to_datetime(item["pubDate"]).astimezone(UTC)
        country = normalize_remote_country(item.get("country"))
        location_parts = [
            value.strip()
            for value in (item.get("state", ""), item.get("region", ""))
            if value.strip()
        ]
        return RawJobPosting(
            job_id_nk=self.job_id_from_url(url),
            source_name=self.source_name,  # type: ignore
            scraped_at=datetime.now(UTC),
            job_title=title,
            company_name=company,
            experience=extract_experience(description),
            salary_text=extract_salary_text(item.get("description")),
            location=" - ".join(location_parts) or "Remote",
            skills=skills,
            job_type=(item.get("type") or "").strip() or None,
            job_description=short_description(description),
            company_size=None,
            industry="Information Technology",
            country=country,
            posted_date=posted_at.date(),
            time_info_raw=item.get("pubDate"),
            time_info_label="posted",
        )
