"""Extension access checks using disposable credentials and no local-state writes."""

import base64
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import main


class ChromeExtensionAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app, base_url="http://127.0.0.1:8050")
        self.addCleanup(self.client.close)
        self.headers = {
            "X-Mission-Control-Extension-Id": main.CHROME_EXTENSION_ID,
            "Authorization": "Bearer disposable-fixture-token",
        }

    def test_context_accepts_chrome_get_without_origin_but_requires_token(self):
        pairing = {"pairing_id": "fixture", "app_origin": "http://localhost:5173"}
        with patch.object(main.chrome_extension_service, "authenticate", return_value=pairing) as auth, patch.object(
            main.chrome_extension_service, "context", return_value={"browser_modes": ["managed"]},
        ) as context:
            response = self.client.get("/api/extension/context", headers=self.headers)
        self.assertEqual(200, response.status_code)
        self.assertEqual(["managed"], response.json()["browser_modes"])
        auth.assert_called_once_with("disposable-fixture-token")
        context.assert_called_once_with(pairing)

    def test_context_still_accepts_expected_browser_origin(self):
        with patch.object(main.chrome_extension_service, "authenticate", return_value={"pairing_id": "fixture"}), patch.object(
            main.chrome_extension_service, "context", return_value={},
        ):
            response = self.client.get("/api/extension/context", headers={
                "Origin": main.CHROME_EXTENSION_ORIGIN,
                "Authorization": self.headers["Authorization"],
            })
        self.assertEqual(200, response.status_code)

    def test_claimed_extension_id_does_not_override_untrusted_origin(self):
        for origin in ("https://employer.example", "http://localhost:5173", "null", "chrome-extension://another-extension"):
            with self.subTest(origin=origin), patch.object(main.chrome_extension_service, "authenticate") as auth:
                response = self.client.get("/api/extension/context", headers={**self.headers, "Origin": origin})
                self.assertEqual(403, response.status_code)
                detail = response.json()["detail"]
                if isinstance(detail, dict):
                    self.assertEqual("extension_identity_rejected", detail["code"])
                else:
                    self.assertIn("Origin", detail)
                auth.assert_not_called()

    def test_missing_or_mismatched_identity_is_rejected(self):
        for headers in (
            {"Authorization": self.headers["Authorization"]},
            {**self.headers, "X-Mission-Control-Extension-Id": "wrong-id"},
            {**self.headers, "Origin": main.CHROME_EXTENSION_ORIGIN, "X-Mission-Control-Extension-Id": "wrong-id"},
        ):
            with self.subTest(headers=list(headers)), patch.object(main.chrome_extension_service, "authenticate") as auth:
                response = self.client.get("/api/extension/context", headers=headers)
                self.assertEqual(403, response.status_code)
                auth.assert_not_called()

    def test_extension_header_does_not_replace_pairing_authentication(self):
        missing_token = self.client.get("/api/extension/context", headers={
            "X-Mission-Control-Extension-Id": main.CHROME_EXTENSION_ID,
        })
        self.assertEqual(401, missing_token.status_code)
        with patch.object(main.chrome_extension_service, "authenticate", return_value=None):
            revoked = self.client.get("/api/extension/context", headers=self.headers)
        self.assertEqual(401, revoked.status_code)
        self.assertEqual("pairing_required", revoked.json()["detail"]["code"])

    def test_pairing_without_origin_still_requires_one_use_code(self):
        with patch.object(main.chrome_extension_service, "exchange_pairing_code", return_value={"pairing_id": "fixture"}) as exchange:
            response = self.client.post("/api/extension/pair", headers={
                "X-Mission-Control-Extension-Id": main.CHROME_EXTENSION_ID,
            }, json={"code": "12345678"})
        self.assertEqual(200, response.status_code)
        self.assertEqual("12345678", exchange.call_args.args[0])
        with patch.object(main.chrome_extension_service, "exchange_pairing_code", side_effect=ValueError("Invalid code")):
            invalid = self.client.post("/api/extension/pair", headers=self.headers, json={"code": "87654321"})
        self.assertEqual(401, invalid.status_code)

    def test_non_loopback_host_is_rejected(self):
        with patch.object(main.chrome_extension_service, "authenticate") as auth:
            response = self.client.get("http://remote.example/api/extension/context", headers=self.headers)
        self.assertEqual(403, response.status_code)
        auth.assert_not_called()

    def test_preflight_allows_identity_header_only_for_approved_origin(self):
        headers = {
            "Origin": main.CHROME_EXTENSION_ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,x-mission-control-extension-id",
        }
        allowed = self.client.options("/api/extension/context", headers=headers)
        self.assertEqual(200, allowed.status_code)
        self.assertEqual(main.CHROME_EXTENSION_ORIGIN, allowed.headers["access-control-allow-origin"])
        denied = self.client.options("/api/extension/context", headers={**headers, "Origin": "https://employer.example"})
        self.assertEqual(403, denied.status_code)
        self.assertNotIn("access-control-allow-origin", denied.headers)

    def test_manifest_key_matches_backend_extension_identity(self):
        manifest = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
        extension_id = "".join(chr(ord("a") + int(character, 16)) for character in digest)
        self.assertEqual(main.CHROME_EXTENSION_ID, extension_id)


if __name__ == "__main__":
    unittest.main()
