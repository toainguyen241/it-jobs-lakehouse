"""Page Object for public TopCV job details."""

from __future__ import annotations

import json
from html.parser import HTMLParser

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from src.pages.base_page import BasePage


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


class TopCVJobDetailPage(BasePage):
    NAVIGATION_ATTEMPTS = 4

    async def goto(self, url: str) -> None:
        last_status = None
        for attempt in range(1, self.NAVIGATION_ATTEMPTS + 1):
            response = None
            navigation_error: PlaywrightError | None = None
            try:
                response = await self.page.goto(
                    url, wait_until="domcontentloaded", timeout=45_000
                )
            except PlaywrightError as exc:
                navigation_error = exc

            if navigation_error is not None:
                if attempt < self.NAVIGATION_ATTEMPTS:
                    delay_ms = attempt * 15_000
                    error_name = str(navigation_error).splitlines()[0]
                    print(
                        f"\n[topcv] Detail loi navigation (lan {attempt}/"
                        f"{self.NAVIGATION_ATTEMPTS}: {error_name}); "
                        f"retry sau {delay_ms // 1000}s"
                    )
                    await self.page.wait_for_timeout(delay_ms)
                    continue
                raise navigation_error

            status = response.status if response else None
            last_status = status
            if status == 429:
                if attempt < self.NAVIGATION_ATTEMPTS:
                    delay_ms = 300_000
                    print(
                        f"\n[topcv] Detail bi HTTP 429 (lan {attempt}/"
                        f"{self.NAVIGATION_ATTEMPTS}); backoff {delay_ms // 1000}s"
                    )
                    await self.page.wait_for_timeout(delay_ms)
                continue

            try:
                await self.page.wait_for_function(
                    """() => [...document.querySelectorAll('script[type="application/ld+json"]')]
                    .some(node => node.textContent.includes('"JobPosting"'))""",
                    timeout=15_000,
                )
                if await self._job_json_ld():
                    return
            except PlaywrightTimeoutError:
                pass
            if attempt < self.NAVIGATION_ATTEMPTS:
                print(
                    f"\n[topcv] Detail chua san sang (lan {attempt}/"
                    f"{self.NAVIGATION_ATTEMPTS}, status={status or 'no-response'}); retry"
                )
                await self.page.wait_for_timeout(attempt * 5_000)
        if last_status == 429:
            raise TimeoutError(
                f"TopCV detail bi HTTP 429 sau {self.NAVIGATION_ATTEMPTS} lan thu: {url}"
            )
        raise TimeoutError(f"TopCV detail khong co JobPosting JSON-LD: {url}")

    async def _job_json_ld(self) -> dict:
        scripts = await self.page.locator(
            "script[type='application/ld+json']"
        ).all_text_contents()
        for raw in scripts:
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            candidates = payload if isinstance(payload, list) else [payload]
            for candidate in candidates:
                if (
                    isinstance(candidate, dict)
                    and candidate.get("@type") == "JobPosting"
                ):
                    return candidate
        return {}

    async def get_title(self) -> str | None:
        value = (await self._job_json_ld()).get("title")
        return value if isinstance(value, str) else None

    async def get_company_name(self) -> str | None:
        company = (await self._job_json_ld()).get("hiringOrganization") or {}
        value = company.get("name") if isinstance(company, dict) else None
        return value if isinstance(value, str) else None

    async def get_salary_text(self) -> str | None:
        salary = (await self._job_json_ld()).get("baseSalary") or {}
        if not isinstance(salary, dict):
            return str(salary) if salary else None
        currency = str(salary.get("currency") or "").strip()
        value = salary.get("value") or {}
        if not isinstance(value, dict):
            return str(value) if value else None
        direct = value.get("value")
        if direct not in (None, ""):
            return f"{direct} {currency}".strip()
        minimum, maximum = value.get("minValue"), value.get("maxValue")
        unit = str(value.get("unitText") or "").strip()
        if minimum is None and maximum is None:
            return None
        if minimum is not None and maximum is not None:
            amount = f"{minimum} - {maximum}"
        else:
            amount = str(minimum if minimum is not None else maximum)
        return " ".join(part for part in (amount, currency, unit) if part)

    async def get_location_raw(self) -> str | None:
        raw = (await self._job_json_ld()).get("jobLocation") or []
        locations = raw if isinstance(raw, list) else [raw]
        values: list[str] = []
        for location in locations:
            address = location.get("address") if isinstance(location, dict) else None
            if not isinstance(address, dict):
                continue
            value = address.get("addressRegion") or address.get("addressLocality")
            if value and value not in values:
                values.append(str(value))
        return " - ".join(values) or None

    async def get_experience_raw(self) -> str | None:
        raw = (await self._job_json_ld()).get("experienceRequirements") or {}
        months = raw.get("monthsOfExperience") if isinstance(raw, dict) else None
        if months is None:
            return None
        try:
            months_int = int(months)
        except (TypeError, ValueError):
            return str(months)
        if months_int == 0:
            return "Không yêu cầu"
        if months_int % 12 == 0:
            return f"{months_int // 12} năm"
        return f"{months_int} tháng"

    async def get_required_skills(self) -> list[str]:
        raw = (await self._job_json_ld()).get("skills")
        if isinstance(raw, list):
            return [str(value) for value in raw if value]
        if isinstance(raw, str):
            return [value.strip() for value in raw.split(",") if value.strip()]
        return []

    async def get_company_size_raw(self) -> str | None:
        for label in ("Quy mô:", "Quy mô", "Company size"):
            value = await self.value_beside_label(label)
            if value:
                return value
        return None

    async def get_industry(self) -> str | None:
        value = (await self._job_json_ld()).get("industry")
        return value if isinstance(value, str) else None

    async def get_country(self) -> str | None:
        raw = (await self._job_json_ld()).get("jobLocation") or {}
        location = raw[0] if isinstance(raw, list) and raw else raw
        address = location.get("address") if isinstance(location, dict) else None
        value = address.get("addressCountry") if isinstance(address, dict) else None
        if value == "VN":
            return "Vietnam"
        return value if isinstance(value, str) else None

    async def get_posted_date(self) -> str | None:
        value = (await self._job_json_ld()).get("datePosted")
        return value if isinstance(value, str) else None

    async def get_time_info_raw(self) -> str | None:
        return await self.get_posted_date()

    async def get_description_raw(self) -> str | None:
        raw = (await self._job_json_ld()).get("description")
        if not isinstance(raw, str):
            return None
        parser = _TextExtractor()
        parser.feed(raw)
        return " ".join(parser.parts)

    async def get_job_type(self) -> str | None:
        value = (await self._job_json_ld()).get("employmentType")
        if isinstance(value, list):
            return ", ".join(str(item) for item in value)
        return value if isinstance(value, str) else None
