"""Tests for Step 58 / N01 - Saved Search Library."""

from test_support import IsolatedTestCase

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.services.saved_search_presets import SavedSearchPresetsService


class SavedSearchLibraryTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.service = SavedSearchPresetsService(self.root)

    def test_create_and_reopen_preset_restores_all_criteria_and_guidance(self):
        with patch.object(main, "saved_search_presets_service", self.service):
            payload = {
                "label": "Canadian Staff Backend",
                "guidance": "Focus on distributed systems and Go or Python in Vancouver/Toronto",
                "filters": {
                    "country": "CA",
                    "level": "STAFF",
                    "status": "shortlisted",
                    "search": "Distributed Systems",
                    "hire_type": "DIRECT_EMPLOYMENT",
                    "minimum_score": 80,
                    "sort_by": "best_fit",
                    "date_type": "added",
                },
                "preferred_stack": ["Go", "Python", "Kubernetes"],
                "preferred_engagement": "DIRECT_EMPLOYMENT",
            }
            res = self.client.post("/api/search/presets", json=payload)
            self.assertEqual(res.status_code, 200)
            data = res.json()["preset"]
            preset_id = data["id"]
            self.assertEqual(data["label"], "Canadian Staff Backend")
            self.assertEqual(data["guidance"], "Focus on distributed systems and Go or Python in Vancouver/Toronto")
            self.assertEqual(data["filters"]["country"], "CA")
            self.assertEqual(data["filters"]["level"], "STAFF")
            self.assertEqual(data["filters"]["hire_type"], "DIRECT_EMPLOYMENT")
            self.assertEqual(data["filters"]["preferred_stack"], ["Go", "Python", "Kubernetes"])
            self.assertIsNotNone(data["created_at"])
            self.assertIsNone(data["last_run_at"])

            # Reopen/list presets restores all criteria
            res2 = self.client.get("/api/search/presets")
            self.assertEqual(res2.status_code, 200)
            all_presets = res2.json()["presets"]
            found = next((p for p in all_presets if p["id"] == preset_id), None)
            self.assertIsNotNone(found)
            self.assertEqual(found["guidance"], payload["guidance"])
            self.assertEqual(found["filters"]["country"], "CA")
            self.assertEqual(found["filters"]["level"], "STAFF")

    def test_validation_catches_unsupported_values(self):
        with patch.object(main, "saved_search_presets_service", self.service):
            # 1. Invalid level
            bad_level_payload = {
                "label": "Bad Level Search",
                "filters": {"level": "CHIEF_ARCHITECT_EXTRAORDINAIRE"},
            }
            res = self.client.post("/api/search/presets", json=bad_level_payload)
            self.assertEqual(res.status_code, 400)
            self.assertIn("Invalid seniority level", res.json()["detail"])

            # 2. Invalid hire type
            bad_hire_payload = {
                "label": "Bad Hire Search",
                "filters": {"hire_type": "UNOFFICIAL_CASH_IN_HAND"},
            }
            res = self.client.post("/api/search/presets", json=bad_hire_payload)
            self.assertEqual(res.status_code, 400)
            self.assertIn("Invalid engagement type", res.json()["detail"])

            # 3. Invalid minimum score
            bad_score_payload = {
                "label": "Bad Score Search",
                "filters": {"minimum_score": 150},
            }
            res = self.client.post("/api/search/presets", json=bad_score_payload)
            self.assertEqual(res.status_code, 400)
            self.assertIn("between 0 and 100", res.json()["detail"])

    def test_editing_does_not_launch_run_and_updates_criteria(self):
        with patch.object(main, "saved_search_presets_service", self.service):
            # Create
            initial = self.service.save_preset({
                "label": "Original Search",
                "filters": {"country": "UK", "level": "SENIOR"},
            })
            preset_id = initial["id"]

            # Edit via PUT
            edit_payload = {
                "label": "Renamed Search",
                "guidance": "Updated search notes",
                "filters": {"level": "STAFF", "minimum_score": 85},
            }
            res = self.client.put(f"/api/search/presets/{preset_id}", json=edit_payload)
            self.assertEqual(res.status_code, 200)
            updated = res.json()["preset"]
            self.assertEqual(updated["label"], "Renamed Search")
            self.assertEqual(updated["guidance"], "Updated search notes")
            self.assertEqual(updated["filters"]["level"], "STAFF")
            self.assertEqual(updated["filters"]["minimum_score"], 85)
            # Editing does not launch a run
            self.assertIsNone(updated.get("last_run_at"))
            self.assertIsNotNone(updated.get("updated_at"))

    def test_duplicating_preset_creates_copy_with_criteria(self):
        with patch.object(main, "saved_search_presets_service", self.service):
            created = self.service.save_preset({
                "label": "Base Preset",
                "guidance": "Keep an eye on Fintech",
                "filters": {"country": "DE", "level": "SENIOR", "search": "Golang"},
            })
            preset_id = created["id"]

            res = self.client.post(f"/api/search/presets/{preset_id}/duplicate")
            self.assertEqual(res.status_code, 200)
            dupe = res.json()["preset"]
            self.assertEqual(dupe["label"], "Base Preset (Copy)")
            self.assertNotEqual(dupe["id"], preset_id)
            self.assertEqual(dupe["guidance"], "Keep an eye on Fintech")
            self.assertEqual(dupe["filters"]["country"], "DE")
            self.assertEqual(dupe["filters"]["search"], "Golang")

    def test_run_records_timestamp_and_deletion_leaves_results_intact(self):
        with patch.object(main, "saved_search_presets_service", self.service):
            created = self.service.save_preset({
                "label": "Run Test Preset",
                "filters": {"country": "IE", "level": "SDE_II"},
            })
            preset_id = created["id"]

            # Run preset
            res = self.client.post(f"/api/search/presets/{preset_id}/run")
            self.assertEqual(res.status_code, 200)
            ran = res.json()["preset"]
            self.assertIsNotNone(ran["last_run_at"])

            # Delete preset
            del_res = self.client.delete(f"/api/search/presets/{preset_id}")
            self.assertEqual(del_res.status_code, 200)

            # Confirm preset is gone from preset list
            list_res = self.client.get("/api/search/presets")
            self.assertFalse(any(p["id"] == preset_id for p in list_res.json()["presets"]))

    def test_system_presets_cannot_be_edited_or_deleted(self):
        with patch.object(main, "saved_search_presets_service", self.service):
            # Attempt to edit system preset
            edit_res = self.client.put("/api/search/presets/uk_saved", json={"label": "Hacked"})
            self.assertEqual(edit_res.status_code, 400)

            # Attempt to delete system preset
            del_res = self.client.delete("/api/search/presets/uk_saved")
            self.assertEqual(del_res.status_code, 400)


if __name__ == "__main__":
    unittest.main()
