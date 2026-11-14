
from test_support import IsolatedTestCase
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.services.saved_search_presets import SavedSearchPresetsService, DEFAULT_FILTER_CRITERIA


class SavedSearchPresetsAndSeniorityTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.service = SavedSearchPresetsService(self.root)

    def test_title_and_level_are_not_silently_relabelled_from_candidate_yoe(self):
        # A junior role title and level must never be mutated or relabelled
        record = {
            "job_id": "uk-junior-1",
            "title": "Junior Cloud Infrastructure Engineer",
            "company": "Startup Ltd",
            "level": "SDE_I",
            "country_code": "UK",
        }
        fields = main._job_view_fields(record)
        self.assertEqual(fields["title"], "Junior Cloud Infrastructure Engineer")
        self.assertEqual(fields["advertised_level"], "SDE_I")
        self.assertEqual(fields["seniority"], "SDE 1")
        # Detail view also preserves exact title and advertised level
        detail = main._job_detail_view(record, "uk-junior-1", {})
        self.assertEqual(detail["title"], "Junior Cloud Infrastructure Engineer")
        self.assertEqual(detail["advertised_level"], "SDE_I")

    def test_missing_required_years_explicit_not_guessed(self):
        # 1. Missing years: must be explicitly "Missing / unstated"
        missing_record = {
            "job_id": "uk-role-no-years",
            "title": "Senior Platform Engineer",
            "level": "SENIOR",
        }
        fields = main._job_view_fields(missing_record)
        self.assertEqual(fields["required_years_experience"], "Missing / unstated")
        self.assertIsNone(fields["min_years_experience"])

        # 2. Explicit numeric min_years
        numeric_record = {
            "job_id": "uk-role-numeric-years",
            "title": "Senior Platform Engineer",
            "level": "SENIOR",
            "min_years_experience": 5,
        }
        fields2 = main._job_view_fields(numeric_record)
        self.assertEqual(fields2["required_years_experience"], "5+ years")
        self.assertEqual(fields2["min_years_experience"], 5)

        # 3. Explicit text years
        text_record = {
            "job_id": "uk-role-text-years",
            "title": "Staff Engineer",
            "level": "STAFF",
            "years_experience_required": "7-10 years",
        }
        fields3 = main._job_view_fields(text_record)
        self.assertEqual(fields3["required_years_experience"], "7-10 years")

    def test_presets_reproduce_exact_criteria_and_edit_reset(self):
        with patch.object(main, "saved_search_presets_service", self.service):
            # 1. List includes system presets
            res = self.client.get("/api/search/presets")
            self.assertEqual(res.status_code, 200)
            presets = res.json()["presets"]
            self.assertTrue(any(p["id"] == "uk_saved" for p in presets))
            self.assertTrue(any(p["id"] == "needs_verification" for p in presets))

            # 2. Create custom preset
            create_payload = {
                "label": "Remote Staff Python",
                "filters": {
                    "country": "REMOTE",
                    "level": "STAFF",
                    "status": "shortlisted",
                    "search": "Python FastAPI",
                    "minimum_score": 80,
                },
                "preferred_stack": ["Python", "FastAPI"],
            }
            res = self.client.post("/api/search/presets", json=create_payload)
            self.assertEqual(res.status_code, 200)
            custom_preset = res.json()["preset"]
            self.assertEqual(custom_preset["label"], "Remote Staff Python")
            self.assertEqual(custom_preset["filters"]["country"], "REMOTE")
            self.assertEqual(custom_preset["filters"]["level"], "STAFF")
            self.assertEqual(custom_preset["filters"]["search"], "Python FastAPI")
            self.assertEqual(custom_preset["filters"]["minimum_score"], 80)
            self.assertFalse(custom_preset["is_system"])

            # 3. Presets reproduce their exact criteria
            res = self.client.get("/api/search/presets")
            all_presets = res.json()["presets"]
            found = next((p for p in all_presets if p["id"] == custom_preset["id"]), None)
            self.assertIsNotNone(found)
            self.assertEqual(found["filters"]["country"], "REMOTE")
            self.assertEqual(found["filters"]["level"], "STAFF")

            # 4. Edit custom preset
            update_payload = {
                "id": custom_preset["id"],
                "label": "Remote Staff Python Updated",
                "filters": {
                    "country": "REMOTE",
                    "level": "STAFF",
                    "status": "ALL",
                    "minimum_score": 85,
                },
            }
            res = self.client.post("/api/search/presets", json=update_payload)
            self.assertEqual(res.status_code, 200)
            updated = res.json()["preset"]
            self.assertEqual(updated["label"], "Remote Staff Python Updated")
            self.assertEqual(updated["filters"]["minimum_score"], 85)

            # 5. System preset deletion is rejected
            res = self.client.delete("/api/search/presets/uk_saved")
            self.assertEqual(res.status_code, 400)

            # 6. Custom preset deletion succeeds
            res = self.client.delete(f"/api/search/presets/{custom_preset['id']}")
            self.assertEqual(res.status_code, 200)

            # 7. Reset returns predictable clean defaults
            res = self.client.get("/api/search/presets/reset")
            self.assertEqual(res.status_code, 200)
            reset_filters = res.json()["filters"]
            self.assertEqual(reset_filters["country"], "ALL")
            self.assertEqual(reset_filters["status"], "ALL")
            self.assertEqual(reset_filters["level"], "ALL")
            self.assertEqual(reset_filters["minimum_score"], 0)


if __name__ == "__main__":
    unittest.main()
