from __future__ import annotations

import re

from playwright.async_api import Error as PlaywrightError

from crawl.pages.indeed_job_list_page import BLOCK_MARKERS
from src.pages.base_page import BasePage

_REGION_JS = """(root) => {
  const clean = s => (s || '').replace(/\\s+/g, ' ').trim();
  const skip = new Set(['STYLE', 'SCRIPT', 'NOSCRIPT', 'svg', 'SVG', 'path', 'PATH']);
  const leaves = [];
  for (const el of [root, ...root.querySelectorAll('*')]) {
    if (skip.has(el.tagName)) continue;
    const text = clean(el.innerText);
    if (!text) continue;
    if ([...el.children].some(c => !skip.has(c.tagName) && clean(c.innerText))) continue;
    leaves.push(text);
  }
  const links = [...root.querySelectorAll("a[href*='/cmp/']")]
      .map(a => clean(a.innerText)).filter(Boolean);
  return { whole: clean(root.innerText), leaves, links };
}"""

_RATING = re.compile(
    r"^\d(?:[.,]\d)?(?:\s*(?:/\s*5|out of 5.*|sao|★.*))?$", re.IGNORECASE
)
_SEPARATOR = re.compile(r"^[\W_]+$")
_MONEY = re.compile(
    r"\d.*(?:vn[dđ]|₫|usd|\$|triệu|million|thousand)"
    r"|(?:vn[dđ]|₫|usd|\$).*\d",
    re.IGNORECASE,
)
_JOB_TYPE = re.compile(
    r"^(?:toàn thời gian|bán thời gian|hợp đồng|thực tập|tạm thời|full[- ]?time"
    r"|part[- ]?time|contract|internship|temporary|permanent|freelance)\b",
    re.IGNORECASE,
)
_SUMMARY_HEADING = re.compile(r"^(?:job details|chi tiết công việc)$", re.IGNORECASE)
_LEADING_NOISE = re.compile(
    r"^[\s·•|\-–,]*(?:\d(?:[.,]\d)?(?=[\s·•|\-–,]))?[\s·•|\-–,]*"
)
_TRAILING_RATING = re.compile(r"\s*[·•|]\s*\d(?:[.,]\d)?\s*$")


def _strip_noise(text: str) -> str:
    text = _LEADING_NOISE.sub("", text or "")
    text = _TRAILING_RATING.sub("", text)
    return text.strip(" ·•|-–,")


class IndeedJobDetailPage(BasePage):
    NAVIGATION_ATTEMPTS = 3
    REQUEST_DELAY_MS = 1_500
    READY_TIMEOUT_MS = 20_000
    # Pages that ask the visitor to prove they are human. These can resolve by themselves or when the person clicks in the headed Chrome window,
    # so wait for them instead of aborting at once.
    CHALLENGE_MARKERS = ("verify you are human", "additional verification required")
    CHALLENGE_WAIT_MS = 120_000
    CHALLENGE_POLL_MS = 2_000

    TITLE_SELECTOR = "[data-testid='jobsearch-JobInfoHeader-title']"
    DESCRIPTION_SELECTOR = "#jobDescriptionText"

    PANE = "[data-testid='viewjob-main-content']"
    PANE_TITLE = f"{PANE} [data-testid='vj-job-title']"
    PANE_CONTENT = f"{PANE} [data-testid='viewjob-job-content']"
    PANE_HEADING = f"{PANE} [data-testid='vj-job-description-heading']"
    PANE_META = f"{PANE} [data-testid='company-info-metadata']"
    PANE_SUMMARY = f"{PANE} [data-testid='structured-job-summary']"
    READY_SELECTOR = f"{TITLE_SELECTOR}, {PANE_TITLE}"

    def __init__(self, page):
        super().__init__(page)
        self.layout: str | None = None
        self._cache: dict = {}

    async def _detect_layout(self) -> str | None:
        if (
            await self.page.locator(self.TITLE_SELECTOR).count()
            and await self.page.locator(self.DESCRIPTION_SELECTOR).count()
        ):
            return "classic"
        if (
            await self.page.locator(self.PANE_TITLE).count()
            and await self.page.locator(self.PANE_CONTENT).count()
        ):
            return "pane"
        return None

    async def _body_text(self, previous: str = "") -> str:
        try:
            return (await self.page.locator("body").inner_text()).lower()
        except PlaywrightError:  # page is navigating (challenge just resolved)
            return previous

    async def _wait_out_challenge(self, body: str) -> str:
        print(
            "\n[indeed] Cloudflare challenge o trang chi tiet; cho toi "
            f"{self.CHALLENGE_WAIT_MS // 1000}s (neu thay o 'Verify you are human' "
            "trong cua so Chrome, hay bam xac nhan)"
        )
        waited = 0
        while waited < self.CHALLENGE_WAIT_MS and any(
            marker in body for marker in self.CHALLENGE_MARKERS
        ):
            await self.page.wait_for_timeout(self.CHALLENGE_POLL_MS)
            waited += self.CHALLENGE_POLL_MS
            body = await self._body_text(body)
        return body

    async def goto(self, url: str) -> None:
        self.layout = None
        self._cache = {}
        body = ""
        last_status = None
        for attempt in range(1, self.NAVIGATION_ATTEMPTS + 1):
            response = None
            try:
                response = await self.page.goto(
                    url, wait_until="domcontentloaded", timeout=60_000
                )
                # Cloudflare may serve a challenge first; wait for the real page instead of sleeping a fixed time.
                await self.page.wait_for_selector(
                    self.READY_SELECTOR, timeout=self.READY_TIMEOUT_MS
                )
                await self.page.wait_for_timeout(500)
            except PlaywrightError:
                pass

            body = await self._body_text(body)
            if any(marker in body for marker in self.CHALLENGE_MARKERS):
                body = await self._wait_out_challenge(body)
                try:
                    await self.page.wait_for_selector(
                        self.READY_SELECTOR, timeout=self.READY_TIMEOUT_MS
                    )
                except PlaywrightError:
                    pass
                body = await self._body_text(body)
            if any(marker in body for marker in BLOCK_MARKERS):
                raise PermissionError(
                    "Indeed Cloudflare/WAF tai detail; checkpoint da giu job truoc, "
                    "hay resume bang browser moi"
                )
            layout = await self._detect_layout()
            if layout:
                self.layout = layout
                await self.page.wait_for_timeout(self.REQUEST_DELAY_MS)
                return
            status = response.status if response else "no-response"
            last_status = status
            if attempt < self.NAVIGATION_ATTEMPTS:
                print(
                    f"\n[indeed] Detail chua san sang "
                    f"(lan {attempt}/{self.NAVIGATION_ATTEMPTS}, status={status}); retry"
                )
                await self.page.wait_for_timeout(attempt * 3_000)
        # Put the evidence in the error so the log alone shows why (expired job,
        # interstitial, layout change) without reproducing it by hand.
        snippet = re.sub(r"\s+", " ", body)[:200]
        raise TimeoutError(
            f"Indeed detail thieu title/description: {url} "
            f"| status={last_status} | final_url={self.page.url} "
            f"| body[:200]={snippet!r}"
        )

    # ------------------------------------------------------------------ helpers
    async def _region(self, selector: str) -> dict | None:
        loc = self.page.locator(selector)
        if not await loc.count():
            return None
        return await loc.first.evaluate(_REGION_JS)

    async def _summary_parts(self) -> dict:
        """Salary, job type and location from `structured-job-summary`."""
        if "summary" in self._cache:
            return self._cache["summary"]
        parts: dict = {"salary": None, "job_type": None, "location": None}
        region = await self._region(self.PANE_SUMMARY)
        if region:
            types: list[str] = []
            others: list[str] = []
            for text in region["leaves"]:
                if _SUMMARY_HEADING.match(text):
                    continue
                if _MONEY.search(text):
                    parts["salary"] = parts["salary"] or text
                elif _JOB_TYPE.match(text):
                    types.append(text)
                else:
                    others.append(text)
            parts["job_type"] = ", ".join(types) or None
            parts["location"] = others[-1] if others else None
        self._cache["summary"] = parts
        return parts

    async def _company_and_location(self) -> tuple[str | None, str | None]:
        """Split `company-info-metadata`; fail closed (company None) if unsure."""
        if "company_location" in self._cache:
            return self._cache["company_location"]
        company: str | None = None
        location: str | None = None
        meta = await self._region(self.PANE_META)
        if meta:
            leaves = [
                t
                for t in meta["leaves"]
                if not _RATING.match(t) and not _SEPARATOR.match(t)
            ]
            links = [t for t in meta["links"] if not _RATING.match(t)]
            if len(leaves) >= 2:  # A: separate elements
                company, location = leaves[0], leaves[-1]
            elif links:  # B: company link, location is the remainder
                company = links[0]
                location = _strip_noise(meta["whole"].replace(company, "", 1)) or None
            else:  # C: single block; use the summary location as the suffix
                known = (await self._summary_parts())["location"]
                whole = meta["whole"]
                if known and whole.endswith(known) and len(whole) > len(known):
                    company = _strip_noise(whole[: -len(known)])
                    location = known
        if not company or company == location:
            company = None
        self._cache["company_location"] = (company, location)
        return company, location

    # ------------------------------------------------------------------ getters
    async def get_title(self) -> str | None:
        selector = self.PANE_TITLE if self.layout == "pane" else self.TITLE_SELECTOR
        value = await self.safe_text(selector)
        return (
            re.sub(r"\s*-\s*job post\s*$", "", value or "", flags=re.IGNORECASE) or None
        )

    async def get_company_name(self) -> str | None:
        if self.layout == "pane":
            return (await self._company_and_location())[0]
        return await self.safe_text("[data-testid='inlineHeader-companyName']")

    async def get_location_raw(self) -> str | None:
        if self.layout == "pane":
            return (await self._company_and_location())[1]
        return await self.safe_text("[data-testid='inlineHeader-companyLocation']")

    async def get_salary_text(self) -> str | None:
        if self.layout == "pane":
            return (await self._summary_parts())["salary"]
        value = await self.safe_text("#salaryInfoAndJobType")
        if not value:
            return None
        if re.search(r"\d|vnd|usd|triệu|thousand|million", value, re.IGNORECASE):
            return value
        return None

    async def get_job_type(self) -> str | None:
        if self.layout == "pane":
            return (await self._summary_parts())["job_type"]
        value = await self.safe_text("[data-testid='vjJobDetails-test']")
        if not value:
            return None
        lines = [line.strip() for line in value.splitlines() if line.strip()]
        for index, line in enumerate(lines[:-1]):
            if line.casefold() in {"job type", "loại việc làm"}:
                return lines[index + 1]
        return None

    async def get_description_raw(self) -> str | None:
        if self.layout != "pane":
            return await self.safe_text(self.DESCRIPTION_SELECTOR)
        content = await self.safe_text(self.PANE_CONTENT)
        if not content:
            return None
        heading = await self.safe_text(self.PANE_HEADING)
        if heading and heading in content:
            content = content.split(heading, 1)[1]
        return content.strip() or None
