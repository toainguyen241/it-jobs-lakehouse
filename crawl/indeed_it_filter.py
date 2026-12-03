from __future__ import annotations

import re

from crawl.topdev_it_filter import (
    IT_TITLE_PATTERN,
    NON_IT_TITLE_PATTERN,
    TECH_SKILL_PATTERN,
)

_CANONICAL_SKILLS = {
    "nodejs": "Node.js",
    "reactjs": "React",
    "vuejs": "Vue.js",
    "golang": "Go",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "power bi": "Power BI",
    "gcp": "GCP",
    "aws": "AWS",
    "sql": "SQL",
    "linux": "Linux",
    "git": "Git",
    "dbt": "dbt",
    "iot": "IoT",
}

_INDEED_IT_TITLE_PATTERN = re.compile(
    r"(?:\bit\b|\bcntt\b|công nghệ thông tin|information technology"
    # Clear IT-operations / testing roles that the shared (legacy) pattern misses.
    r"|help[ -]?desk|service desk|desktop support|computer (?:user )?support"
    r"|application support|production support|systems? (?:\([a-z ]+\)\s*)?(?:administrator|admin|engineer|analyst)"
    r"|network (?:administrator|admin|engineer|operations)|\bnoc\b"
    r"|network (?:and|&) infrastructure|infrastructure architect"
    r"|cloud (?:operations?|engineer|architect|administrator)"
    r"|tech(?:nical)? support\b.*\bcloud|network security|servicenow"
    r"|solutions? architect|\b(?:ai|ml) research engineer|\btech lead\b"
    r"|(?:fresher|junior|senior) tester|tester (?:leader|lead)"
    r"|tester \([^)]*platform\)"
    r"|penetration test(?:er|ing)|(?:mobile|web|game|software|qa|manual|automation)"
    r"(?:[ /]+(?:app|web))*[ /]*tester|kỹ thuật viên máy tính|kỹ thuật viên may tinh)",
    re.IGNORECASE,
)

_INDEED_ICT_TITLE_PATTERN = re.compile(r"(?:\bict\b|\bitsm\b)", re.IGNORECASE)
_INDEED_EDUCATION_PATTERN = re.compile(
    r"(?:academic|teacher|lecturer|tutor|programmes?|giáo viên|giảng viên)",
    re.IGNORECASE,
)

_INDEED_AMBIGUOUS_TITLE_PATTERN = re.compile(
    r"(?:technical support|tech support|support (?:specialist|engineer|analyst|technician)"
    r"|\btester\b|web designer)",
    re.IGNORECASE,
)

_INDEED_PHYSICAL_CONTEXT_PATTERN = re.compile(
    r"(?:tòa nhà|building|hvac|brewery|boiler|controls engineer|điện|electrical|machin)",
    re.IGNORECASE,
)


def extract_indeed_skills(description: object) -> list[str]:
    """Extract only explicit technical skills from the full description."""
    text = str(description or "")
    result: list[str] = []
    seen: set[str] = set()
    for match in TECH_SKILL_PATTERN.finditer(text):
        raw = re.sub(r"\s+", " ", match.group(0)).strip()
        key = raw.lower()
        value = _CANONICAL_SKILLS.get(key, raw)
        dedup_key = value.casefold()
        if dedup_key not in seen:
            seen.add(dedup_key)
            result.append(value)
    return result


def classify_indeed_it_job(
    job_title: object,
    description: object,
    skills: list[str] | None = None,
) -> tuple[bool, str]:
    """Keep clear IT roles; require two technical signals for ambiguous titles."""
    title = re.sub(r"\s+", " ", str(job_title or "")).strip()
    extracted = skills if skills is not None else extract_indeed_skills(description)

    if IT_TITLE_PATTERN.search(title) or _INDEED_IT_TITLE_PATTERN.search(title):
        return True, "it_title"
    if _INDEED_ICT_TITLE_PATTERN.search(title) and not _INDEED_EDUCATION_PATTERN.search(
        title
    ):
        return True, "ict_title"
    if NON_IT_TITLE_PATTERN.search(title):
        return False, "non_it_title"
    distinct_skills = {skill.casefold() for skill in extracted}
    if (
        _INDEED_AMBIGUOUS_TITLE_PATTERN.search(title)
        and not _INDEED_PHYSICAL_CONTEXT_PATTERN.search(title)
        and distinct_skills
    ):
        return True, "ambiguous_title_with_technical_skill"
    if len(distinct_skills) >= 2:
        return True, "multiple_technical_skills"
    return False, "no_strong_it_signal"
