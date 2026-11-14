import unittest

from backend import main


class PresentationDefaultsTests(unittest.TestCase):
    def test_unverified_missing_values_remain_unknown_and_unassessed(self):
        fields = main._job_view_fields({
            "job_id": "uk-manual-1",
            "fit": {"score": 0, "components": {}},
        })
        self.assertIsNone(fields["fit_score"])
        self.assertFalse(fields["fit_assessed"])
        self.assertEqual(fields["level"], "UNKNOWN")
        self.assertEqual(fields["seniority"], "Unknown")

    def test_a_zero_score_with_evidence_components_is_still_assessed(self):
        fields = main._job_view_fields({
            "job_id": "uk-evaluated-1",
            "level": "SDE_II",
            "fit": {"score": 0, "components": {"role_family": 0}},
        })
        self.assertEqual(fields["fit_score"], 0)
        self.assertTrue(fields["fit_assessed"])
        self.assertEqual(fields["seniority"], "SDE 2")

    def test_detail_view_does_not_invent_work_mode(self):
        detail = main._job_detail_view(
            {"job_id": "uk-manual-2", "fit": {"score": 0, "components": {}}, "sponsorship": {}},
            "uk-manual-2",
            {},
        )
        self.assertEqual(detail["work_mode"], "Unknown")
        self.assertIsNone(detail["fit_score"])


if __name__ == "__main__":
    unittest.main()
