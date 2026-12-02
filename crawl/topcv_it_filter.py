from __future__ import annotations

import re

NON_IT_TITLE_PATTERN = re.compile(
    r"(graphic\s*designer|video\s*editor|thiết kế đồ họa|thiết kế 2d|thiết kế 3d|"
    r"\bsales\b|\btelesales\b|kinh doanh|chăm sóc khách hàng|customer service|"
    r"account manager|business development|\bmarketing\b|"
    r"\bcontent\s*(?:creator|writer|editor|marketing|executive|specialist)\b|"
    r"vận hành máy (?:tiện|phay|cnc)|cơ khí|kế toán|nhân sự|tuyển dụng|"
    r"gán nhãn dữ liệu|dán nhãn dữ liệu|thu thập dữ liệu|data labeling|data annotation)",
    re.IGNORECASE,
)

IT_TITLE_PATTERN = re.compile(
    r"(\bit\b|cntt|công nghệ thông tin|software|developer|programmer|lập trình|"
    r"front[ -]?end|back[ -]?end|full[ -]?stack|web developer|mobile|android|ios|"
    r"devops|\bsre\b|cloud|database|\bdba\b|data (?:engineer|analyst|scientist|"
    r"architect|analytics)|machine learning|ai (?:engineer|developer|researcher)|"
    r"computer vision|cyber|an toàn thông tin|an ninh mạng|security|network|"
    r"quản trị (?:hệ thống|mạng)|system (?:engineer|administrator)|infrastructure|"
    r"solution architect|qa engineer|software testing|tester|business analyst|"
    r"product owner|scrum master|ui[ /-]?ux|game developer|embedded|firmware|"
    r"helpdesk|service desk|erp|crm|fintech|automation software|iot)",
    re.IGNORECASE,
)

IT_CONTEXT_PATTERN = re.compile(
    r"(it phần mềm|công nghệ thông tin|computer science|software|information technology|"
    r"python|java|javascript|typescript|react|angular|vue|node(?:js)?|\.net|php|"
    r"golang|sql|database|aws|azure|gcp|docker|kubernetes|linux|api|microservice|"
    r"machine learning|artificial intelligence|cyber security|network security|"
    r"embedded|firmware|cloud computing|data engineering)",
    re.IGNORECASE,
)


def classify_topcv_it_job(
    job_title: object,
    industry: object = None,
    skills: object = None,
) -> tuple[bool, str]:
    """Return whether a TopCV job belongs to the project's IT scope."""
    title = str(job_title or "").strip()
    context = " ".join(
        value for value in (str(industry or ""), str(skills or "")) if value
    )

    if NON_IT_TITLE_PATTERN.search(title):
        return False, "non_it_title"
    if IT_TITLE_PATTERN.search(title):
        return True, "it_title"
    if IT_CONTEXT_PATTERN.search(context):
        return True, "it_context"
    return False, "no_it_signal"


def has_obvious_non_it_title(job_title: object) -> bool:
    """Return True if the job title is clearly non-IT, False otherwise."""
    return bool(NON_IT_TITLE_PATTERN.search(str(job_title or "").strip()))
