from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_NON_IT_KEYWORDS = (
    r"\b(?:sales|kinh doanh|marketing|ke toan|kiem toan|hanh chinh|nhan su|hr|tele sales"
    r"|tu van bao hiem|recruiter|recruitment|tuyen dung|talent acquisition|thong dich|interpreter"
    r"|bao hiem|tin dung|giao dich vien|cua hang|khach hang (?:ca nhan|doanh nghiep))\b"
)
_EXCEPTION_WORDS = r"\b(?:manager|lead|director|head|po|pm)\b"
_IT_GATE = (
    r"\b(?:ai|data|tech|developer|backend|frontend|front-end|back-end"
    r"|full[ -]?stack|devops|tester|cntt|it|dba|po|pm|itsm|scrum|agile"
    r"|ui|ux|kiem thu|phan mem|lap trinh|cong nghe thong tin|an ninh thong tin|an toan thong tin"
    r"|chuyen doi so|software|computer|phan tich (?:du lieu|nghiep vu|he thong)"
    r"|product owner|business analyst|sap|plm"
    r"|phat trien ung dung|khai thac ung dung|ky su du lieu|quan tri mang"
    r"|quan tri he thong|quan tri du lieu|quality assurance|architect|brse|bse|game (?:designer|artist)|3d artist)\b"
)
_TECH_SKILL = (
    r"(?<!\w)(?:python|java|javascript|typescript|c\+\+|c#|\.net|php|golang|ruby|kotlin|swift"
    r"|react(?:js)?|angular|vue(?:js)?|node(?:js)?|django|flask|fastapi|spring boot"
    r"|laravel|sql|mysql|postgresql|oracle|mongodb|redis|snowflake|spark|hadoop|kafka"
    r"|airflow|dbt|aws|azure|gcp|docker|kubernetes|linux|git|ci/cd|rest api"
    r"|microservices?|machine learning|deep learning|tensorflow|pytorch|selenium"
    r"|appium|unity(?:3d)?|unreal engine|embedded|firmware|iot|power bi|tableau"
    r"|database|data (?:engineer|analyst|warehouse)|brse|bse)\b"
)

_BA_RE = re.compile(r"(?<![\w])BA(?![\w])")
_QA_RE = re.compile(r"\b(?:qa|qc)\b")
_QA_IT_CONTEXT = (
    r"\b(?:software|mobile|game|web|app|automation|tester|testing|manual|sdet|api"
    r"|engineer|developer)\b"
)
_QA_IT_CONTEXT_RE = re.compile(_QA_IT_CONTEXT)

_NON_IT_RE = re.compile(_NON_IT_KEYWORDS)
_EXCEPTION_RE = re.compile(_EXCEPTION_WORDS)
_GATE_RE = re.compile(_IT_GATE)
_TECH_RE = re.compile(_TECH_SKILL, re.IGNORECASE)
_WEAK_GATE_RE = re.compile(
    r"\b(?:engineers?|he thong|giai phap|phan tich|an ninh|quan ly du an"
    r"|project manager|product manager|development)\b"
)


def fold_title(value: object) -> str:
    """Lower-case, strip Vietnamese diacritics, collapse spaces."""
    text = (
        str(value or "").replace("\u0111", "d").replace("\u0110", "D").replace("_", " ")
    )
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _skills_text(skills: object) -> str:
    if not skills:
        return ""
    if isinstance(skills, str):
        return skills
    if isinstance(skills, Iterable):
        return " ".join(str(item) for item in skills)
    return str(skills)


def classify_topdev_it_job(
    job_title: object, skills: object = None
) -> tuple[bool, str]:
    """Return (is_it, rule)."""
    title = fold_title(job_title)
    has_ba = bool(_BA_RE.search(str(job_title or "").replace("_", " ")))

    if _NON_IT_RE.search(title) and not (_EXCEPTION_RE.search(title) or has_ba):
        return False, "non_it_keyword"
    if has_ba or _GATE_RE.search(title):
        return True, "it_gate"
    if _QA_RE.search(title) and _QA_IT_CONTEXT_RE.search(title):
        return True, "qa_with_it_context"
    if _TECH_RE.search(_skills_text(skills)):
        return True, "tech_skill_rescue"
    if _WEAK_GATE_RE.search(title):
        return False, "weak_gate_without_tech_skill"
    return False, "non_it_or_unknown"


# --------------------------------------------------------------------------
# LEGACY EXPORTS - do not remove.
# --------------------------------------------------------------------------
IT_TITLE_PATTERN = re.compile(
    r"("
    r"\bsap\b|\berp\b|mainframe|ibm z|infrastructure engineer|"
    r"quality assurance|manual tester|\bit staff\b|\bcntt\b|"
    r"phân tích nghiệp vụ|tư vấn thiết kế giải pháp|"
    r"quản trị hệ thống|quản trị mạng|hạ tầng công nghệ|"
    r"kiểm thử phần mềm|chất lượng phần mềm|"
    r"(?:java|python|golang|ruby|php|node\.?js|react|angular|\.net|c\+\+|c#|kotlin|swift|scala|rust)"
    r"\s+(?:software\s+)?(?:engineer|developer|programmer)|"
    r"software|developer|programmer|front[ -]?end|back[ -]?end|full[ -]?stack|"
    r"web developer|mobile developer|android|ios developer|devops|site reliability|\bsre\b|"
    r"data (engineer|analyst|scientist|architect|quality|governance)|database|\bdba\b|"
    r"machine learning|deep learning|ai (engineer|developer|researcher|specialist)|"
    r"computer vision|\bnlp\b|cyber|information security|security engineer|"
    r"network (engineer|administrator|admin)|system (engineer|administrator|admin)|"
    r"solution architect|cloud (engineer|architect)|qa engineer|software tester|"
    r"automation tester|business analyst|product owner|scrum master|ui[ /-]?ux|ux[ /-]?ui|"
    r"game developer|unity developer|embedded|firmware|\bbrse\b|\bcomtor\b|"
    r"delivery manager|\bit (engineer|specialist|support|helpdesk|administrator|admin|"
    r"operations|infrastructure|project manager|risk)|helpdesk|service desk|"
    r"lập trình|phần mềm|công nghệ thông tin|trí tuệ nhân tạo|học máy|"
    r"an ninh mạng|bảo mật|quản trị mạng|quản trị hệ thống|kiểm thử|kỹ sư cầu nối|"
    r"phân tích nghiệp vụ|kiến trúc sư giải pháp|phát triển ứng dụng|khai thác ứng dụng|"
    r"kỹ sư dữ liệu|khoa học dữ liệu|phân tích dữ liệu|quản trị dữ liệu|sản phẩm dữ liệu|"
    r"chất lượng dữ liệu|mô hình dữ liệu|bảo mật dữ liệu|dữ liệu và phân tích|"
    r"công nghệ mô hình|rủi ro công nghệ|trưởng nhóm chuyển đổi số"
    r")",
    re.IGNORECASE,
)

NON_IT_TITLE_PATTERN = re.compile(
    r"("
    r"sales|marketing|accountant|accounting|finance|financial advisor|human resources|\bhr\b|"
    r"recruit|talent acquisition|legal|lawyer|mechanical|electrical|industrial design|"
    r"construction|civil engineer|architectural|import.?export|logistics|warehouse|"
    r"receptionist|teacher|lecturer|kol|koc|content writer|video editor|graphic design|interior design|"
    r"customer care|customer service|cashier|teller|credit officer|insurance|procurement|"
    r"purchasing|auditor|actuarial|risk management|restaurant|hotel|tourism|"
    r"kinh doanh|tiếp thị|kế toán|tài chính|nhân sự|tuyển dụng|pháp lý|luật|"
    r"cơ khí|điện lạnh|điện công nghiệp|xây dựng|kiến trúc|xuất nhập khẩu|"
    r"kho vận|lễ tân|giảng viên|giáo viên|chăm sóc khách hàng|giao dịch viên|"
    r"khách hàng cá nhân|khách hàng doanh nghiệp|tín dụng|bảo hiểm|thu mua|kiểm toán|"
    r"định phí|quản lý rủi ro|quản trị rủi ro|giám sát công ty thành viên|"
    r"nhà hàng|khách sạn|du lịch"
    r")",
    re.IGNORECASE,
)

TECH_SKILL_PATTERN = re.compile(
    r"("
    r"\bpython\b|\bjava\b|javascript|typescript|\bc\+\+\b|\bc#\b|\.net|\bphp\b|"
    r"golang|\bruby\b|kotlin|\bswift\b|react(?:js)?|angular|vue(?:js)?|node(?:js)?|"
    r"django|flask|fastapi|spring boot|laravel|\bsql\b|mysql|postgresql|oracle database|"
    r"mongodb|redis|snowflake|apache spark|hadoop|kafka|airflow|\bdbt\b|"
    r"\baws\b|azure|\bgcp\b|cloud computing|docker|kubernetes|\blinux\b|\bgit\b|"
    r"ci/cd|devops|rest api|microservice|machine learning|deep learning|tensorflow|pytorch|"
    r"computer vision|cyber security|information security|network security|"
    r"salesforce|power bi|tableau|selenium|appium|\bunity\b|unreal engine|embedded|firmware|\biot\b"
    r")",
    re.IGNORECASE,
)
