import unittest

from pipeline.scripts.job_pipeline import canonical_key, canonicalize_url


class JobURLIdentityTests(unittest.TestCase):
    def test_meaningful_query_and_case_sensitive_path_are_preserved(self):
        value = canonicalize_url("https://jobs.example.com/Role/AbC?req=Case-42&campaign=launch&sid=tracking&utm_source=mail")
        self.assertEqual(value, "https://jobs.example.com/Role/AbC?campaign=launch&req=Case-42")
        self.assertNotEqual(
            canonical_key("UK", None, None, "https://jobs.example.com/Role/AbC?req=Case-42"),
            canonical_key("UK", None, None, "https://jobs.example.com/role/abc?req=Case-42"),
        )

    def test_greenhouse_path_and_query_only_requisition_share_ats_identity(self):
        path_url = "https://boards.greenhouse.io/acme/jobs/12345?gh_src=referral"
        query_url = "https://boards.greenhouse.io/acme?gh_jid=12345&utm_campaign=mail"
        self.assertEqual(
            canonical_key("UK", "Acme", None, path_url),
            canonical_key("UK", "Different label", None, query_url),
        )

    def test_smartrecruiters_tracking_variants_share_posting_identity(self):
        base = "https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/abc-123"
        self.assertEqual(
            canonical_key("UK", "Wise", None, base + "?sid=one"),
            canonical_key("UK", "Wise Ltd", None, base + "?sid=two&utm_source=mail"),
        )


if __name__ == "__main__":
    unittest.main()
