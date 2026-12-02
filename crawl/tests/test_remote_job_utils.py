import unittest

from crawl.remote_job_utils import (
    classify_remote_it_job,
    extract_salary_text,
    remoteok_salary_text,
    split_wwr_title,
)


class RemoteJobUtilsTests(unittest.TestCase):
    def test_strong_it_title_is_kept(self):
        is_it, reason, skills = classify_remote_it_job(
            "Senior Backend Engineer", "Python, PostgreSQL, AWS"
        )
        self.assertTrue(is_it)
        self.assertEqual(reason, "it_title")
        self.assertIn("Python", skills)

    def test_recruiter_is_rejected_even_with_technical_words(self):
        is_it, reason, _ = classify_remote_it_job(
            "Technical Recruiter", "Hire Python and Java engineers"
        )
        self.assertFalse(is_it)
        self.assertEqual(reason, "non_it_title")

    def test_ambiguous_spam_title_is_rejected(self):
        is_it, reason, _ = classify_remote_it_job(
            "HOW APPLY", "IT Department Python Java AWS"
        )
        self.assertFalse(is_it)
        self.assertEqual(reason, "no_strong_it_title")

    def test_data_entry_is_not_an_it_job(self):
        is_it, _, _ = classify_remote_it_job(
            "Remote Data Entry Clerk", "Enter data using Excel"
        )
        self.assertFalse(is_it)

    def test_extract_salary(self):
        self.assertEqual(
            extract_salary_text("Annual salary is $160,000 - $200,000 per year"),
            "$160,000 - $200,000 per year",
        )
        self.assertEqual(extract_salary_text("No salary shown"), "Negotiation")
        self.assertEqual(
            extract_salary_text("Tools cost $50. No compensation disclosed."),
            "Negotiation",
        )
        self.assertEqual(
            extract_salary_text("The annual salary range is $160,000 - $200,000."),
            "$160,000 - $200,000 a year",
        )

    def test_remoteok_salary(self):
        self.assertEqual(
            remoteok_salary_text(100000, 130000), "$100,000 - $130,000 a year"
        )
        self.assertEqual(remoteok_salary_text(0, 0), "Negotiation")

    def test_split_wwr_title(self):
        self.assertEqual(
            split_wwr_title("Lithic: Software Engineer, Treasury"),
            ("Lithic", "Software Engineer, Treasury"),
        )


if __name__ == "__main__":
    unittest.main()
