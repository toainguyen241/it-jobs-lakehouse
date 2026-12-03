"""Shared parsing and conservative IT filtering for public remote-job feeds."""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

from crawl.indeed_it_filter import extract_indeed_skills
from crawl.topdev_it_filter import IT_TITLE_PATTERN, NON_IT_TITLE_PATTERN


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


_REMOTE_IT_TITLE_PATTERN = re.compile(
    r"(?:\binformation technology\b|\btechnical support\b|\btech support\b|"
    r"\bit systems?\b|\bsystems? engineer\b|\bobservability\b|\bprivacy engineer\b|"
    r"\bsolutions? engineer\b|\bhelp desk\b|\bmsp\b|\bblockchain\b|"
    r"\bux designer\b|\bui designer\b|\bproduct designer\b|"
    r"\bweb designer\b|\banalytics engineer\b|\bengineering manager\b|"
    r"\bforward deployed engineer\b|\blocation services engineer\b|"
    r"\bsolutions? architect\b|\bai\b.*\barchitect\b|\bwordpress\b|\bwp dev\b|"
    r"\bcloud operations\b|\bsecurity compliance\b|\binternal audit it\b|"
    r"\bplatform (?:engineer|architect|developer|owner)\b|"
    r"\bsystems? programming\b|\bsecurity (?:analyst|architect|manager|specialist)\b|"
    r"\bcloud (?:engineer|architect|developer|administrator|specialist)\b)",
    re.IGNORECASE,
)

_REMOTE_IT_EXTRA_PATTERN = re.compile(
    r"(?:\bsystems? administrator\b|\bsysadmin\b|\bcloud\b.*\badministrator\b"
    r"|\bdevsecops\b|\bnoc engineer\b|\bqa automation\b"
    r"|\bdetection (?:and|&) response\b"
    r"|\b(?:application|platform|cloud|product|infrastructure) security\b"
    r"|\bsecurity (?:engineer|operations?|architect)\b"
    r"|\bprincipal engineer,? security\b"
    r"|\b(?:manager|director|head),? (?:of )?security\b"
    r"|\bit manager\b|\b(?:ml|machine learning) (?:inference )?engineer\b"
    r"|\bux engineer\b)",
    re.IGNORECASE,
)

_SALARY_PATTERN = re.compile(
    r"(?:\$\s*[0-9][0-9,.]*(?:\s*[kK])?"
    r"(?:\s*(?:-|\u2013|\u2014|to)\s*\$?\s*[0-9][0-9,.]*(?:\s*[kK])?)?"
    r"(?:\s*USD)?"
    r"(?:\s*(?:per|a|an|/)\s*(?:year|month|week|hour|yr|mo|wk|hr))?"
    r"|[0-9][0-9,.]*(?:\s*[kK])?\s*USD"
    r"(?:\s*(?:-|\u2013|\u2014|to)\s*[0-9][0-9,.]*(?:\s*[kK])?\s*USD)?"
    r"(?:\s*(?:per|a|an|/)\s*(?:year|month|week|hour|yr|mo|wk|hr))?)",
    re.IGNORECASE,
)


def html_to_text(value: object) -> str:
    parser = _TextExtractor()
    parser.feed(unescape(str(value or "")))
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def classify_remote_it_job(
    title: object, description: object
) -> tuple[bool, str, list[str]]:
    """Keep only roles whose title itself has a strong IT signal."""
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
    skills = extract_indeed_skills(f"{clean_title} {description or ''}")
    if IT_TITLE_PATTERN.search(clean_title) or _REMOTE_IT_TITLE_PATTERN.search(
        clean_title
    ):
        return True, "it_title", skills
    if NON_IT_TITLE_PATTERN.search(clean_title):
        return False, "non_it_title", skills
    if _REMOTE_IT_EXTRA_PATTERN.search(clean_title):
        return True, "it_title_extra", skills
    return False, "no_strong_it_title", skills


def extract_salary_text(value: object) -> str:
    """Return the most salary-like source expression, otherwise Negotiation."""
    text = html_to_text(value)
    candidates: list[tuple[int, re.Match[str], str]] = []
    for match in _SALARY_PATTERN.finditer(text):
        context = text[max(0, match.start() - 100) : match.end() + 100]
        score = 0
        if re.search(
            r"no (?:salary|compensation)|(?:salary|compensation) (?:is )?not disclosed",
            context,
            re.IGNORECASE,
        ):
            score -= 5
        if re.search(r"paid out|revenue|funding|raised", context, re.IGNORECASE):
            score -= 5
        if re.search(
            r"salary|compensation|pay\b|paying|rate\b", context, re.IGNORECASE
        ):
            score += 3
        if re.search(r"(?:-|\u2013|\u2014|\bto\b)", match.group(0)):
            score += 2
        if re.search(
            r"year|month|week|hour|/yr|/mo|/wk|/hr",
            match.group(0),
            re.IGNORECASE,
        ):
            score += 2
        candidates.append((score, match, context))
    if not candidates:
        return "Negotiation"
    score, match, context = max(candidates, key=lambda item: item[0])
    if score < 2:
        return "Negotiation"
    result = re.sub(r"\s+", " ", match.group(0)).strip().rstrip(".")
    if not re.search(r"year|month|week|hour|/yr|/mo|/wk|/hr", result, re.IGNORECASE):
        if re.search(r"annual|annually|yearly|per year", context, re.IGNORECASE):
            result += " a year"
        elif re.search(r"hourly|per hour", context, re.IGNORECASE):
            result += " an hour"
        elif re.search(r"weekly|per week", context, re.IGNORECASE):
            result += " a week"
        elif re.search(r"monthly|per month", context, re.IGNORECASE):
            result += " a month"
    return result


def normalize_remote_country(value: object) -> str:
    raw = re.sub(r"\s+", " ", str(value or "")).strip()
    if not raw or "," in raw or " and " in raw.casefold():
        return "Worldwide"
    cleaned = re.sub(r"^[^A-Za-z]+", "", raw).strip()
    aliases = {
        "United States of America": "United States",
        "Viet Nam": "Vietnam",
    }
    return aliases.get(cleaned, cleaned or "Worldwide")


def split_wwr_title(value: object) -> tuple[str | None, str]:
    raw = re.sub(r"\s+", " ", str(value or "")).strip()
    company, separator, title = raw.partition(":")
    if separator and company.strip() and title.strip():
        return company.strip(), title.strip()
    return None, raw


def remoteok_salary_text(salary_min: object, salary_max: object) -> str:
    try:
        minimum = int(float(salary_min or 0))  # type: ignore
        maximum = int(float(salary_max or 0))  # type: ignore
    except (TypeError, ValueError):
        return "Negotiation"
    if minimum > 0 and maximum > 0:
        return f"${minimum:,} - ${maximum:,} a year"
    if minimum > 0:
        return f"From ${minimum:,} a year"
    if maximum > 0:
        return f"Up to ${maximum:,} a year"
    return "Negotiation"
