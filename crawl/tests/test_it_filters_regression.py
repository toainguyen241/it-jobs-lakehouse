"""Regression tests for the crawler-side IT filters (TopDev + Indeed)."""

import pytest  # type: ignore

from crawl.indeed_it_filter import classify_indeed_it_job
from crawl.scripts.rescue_rejected_jobs import is_clear_it
from crawl.topdev_it_filter import IT_TITLE_PATTERN, classify_topdev_it_job


@pytest.mark.parametrize(
    "title",
    [
        "Chuyên viên Khách hàng Cá nhân - CN. Bà Rịa - Hồ Chí Minh",
        "Chuyên viên Tư vấn Khách hàng Cá nhân - Khu vực Ba Đình, Đống Đa - Hà Nội",
        "Chuyên viên Khách hàng Doanh nghiệp - CN. Ba Vì - Xã Quảng Oai",
        "Nhân Viên QC Phòng Lab",
        "Trưởng phòng QA/QC",
        "Nhân viên QA - QC",
        "Business Development Manager",
        "Site Engineer",
        "Quản Lý Dự Án",
        "Senior IT Recruiter (Tech Talent Acquisition)",
        "Giám Đốc Phát Triển Giải Pháp Quản Trị Rủi Ro Tín Dụng",
    ],
)
def test_topdev_rejects_non_it(title):
    assert classify_topdev_it_job(title)[0] is False


@pytest.mark.parametrize(
    "title",
    [
        "Senior BA",
        "Business Analyst",
        "Mobile Game QA",
        "QA Engineer",
        "IT Systems Administrator",
        "NHÂN VIÊN IT",
        "Backend Engineer",
        "Data Engineer",
    ],
)
def test_topdev_keeps_it(title):
    assert classify_topdev_it_job(title)[0] is True


def test_topdev_weak_title_needs_tech_skill():
    assert classify_topdev_it_job("Site Engineer")[0] is False
    assert classify_topdev_it_job("Site Engineer", ["Python"])[0] is True


@pytest.mark.parametrize(
    "title",
    [
        "Help Desk Technician",
        "Systems Administrator I",
        "Systems (Network) Administrator - Senior",
        "Mobile QA Tester",
        "Penetration Tester (Ethical Hacker)",
        "Vice President – Information Technology",
        "Kỹ Thuật Viên Máy Tính Tại An Giang",
    ],
)
def test_indeed_keeps_clear_it_titles(title):
    assert classify_indeed_it_job(title, "", [])[0] is True


@pytest.mark.parametrize(
    "title",
    [
        "Technical Support Staff - Nhân Viên Hỗ Trợ Kỹ Thuật Tòa Nhà",
        "Senior Brewery Technical Engineer",
        "Controls Engineer Technical Support (Nights)",
        "Nhân Viên Kỹ Thuật Tòa Nhà",
        "Chuyên Viên Kế Toán",
    ],
)
def test_indeed_rejects_physical_or_non_it(title):
    assert classify_indeed_it_job(title, "", ["Git"])[0] is False


def test_indeed_ambiguous_title_needs_skill():
    assert classify_indeed_it_job("Technical Support", "", [])[0] is False
    assert classify_indeed_it_job("Technical Support", "", ["SQL"])[0] is True


def test_legacy_pattern_matches_language_engineer():
    assert IT_TITLE_PATTERN.search("Java Engineer - Latin America")


@pytest.mark.parametrize(
    "title", ["ICT Manager", "ITSM Process Coordinator", "ICT Consultant (360 degree)"]
)
def test_indeed_keeps_ict_and_itsm_titles(title):
    assert classify_indeed_it_job(title, "", [])[0] is True


@pytest.mark.parametrize(
    "title",
    ["Academic Specialist Of ICT Programmes", "ICT Teacher", "Strict Quality Manager"],
)
def test_indeed_ict_token_is_whole_word_and_not_education(title):
    assert classify_indeed_it_job(title, "", [])[0] is False


def test_rescue_treats_ict_as_clear_it_only_for_indeed():
    assert is_clear_it("ICT Manager", "indeed") is True
    assert is_clear_it("Chuyên viên Tổng Đài Điều Phối Bảo Hành ICT", "topdev") is False
    assert is_clear_it("Academic Specialist Of ICT Programmes", "indeed") is False
    assert is_clear_it("Help Desk Technician", "indeed") is True
