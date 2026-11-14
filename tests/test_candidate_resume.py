
from test_support import IsolatedTestCase
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient

from backend import main


class CandidateResumeApiTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        root = self.root
        self.profile = {"candidate_profile": {"candidate": {"identity": {}}}}
        self.configuration = Mock()
        self.configuration.load.return_value = self.profile
        for name, value in (("ROOT", root), ("PIPELINE_ROOT", root / "pipeline"),
                            ("configuration_service", self.configuration)):
            patcher = patch.object(main, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(main.app)
        self.resume_dir = main.PIPELINE_ROOT / "resume"
        self.resume_path = self.resume_dir / "Resume.pdf"

    def test_resume_lifecycle(self):
        # 1. Non-pdf upload rejected
        bad_resp = self.client.post(
            "/api/candidate/resume",
            content=b"not a pdf content",
            headers={"Content-Type": "application/pdf"},
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertIn("must start with %PDF-", bad_resp.json()["detail"])

        # 2. Valid PDF upload copies to application folder
        dummy_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
        upload_resp = self.client.post(
            "/api/candidate/resume?filename=MyCV.pdf",
            content=dummy_pdf,
            headers={"Content-Type": "application/pdf"},
        )
        self.assertEqual(upload_resp.status_code, 200)
        data = upload_resp.json()
        self.assertTrue(data["exists"])
        self.assertEqual(data["filename"], "MyCV.pdf")
        self.assertEqual(data["path"], "pipeline/resume/MyCV.pdf")
        self.assertEqual(data["message"], "Resume copied to application folder: pipeline/resume/MyCV.pdf")
        self.assertEqual(self.profile["candidate_profile"]["candidate"]["identity"]["resume_path"], data["path"])
        self.assertTrue((self.resume_dir / "MyCV.pdf").exists())
        self.assertTrue((self.resume_dir / "Resume.pdf").exists())

        # 3. GET /api/candidate/resume returns info
        get_resp = self.client.get("/api/candidate/resume")
        self.assertEqual(get_resp.status_code, 200)
        info = get_resp.json()
        self.assertTrue(info["exists"])
        self.assertEqual(info["filename"], "MyCV.pdf")
        self.assertEqual(info["size_bytes"], len(dummy_pdf))

        # 4. Download / preview endpoint
        dl_resp = self.client.get("/api/candidate/resume/download")
        self.assertEqual(dl_resp.status_code, 200)
        self.assertEqual(dl_resp.headers["content-type"], "application/pdf")
        self.assertEqual(dl_resp.content, dummy_pdf)

        # 5. Copy local file from external folder (e.g. Downloads) into app folder
        with tempfile.TemporaryDirectory() as external_dir:
            ext_file = Path(external_dir) / "Downloads_Resume.pdf"
            ext_file.write_bytes(dummy_pdf)

            copy_resp = self.client.post(
                "/api/candidate/resume/copy-local",
                json={"source_path": str(ext_file)},
            )
            self.assertEqual(copy_resp.status_code, 200)
            copy_data = copy_resp.json()
            self.assertTrue(copy_data["exists"])
            self.assertEqual(copy_data["filename"], "Downloads_Resume.pdf")
            self.assertEqual(copy_data["path"], "pipeline/resume/Downloads_Resume.pdf")
            self.assertEqual(copy_data["message"], "Copied from Downloads_Resume.pdf to application folder: pipeline/resume/Downloads_Resume.pdf")
            self.assertTrue((self.resume_dir / "Downloads_Resume.pdf").exists())

        # 6. Delete resume removes files from app folder
        del_resp = self.client.delete("/api/candidate/resume")
        self.assertEqual(del_resp.status_code, 200)
        self.assertTrue(del_resp.json()["deleted"])
        self.assertFalse((self.resume_dir / "Downloads_Resume.pdf").exists())
        self.assertFalse((self.resume_dir / "Resume.pdf").exists())

    def test_upload_and_copy_preserve_distinct_validation_messages(self):
        for content, upload_message in (
            (b"", "Uploaded file is empty."),
            (b"not PDF", "Invalid file type: Resume must be a valid PDF document (must start with %PDF-)."),
        ):
            with self.subTest(content=content):
                response = self.client.post("/api/candidate/resume", content=content)
                self.assertEqual((400, upload_message), (response.status_code, response.json()["detail"]))
                source = self.root / "invalid.pdf"
                source.write_bytes(content)
                response = self.client.post("/api/candidate/resume/copy-local", json={"source_path": str(source)})
                self.assertEqual(400, response.status_code)
                self.assertEqual("File is not a valid PDF document (must start with %PDF-)", response.json()["detail"])
        self.assertFalse(self.resume_dir.exists())
        self.configuration.save.assert_not_called()

    def test_filename_sanitization_and_default_copy(self):
        pdf = b"%PDF-1.4\n%%EOF"
        for filename, expected in ((None, "Resume.pdf"), ("My CV", "My_CV.pdf"), ("folder/CV.PDF", "CV.PDF")):
            with self.subTest(filename=filename):
                params = {"filename": filename} if filename else {}
                response = self.client.post("/api/candidate/resume", params=params, content=pdf)
                self.assertEqual(200, response.status_code)
                data = response.json()
                self.assertEqual(expected, data["filename"])
                self.assertEqual(pdf, (self.resume_dir / expected).read_bytes())
                self.assertEqual(pdf, self.resume_path.read_bytes())
                self.assertEqual(len(pdf), data["size_bytes"])
                self.assertEqual("pipeline/resume/", data["destination_folder"])
                self.assertTrue(data["is_default"])

    def test_write_errors_preserve_route_specific_messages(self):
        source = self.root / "source.pdf"
        source.write_bytes(b"%PDF-1.4")
        with patch.object(Path, "write_bytes", side_effect=OSError("disk full")):
            uploaded = self.client.post("/api/candidate/resume", content=b"%PDF-1.4")
            copied = self.client.post("/api/candidate/resume/copy-local", json={"source_path": str(source)})
        self.assertEqual((500, "Failed to save resume file: disk full"), (uploaded.status_code, uploaded.json()["detail"]))
        self.assertEqual((500, "Failed to copy resume to application folder: disk full"), (copied.status_code, copied.json()["detail"]))
        self.configuration.save.assert_not_called()

    def test_profile_persistence_failure_does_not_fail_upload(self):
        self.configuration.save.side_effect = ValueError("invalid configuration")
        with self.assertLogs(level="WARNING") as logs:
            response = self.client.post("/api/candidate/resume", content=b"%PDF-1.4")
        self.assertEqual(200, response.status_code)
        self.assertTrue(self.resume_path.exists())
        self.assertIn("Could not persist resume_path", logs.output[0])


if __name__ == "__main__":
    unittest.main()
