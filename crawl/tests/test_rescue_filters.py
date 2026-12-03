import unittest

from crawl.indeed_it_filter import classify_indeed_it_job
from crawl.remote_job_utils import classify_remote_it_job
from src.it_job_filter import classify_it_job


class RemoteFeedRescueTests(unittest.TestCase):
    def test_it_roles_without_legacy_keywords_are_kept(self):
        for title in (
            "Senior Systems Administrator",
            "Cloud Systems Administrator",
            "Google Cloud & Gemini Enterprise Administrator",
            "Principal DevSecOps Engineer",
            "NOC Engineer",
            "Senior QA Automation Engineer (Platform)",
            "Senior Manager, Application Security",
            "Senior Manager, Security",
            "Senior Detection and Response Engineer",
            "Principal UX Engineer, Ads",
            "IT Manager",
        ):
            with self.subTest(title=title):
                self.assertTrue(classify_remote_it_job(title, "")[0])

    def test_non_it_titles_stay_rejected(self):
        for title in (
            "Senior Security Sales Engineer",
            "Enterprise Sales Engineer - SLED",
            "Technical Recruiter",
            "Security Guard",
            "Collections Analyst",
            "Product Manager Intern, ShopX(Rewards)",
        ):
            with self.subTest(title=title):
                self.assertFalse(classify_remote_it_job(title, "")[0])


class IndeedRescueTests(unittest.TestCase):
    def test_clear_it_titles_are_kept(self):
        for title in (
            "Network Security Specialist",
            "Infrastructure Architect Satff",
            "AWS Cloud Operations Engineer",
            "ServiceNow Architect",
            "Fresher Tester",
            "Tester Leader",
        ):
            with self.subTest(title=title):
                self.assertTrue(classify_indeed_it_job(title, "", [])[0])

    def test_ambiguous_titles_still_need_a_skill(self):
        for title in ("Technical Support", "Tester", "Engineering Manager"):
            with self.subTest(title=title):
                self.assertFalse(classify_indeed_it_job(title, "", [])[0])


class LoaderFilterTests(unittest.TestCase):
    def test_it_titles_with_a_non_it_word_are_kept(self):
        for title in (
            "[10] Nhân sự đánh giá rò quét lỗ hổng ANTT (Pentest)",
            "Senior Tester - Insurance Domain",
            "[TÂN BÌNH] IT SUPERVISOR - JAPANESE LOGISTICS COMPANY",
            "Nhân Viên It Khách Sạn",
            "IT Delivery Manager (focus: multi-channels sales)",
        ):
            with self.subTest(title=title):
                self.assertTrue(classify_it_job(title)[0])

    def test_sales_and_recruiting_titles_are_still_rejected(self):
        for title in (
            "Nhân Viên IT Sales",
            "Nhân viên kinh doanh",
            "Tuyển dụng nhân sự",
            "Kế toán tổng hợp",
        ):
            with self.subTest(title=title):
                self.assertFalse(classify_it_job(title)[0])


if __name__ == "__main__":
    unittest.main()
