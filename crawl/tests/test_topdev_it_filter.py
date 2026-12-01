import pytest  # type: ignore

from crawl.topdev_it_filter import classify_topdev_it_job


def test_keeps_clear_it_titles() -> None:
    titles = [
        "Senior Backend Developer",
        "Data Quality Management Specialist",
        "Chuyên viên Công nghệ thông tin",
        "Kỹ sư phần mềm Java",
        "Solution Architect",
        "SAP Consultant",
        "IT STAFF",
        "Quality Assurance (Manual)",
        "Chuyên viên tư vấn thiết kế giải pháp CNTT",
        "Chuyên viên Phân tích Nghiệp vụ",
        "Chuyên viên Phân  tích Nghiệp vụ - CTS",
    ]
    assert all(classify_topdev_it_job(title, [])[0] for title in titles)


def test_removes_clear_non_it_titles_even_with_generic_tags() -> None:
    rows = [
        ("Chuyên viên Khách hàng Cá nhân", ["Ngân Hàng", "Tài Chính"]),
        ("Content Marketing Executive", ["Marketing", "AI"]),
        ("Kỹ Sư Cơ Khí", []),
        ("Talent Acquisition", ["HR"]),
    ]
    assert all(not classify_topdev_it_job(title, skills)[0] for title, skills in rows)


def test_keeps_ambiguous_title_with_strong_technical_stack() -> None:
    keep, reason = classify_topdev_it_job(
        "Senior Specialist",
        ["Python", "Django", "PostgreSQL"],
    )
    assert keep
    assert reason == "tech_skill_rescue"


def test_weak_generic_title_needs_a_technical_skill() -> None:
    title = "Mainframe Infrastructure Engineer / IBM Z Series Specialist"
    assert classify_topdev_it_job(title, []) == (False, "weak_gate_without_tech_skill")
    assert classify_topdev_it_job(title, ["Linux"]) == (True, "tech_skill_rescue")


@pytest.mark.xfail(
    strict=True,
    reason="Known limit: the tokens 'ai' and 'it' still admit non-IT titles. "
    "strict=True fails this test once the gate is fixed, so remove the marker then.",
)
def test_known_limit_ai_and_it_tokens() -> None:
    rows = [
        ("AI Video Editor", ["Unity", "AI"]),
        ("Account Manager (Sales IT)", ["Sales", "Account Manager"]),
    ]
    assert all(not classify_topdev_it_job(title, skills)[0] for title, skills in rows)


def test_it_audit_is_non_it_but_plain_cntt_titles_stay():
    audit = "CVCC Kiểm toán - Phòng Kiểm toán Công nghệ thông tin"
    assert classify_topdev_it_job(audit, ["Ngân Hàng"])[0] is False
    assert classify_topdev_it_job("Chuyên viên Công nghệ thông tin", [])[0] is True
