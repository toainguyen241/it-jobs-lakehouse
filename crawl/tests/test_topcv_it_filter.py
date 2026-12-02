import unittest

from crawl.scrapers.topcv_scraper import TopCVScraper
from crawl.topcv_it_filter import classify_topcv_it_job, has_obvious_non_it_title


class TopCVITFilterTests(unittest.TestCase):
    def test_keeps_core_it_roles(self) -> None:
        rows = [
            ("Java Backend Developer", "IT phần mềm", ["Java", "Spring Boot"]),
            ("Business Analyst (Fintech)", "Công nghệ thông tin", ["SQL"]),
            ("Nhân Viên Quản Trị Hệ Thống An Ninh Mạng", "", []),
            ("Project Manager", "IT phần mềm", ["Agile", "Software"]),
        ]
        self.assertTrue(all(classify_topcv_it_job(*row)[0] for row in rows))

    def test_rejects_non_it_jobs_mixed_into_category(self) -> None:
        rows = [
            ("Graphic Designer", "Thiết kế đồ họa, IT phần mềm", ["Photoshop"]),
            ("Nhân Viên Telesales", "Công nghệ thông tin", ["CRM"]),
            ("Nhân Viên Lập Trình Và Vận Hành Máy Tiện CNC", "Cơ khí", []),
            ("Nhân Viên Gán Nhãn Dữ Liệu AI", "Công nghệ kỹ thuật", ["Tỉ mỉ"]),
        ]
        self.assertTrue(all(not classify_topcv_it_job(*row)[0] for row in rows))

    def test_unknown_role_requires_it_context(self) -> None:
        self.assertTrue(classify_topcv_it_job("Technical Leader", "Software", [])[0])
        self.assertFalse(classify_topcv_it_job("Senior Analyst", "Planning", [])[0])

    def test_listing_filter_only_rejects_explicit_non_it_titles(self) -> None:
        self.assertTrue(has_obvious_non_it_title("Graphic Designer"))
        self.assertFalse(has_obvious_non_it_title("Project Manager"))


class TopCVRateLimitTests(unittest.TestCase):
    def test_first_detail_request_has_no_delay(self) -> None:
        self.assertEqual(TopCVScraper().detail_delay_ms(100.0), 0)

    def test_only_remaining_interval_is_waited(self) -> None:
        scraper = TopCVScraper()
        scraper._last_detail_request_at = 100.0

        self.assertEqual(scraper.detail_delay_ms(150.0), 110_000)
        self.assertEqual(scraper.detail_delay_ms(260.0), 0)


if __name__ == "__main__":
    unittest.main()
