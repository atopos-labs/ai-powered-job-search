
from test_support import PipelineTestCase
import json
import shutil
import unittest
from pathlib import Path

from backend.services.configuration import ConfigurationError, ConfigurationService
from backend.schemas import RunSkillRequest
from pydantic import ValidationError


class ConfigurationServiceTests(PipelineTestCase):
    workspace_parent = Path(__file__).resolve().parents[1]

    def setUp(self):
        super().setUp()
        self.config_dir = self.pipeline_root / "config"
        self.schema_dir = self.pipeline_root / "schemas"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.schema_dir.mkdir(parents=True)
        source_schema_dir = Path(__file__).resolve().parents[1] / "pipeline" / "schemas"
        for name in (
            "candidate_profile.schema.json",
            "work_preferences.schema.json",
            "search_policy.schema.json",
            "visa_rules.schema.json",
        ):
            shutil.copy2(source_schema_dir / name, self.schema_dir / name)
        self._write("candidate_profile.json", self._profile())
        self._write("work_preferences.json", self._preferences())
        self._write("search_policy.json", {
            "version": "1.0.0", "target_mix": {}, "hard_gates": {},
            "ranking_weights": {}, "application_thresholds": {}, "reporting": {},
        })
        self._write("remote_search_policy.json", {
            "version": "1.0.0", "target_candidate": {"name": "Candidate"},
            "compensation_rules": {"minimum": 100}, "hard_gates": {"foreign_employer": True},
            "ranking_weights": {"fit": 10}, "application_thresholds": {"minimum_fit_score": 40},
        })
        self._write("visa_rules.json", {
            "version": "1.0.0", "last_updated": "2026-09-01",
            "verification_policy": {}, "sponsorship_statuses": {},
            "jurisdictions": {"UK": {
                "country": "United Kingdom", "last_verified_at": "2026-09-01",
                "primary_visa": "Skilled Worker", "salary_rules": {},
                "official_sources": ["https://example.test/visa"],
                "disqualified_keywords": [], "disqualified_employers": [],
            }},
        })
        self.service = ConfigurationService(self.pipeline_root)

    def _write(self, name, document):
        (self.config_dir / name).write_text(json.dumps(document), encoding="utf-8")

    def test_posting_analysis_defaults_and_round_trip(self):
        documents = self.service.load()
        self.assertEqual(documents["app_settings"]["default_analysis_engine"], "jev")
        self.assertEqual(documents["app_settings"]["jev_model"], "jev-latest")
        documents["app_settings"].update(
            default_analysis_engine="codex", default_engine="direct", use_jev_browser=False,
            jev_model="jev-test-override",
        )
        self.service.save(documents)
        settings = self.service.load()["app_settings"]
        self.assertEqual(settings["default_analysis_engine"], "codex")
        self.assertEqual(settings["default_engine"], "direct")
        self.assertEqual(settings["jev_model"], "jev-test-override")
        self.assertFalse(settings["use_jev_browser"])

        documents["app_settings"]["default_analysis_engine"] = "unsupported"
        with self.assertRaisesRegex(ConfigurationError, "Default posting analysis"):
            self.service.save(documents)

        documents["app_settings"].update(default_analysis_engine="jev", jev_model=" ")
        with self.assertRaisesRegex(ConfigurationError, "jev_model cannot be empty"):
            self.service.save(documents)

    def test_posting_analysis_request_validates_independently(self):
        self.assertEqual(RunSkillRequest().analysis_engine, "jev")
        for engine in ("jev", "gemini", "codex", "opencode", "off"):
            request = RunSkillRequest(analysis_engine=engine, engine="direct", use_jev_browser=False)
            self.assertEqual(request.analysis_engine, engine)
            self.assertFalse(request.use_jev_browser)
        with self.assertRaises(ValidationError):
            RunSkillRequest(analysis_engine="unsupported")

    @staticmethod
    def _profile():
        return {
            "version": "2.0.0", "last_updated": "2026-09-01",
            "candidate": {
                "identity": {
                    "full_name": "Local Candidate", "email": "", "phone": "",
                    "current_city": "Pune", "current_country": "India",
                    "citizenship": "India", "willing_to_relocate": True,
                    "resume_path": "resume.pdf",
                },
                "links": {"linkedin": "", "github": "", "portfolio": ""},
                "employment": {
                    "current_role": "Engineer", "current_company": "Example",
                    "total_years_experience": 5, "career_history": [],
                    "target_levels": ["SENIOR"], "notice_period_days": 30,
                    "availability": {"available_after_notice_period": True},
                },
                "education": {},
                "technical_stack": {
                    "coding_languages": ["Python"], "cloud_infrastructure": [],
                    "architecture": [], "leadership": [],
                },
                "verified_claims": [{
                    "claim_id": "example_claim", "company": "Example",
                    "achievement": "Built a service", "metrics": [],
                    "technologies": [], "allowed_uses": ["resume"],
                    "verification_status": "candidate_verified",
                }],
                "search_preferences": {
                    "primary_levels": ["SENIOR"], "secondary_volume_levels": [],
                    "selective_stretch_levels": [], "deprioritized_levels": [],
                    "priority_domains": ["Backend"], "priority_languages": ["Python"],
                    "exclude_unless_explicitly_transferable": [], "priority_channels": ["Direct"],
                },
                "ats_screening_assertions": {
                    "requires_visa_sponsorship": True,
                    "has_domestic_work_authorization_without_sponsorship": False,
                    "willing_to_relocate_immediately": False,
                    "willing_to_relocate_after_notice_period": True,
                    "former_amazon_employee": False,
                    "eeo_demographic_preference": "",
                    "sponsorship_notes": {},
                },
            },
        }

    @staticmethod
    def _preferences():
        return {
            "version": "1.0.0", "target_levels": ["SENIOR"],
            "primary_levels": ["SENIOR"], "secondary_volume_levels": [],
            "selective_stretch_levels": [], "deprioritized_levels": [],
            "priority_domains": ["Backend"], "priority_languages": ["Python"],
            "exclude_unless_explicitly_transferable": [], "priority_channels": ["Direct"],
            "locations": {
                "current_city": "Pune", "current_country": "India", "citizenship": "India",
                "willing_to_relocate": True, "notice_period_days": 30,
                "available_after_notice_period": True,
                "willing_to_relocate_immediately": False,
                "willing_to_relocate_after_notice_period": True,
            },
            "work_modes": {},
            "ats_screening_defaults": {
                "requires_visa_sponsorship": True,
                "has_domestic_work_authorization_without_sponsorship": False,
                "former_amazon_employee": False,
                "eeo_demographic_preference": "",
            },
        }

    def test_contact_fields_are_saved_to_local_overlay_and_preferences_sync(self):
        documents = self.service.load()
        documents["candidate_profile"]["candidate"]["identity"]["email"] = "private@example.test"
        documents["candidate_profile"]["candidate"]["employment"]["target_levels"] = ["STAFF"]
        documents["app_settings"]["default_country"] = "DE"
        documents["remote_search_policy"]["target_candidate"]["name"] = "Local Candidate Name"

        saved = self.service.save(documents)
        stored_profile = json.loads((self.config_dir / "candidate_profile.json").read_text(encoding="utf-8"))
        stored_secrets = json.loads((self.config_dir / "secrets.local.json").read_text(encoding="utf-8"))
        tracked_remote_policy = json.loads((self.config_dir / "remote_search_policy.json").read_text(encoding="utf-8"))
        local_remote_policy = json.loads((self.config_dir / "remote_search_policy.local.json").read_text(encoding="utf-8"))

        self.assertEqual(stored_profile["candidate"]["identity"]["email"], "")
        self.assertEqual(stored_secrets["email"], "private@example.test")
        self.assertEqual(saved["candidate_profile"]["candidate"]["identity"]["email"], "private@example.test")
        self.assertEqual(saved["work_preferences"]["target_levels"], ["STAFF"])
        self.assertEqual(saved["app_settings"]["default_country"], "DE")
        self.assertEqual(tracked_remote_policy["target_candidate"]["name"], "Candidate")
        self.assertEqual(local_remote_policy["target_candidate"]["name"], "Local Candidate Name")

        scripts = Path(__file__).resolve().parents[1] / "pipeline" / "scripts"
        import sys

        sys.path.insert(0, str(scripts))
        import remote_pipeline

        runtime_policy = remote_pipeline.load_remote_policy(self.config_dir / "remote_search_policy.json")
        self.assertEqual(runtime_policy["target_candidate"]["name"], "Local Candidate Name")
        self.assertEqual(runtime_policy["compensation_rules"]["minimum"], 100)

    def test_invalid_settings_fail_before_any_file_is_changed(self):
        before = (self.config_dir / "candidate_profile.json").read_bytes()
        with self.assertRaises(ConfigurationError):
            self.service.save({"app_settings": {"max_per_source": 101}})
        self.assertEqual((self.config_dir / "candidate_profile.json").read_bytes(), before)

    def test_malformed_nested_profile_fails_before_any_file_is_changed(self):
        before = (self.config_dir / "candidate_profile.json").read_bytes()
        profile = self.service.load()["candidate_profile"]
        profile["candidate"]["employment"] = "not an object"
        with self.assertRaisesRegex(ConfigurationError, "employment must be a JSON object"):
            self.service.save({"candidate_profile": profile})
        self.assertEqual((self.config_dir / "candidate_profile.json").read_bytes(), before)

    def test_independent_edits_across_profile_and_preferences_are_preserved(self):
        documents = self.service.load()
        profile = documents["candidate_profile"]
        preferences = documents["work_preferences"]
        profile["candidate"]["employment"]["target_levels"] = ["STAFF"]
        preferences["locations"]["current_city"] = "Berlin"
        preferences["priority_languages"] = ["Go"]

        saved = self.service.save({
            "candidate_profile": profile,
            "work_preferences": preferences,
        })

        candidate = saved["candidate_profile"]["candidate"]
        self.assertEqual(candidate["employment"]["target_levels"], ["STAFF"])
        self.assertEqual(candidate["identity"]["current_city"], "Berlin")
        self.assertEqual(candidate["search_preferences"]["priority_languages"], ["Go"])
        self.assertEqual(saved["work_preferences"]["target_levels"], ["STAFF"])
        self.assertEqual(saved["work_preferences"]["locations"]["current_city"], "Berlin")

    def test_remote_policy_local_copy_can_remove_tracked_defaults(self):
        documents = self.service.load()
        documents["remote_search_policy"]["compensation_rules"].pop("minimum")
        saved = self.service.save({"remote_search_policy": documents["remote_search_policy"]})

        self.assertNotIn("minimum", saved["remote_search_policy"]["compensation_rules"])
        scripts = Path(__file__).resolve().parents[1] / "pipeline" / "scripts"
        import sys

        sys.path.insert(0, str(scripts))
        import remote_pipeline

        runtime_policy = remote_pipeline.load_remote_policy(
            self.config_dir / "remote_search_policy.json"
        )
        self.assertNotIn("minimum", runtime_policy["compensation_rules"])

    def test_incomplete_remote_policy_is_rejected_before_local_copy_is_written(self):
        policy = self.service.load()["remote_search_policy"]
        policy.pop("ranking_weights")

        with self.assertRaisesRegex(ConfigurationError, "ranking_weights must be a JSON object"):
            self.service.save({"remote_search_policy": policy})

        self.assertFalse((self.config_dir / "remote_search_policy.local.json").exists())

    def test_defaults_return_summary_without_identity(self):
        defaults = self.service.defaults()
        self.assertEqual(defaults["settings"]["default_country"], "UK")
        self.assertEqual(defaults["settings"]["gemini_effort"], "medium")
        self.assertFalse(defaults["settings"]["capture_application_autofill_stderr"])
        self.assertIn("India", defaults["candidate_summary"])
        self.assertNotIn("full_name", defaults)

    def test_raw_application_stderr_capture_is_persisted_only_when_enabled(self):
        settings = self.service.load()["app_settings"]
        self.assertFalse(settings["capture_application_autofill_stderr"])

        settings["capture_application_autofill_stderr"] = True
        saved = self.service.save({"app_settings": settings})
        self.assertTrue(saved["app_settings"]["capture_application_autofill_stderr"])

        settings["capture_application_autofill_stderr"] = "yes"
        with self.assertRaisesRegex(ConfigurationError, "capture_application_autofill_stderr must be true or false"):
            self.service.save({"app_settings": settings})

        settings["capture_application_autofill_stderr"] = False
        settings["gemini_effort"] = "empty"
        with self.assertRaisesRegex(ConfigurationError, "Gemini effort must be low, medium, or high"):
            self.service.save({"app_settings": settings})


if __name__ == "__main__":
    unittest.main()
