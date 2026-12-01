"""Page Object for TopDev/Saramin details page."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError

from src.pages.base_page import BasePage


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


class TopDevJobDetailPage(BasePage):
    NAVIGATION_ATTEMPTS = 4

    async def goto(self, url: str) -> None:
        last_error: PlaywrightError | None = None
        for attempt in range(1, self.NAVIGATION_ATTEMPTS + 1):
            try:
                await self.page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                await self.page.wait_for_function(
                    """() => [...document.querySelectorAll('script[type="application/ld+json"]')]
                        .some(node => node.textContent.includes('"JobPosting"'))""",
                    timeout=15_000,
                )
                return
            except PlaywrightError as exc:
                last_error = exc
                if attempt < self.NAVIGATION_ATTEMPTS:
                    delay_ms = attempt * 10_000
                    print(
                        f"\n[topdev] Detail chua san sang "
                        f"(lan {attempt}/{self.NAVIGATION_ATTEMPTS}); "
                        f"retry sau {delay_ms // 1000}s"
                    )
                    await self.page.wait_for_timeout(delay_ms)
        if last_error is not None:
            raise last_error
        raise TimeoutError(f"TopDev detail khong tai duoc: {url}")

    async def _header_lines(self) -> list[str]:
        path = urlsplit(self.page.url).path
        title_link = self.page.locator(f"a[href='{path}']").first
        text = await self.locator_text(title_link.locator("xpath=parent::*"))
        return [line.strip() for line in (text or "").splitlines() if line.strip()]

    async def _job_json_ld(self) -> dict:
        scripts = await self.page.locator(
            "script[type='application/ld+json']"
        ).all_text_contents()
        for raw in scripts:
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and payload.get("@type") == "JobPosting":
                return payload
        return {}

    async def _flight_text(self) -> str:
        scripts = await self.page.locator("script").all_text_contents()
        return "\n".join(text for text in scripts if "jobData" in text)

    async def _flight_field(self, field: str) -> str | None:
        text = await self._flight_text()
        for pattern in (
            rf'\\"{re.escape(field)}\\":\\"(.*?)\\",\\"',
            rf'"{re.escape(field)}":"(.*?)","',
        ):
            for match in re.finditer(pattern, text):
                value = match.group(1)
                if not value.startswith("$"):
                    try:
                        return json.loads(f'"{value}"')
                    except json.JSONDecodeError:
                        return value
        return None

    async def _flight_array(self, field: str) -> list[str]:
        text = await self._flight_text()
        for pattern in (
            rf'\\"{re.escape(field)}\\":\[(.*?)\]',
            rf'"{re.escape(field)}":\[(.*?)\]',
        ):
            for match in re.finditer(pattern, text):
                values = re.findall(r'\\?"((?:\\.|[^"\\])*)\\?"', match.group(1))
                if values and not values[0].startswith("$"):
                    return [json.loads(f'"{value}"') for value in values]
        return []

    async def get_title(self) -> str | None:
        data = await self._job_json_ld()
        return data.get("title") or ((await self._header_lines()) or [None])[0]

    async def get_company_name(self) -> str | None:
        data = await self._job_json_ld()
        company = data.get("hiringOrganization") or {}
        return company.get("name") or await self.safe_text(
            "a[href^='/companies/'] span"
        )

    async def get_salary_text(self) -> str | None:
        salary = (await self._job_json_ld()).get("baseSalary") or {}
        currency = salary.get("currency") or ""
        value = salary.get("value") or {}
        if not isinstance(value, dict):
            return str(value) if value else None
        direct = value.get("value")
        if direct not in (None, ""):
            return str(direct)
        minimum = value.get("minValue")
        maximum = value.get("maxValue")
        if minimum is None and maximum is None:
            return None

        def display(number) -> str:
            try:
                return f"{int(float(number)):,}".replace(",", ".")
            except (TypeError, ValueError):
                return str(number)

        if minimum is not None and maximum is not None:
            return f"{display(minimum)} {currency} to {display(maximum)} {currency}"
        amount = minimum if minimum is not None else maximum
        return f"{display(amount)} {currency}".strip()

    async def get_location_raw(self) -> str | None:
        location = (await self._job_json_ld()).get("jobLocation") or {}
        if isinstance(location, list):
            locations = location
        else:
            locations = [location]
        values: list[str] = []
        for item in locations:
            address = item.get("address") if isinstance(item, dict) else None
            if not isinstance(address, dict):
                continue
            value = address.get("addressLocality") or address.get("addressRegion")
            if value and value not in values:
                values.append(value)
        return " - ".join(values) or None

    async def get_experience_raw(self) -> str | None:
        return await self._flight_field("experiences_str")

    async def get_required_skills(self) -> list[str]:
        skills = await self._flight_array("skills_arr")
        if skills:
            return skills
        raw = (await self._job_json_ld()).get("skills")
        return [raw] if isinstance(raw, str) and raw.strip() else []

    async def get_company_size_raw(self) -> str | None:
        return await self.value_beside_label("Size") or await self._flight_field(
            "company_size"
        )

    async def get_industry(self) -> str | None:
        value = (await self._job_json_ld()).get("industry")
        return value if isinstance(value, str) else None

    async def get_country(self) -> str | None:
        location = (await self._job_json_ld()).get("jobLocation") or {}
        if isinstance(location, list):
            location = location[0] if location else {}
        address = location.get("address") if isinstance(location, dict) else None
        if not isinstance(address, dict):
            return None
        value = address.get("addressCountry")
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
        return await self._flight_field("contract_types_str")
