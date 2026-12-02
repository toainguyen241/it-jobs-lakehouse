import unittest
from datetime import date

from crawl.indeed_it_filter import classify_indeed_it_job, extract_indeed_skills
from crawl.scrapers.indeed_scraper import (
    infer_indeed_country,
    parse_indeed_posted_date,
)
from src.scrapers.incremental import job_id_from_url


class IndeedCrawlerHelperTests(unittest.TestCase):
    def test_extracts_deduplicated_technical_skills(self) -> None:
        skills = extract_indeed_skills(
            "Build Python and SQL services on AWS. Strong python experience required."
        )
        self.assertEqual(skills, ["Python", "SQL", "AWS"])
        self.assertEqual(
            extract_indeed_skills("This opportunity supports internal users."), []
        )

    def test_keeps_clear_it_title(self) -> None:
        keep, reason = classify_indeed_it_job("IT Support Engineer", "", [])
        self.assertTrue(keep)
        self.assertEqual(reason, "it_title")

        self.assertTrue(classify_indeed_it_job("Kỹ sư IT", "", [])[0])
        self.assertTrue(
            classify_indeed_it_job("IT Manager (Manufacturing Operations)", "", [])[0]
        )

    def test_rejects_non_it_title_even_if_description_mentions_software(self) -> None:
        keep, reason = classify_indeed_it_job(
            "Quản lý Vận hành Phòng khám",
            "Use SQL software and Excel for reports.",
            ["SQL"],
        )
        self.assertFalse(keep)
        self.assertIn(reason, {"non_it_title", "no_strong_it_signal"})

    def test_ambiguous_title_needs_multiple_technical_skills(self) -> None:
        self.assertTrue(
            classify_indeed_it_job("Technical Specialist", "", ["Python", "AWS"])[0]
        )
        self.assertFalse(
            classify_indeed_it_job("Technical Specialist", "", ["Excel"])[0]
        )

    def test_parses_relative_posted_date(self) -> None:
        today = date(2026, 8, 10)
        self.assertEqual(
            parse_indeed_posted_date("Posted 3 days ago", today),
            date(2026, 8, 7),
        )
        self.assertEqual(parse_indeed_posted_date("Just posted", today), today)

    def test_job_id_from_indeed_canonical_url(self) -> None:
        self.assertEqual(
            job_id_from_url("https://jobs.vn.indeed.com/viewjob?jk=9244ad44f38e948c"),
            "9244ad44f38e948c",
        )

    def test_country_inference_keeps_foreign_remote_jobs(self) -> None:
        self.assertEqual(infer_indeed_country("Remote - Singapore", None), "Singapore")
        self.assertEqual(infer_indeed_country("Hà Nội", "Vietnam"), "Vietnam")
        self.assertIsNone(infer_indeed_country("Remote", None))


if __name__ == "__main__":
    unittest.main()
