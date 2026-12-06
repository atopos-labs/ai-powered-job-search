"""Extension access checks using disposable credentials and no local-state writes."""

import base64
import hashlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import main
from backend.services.chrome_extension import ChromeExtensionService


class ChromeExtensionAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app, base_url="http://127.0.0.1:8050")
        self.addCleanup(self.client.close)
        self.extension_origin = f"chrome-extension://{main.CHROME_EXTENSION_ID}"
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
                "Origin": self.extension_origin,
                "Authorization": self.headers["Authorization"],
            })
        self.assertEqual(200, response.status_code)

    def test_local_and_store_identities_require_matching_origins_and_pairing(self):
        store_id = "b" * 32
        store_origin = f"chrome-extension://{store_id}"
        with (
            patch.object(main, "CHROME_EXTENSION_IDS", {main.CHROME_EXTENSION_ID, store_id}),
            patch.object(main, "CHROME_EXTENSION_ORIGINS", {self.extension_origin, store_origin}),
            patch.object(main.chrome_extension_service, "authenticate", return_value={"pairing_id": "fixture"}) as auth,
            patch.object(main.chrome_extension_service, "context", return_value={}),
        ):
            store_headers = {**self.headers, "X-Mission-Control-Extension-Id": store_id}
            self.assertEqual(200, self.client.get("/api/extension/context", headers=self.headers).status_code)
            self.assertEqual(200, self.client.get("/api/extension/context", headers={**store_headers, "Origin": store_origin}).status_code)
            self.assertEqual(403, self.client.get("/api/extension/context", headers={**self.headers, "Origin": store_origin}).status_code)
            self.assertEqual(401, self.client.get("/api/extension/context", headers={"Origin": store_origin}).status_code)
            self.assertEqual(2, auth.call_count)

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
            {**self.headers, "Origin": self.extension_origin, "X-Mission-Control-Extension-Id": "wrong-id"},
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

    def _isolated_connection_service(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        service = ChromeExtensionService(
            Path(folder.name), main.chrome_extension_service.pipeline_api,
            None, None, None, None,
        )
        service_patch = patch.object(main, "chrome_extension_service", service)
        service_patch.start()
        self.addCleanup(service_patch.stop)
        return service

    def test_retired_code_routes_do_not_invalidate_existing_pairings(self):
        service = self._isolated_connection_service()
        token = "A" * 43
        pairing_id = "b" * 32
        origin = "http://127.0.0.1:8050"
        service.pairings_path.parent.mkdir(parents=True, exist_ok=True)
        service.pairings_path.write_text(json.dumps({
            "version": 1,
            "codes": {"expired": {"code_hash": hashlib.sha256(b"12345678").hexdigest()}},
            "pairings": {pairing_id: {
                "token_hash": hashlib.sha256(token.encode("ascii")).hexdigest(),
                "app_origin": origin,
                "revoked_at": None,
            }},
        }), encoding="utf-8")

        retired_code = self.client.post("/api/extension/pairing-codes", headers={
            "Origin": origin, "X-Requested-With": "Mission-Control",
        })
        retired_exchange = self.client.post("/api/extension/pair", headers=self.headers, json={"code": "12345678"})
        self.assertIn(retired_code.status_code, (404, 405))
        self.assertIn(retired_exchange.status_code, (404, 405))

        auth = {**self.headers, "Authorization": f"Bearer {token}"}
        status_path = f"/api/extension/connection-requests/{pairing_id}/status"
        self.assertEqual({"status": "approved", "app_origin": origin}, self.client.post(status_path, headers=auth).json())
        self.assertEqual({"revoked": True}, self.client.delete("/api/extension/connection", headers=auth).json())
        self.assertEqual({"status": "ended"}, self.client.post(status_path, headers=auth).json())

    def test_connection_only_grants_access_after_explicit_local_approval(self):
        service = self._isolated_connection_service()
        base = "/api/extension/connection-requests"
        ext = {"X-Mission-Control-Extension-Id": main.CHROME_EXTENSION_ID}
        local = {"Origin": "http://127.0.0.1:8050", "X-Requested-With": "Mission-Control"}
        self.assertEqual(403, self.client.post(base).status_code)
        created = self.client.post(base, headers=ext)
        self.assertEqual(201, created.status_code)
        self.assertEqual("no-store", created.headers["Cache-Control"])
        request_id, token = created.json()["request_id"], created.json()["token"]
        endpoint = f"{base}/{request_id}"
        auth = {**ext, "Authorization": f"Bearer {token}"}
        self.assertEqual({"status": "pending"}, self.client.post(f"{endpoint}/status", headers=auth).json())
        wrong_auth = {**ext, "Authorization": "Bearer " + "x" * 43}
        self.assertEqual({"status": "ended"}, self.client.post(f"{endpoint}/status", headers=wrong_auth).json())
        self.assertIsNone(service.authenticate(token))
        self.assertEqual(200, self.client.get(endpoint, headers=local).status_code)
        self.assertEqual(403, self.client.post(f"{endpoint}/decision", headers={"Origin": local["Origin"]}, json={"allow": True}).status_code)
        self.assertEqual(403, self.client.post(f"{endpoint}/decision", headers={**local, "Sec-Fetch-Site": "cross-site"}, json={"allow": True}).status_code)
        self.assertIsNone(service.authenticate(token))

        decision = self.client.post(f"{endpoint}/decision", headers=local, json={"allow": True})
        self.assertEqual({"status": "approved"}, decision.json())
        self.assertEqual(404, self.client.post(f"{endpoint}/decision", headers=local, json={"allow": True}).status_code)
        self.assertEqual({"status": "approved", "app_origin": local["Origin"]},
                         self.client.post(f"{endpoint}/status", headers=auth).json())
        self.assertNotIn(token, service.pairings_path.read_text(encoding="utf-8"))
        self.assertTrue(self.client.delete(f"/api/extension/pairings/{request_id}", headers=local).json()["revoked"])
        self.assertEqual({"status": "ended"}, self.client.post(f"{endpoint}/status", headers=auth).json())
        self.assertIsNone(service.authenticate(token))

    def test_disconnect_revokes_only_the_authenticated_browser(self):
        service = self._isolated_connection_service()
        first = service.request_connection("http://127.0.0.1:8050")
        second = service.request_connection("http://127.0.0.1:8050")
        for pairing in (first, second):
            self.assertTrue(service.decide_connection(pairing["request_id"], "http://127.0.0.1:8050", True))
        path = "/api/extension/connection"
        auth = {**self.headers, "Authorization": f"Bearer {first['token']}"}
        self.assertEqual(403, self.client.delete(path, headers={"Authorization": auth["Authorization"]}).status_code)
        self.assertEqual(401, self.client.delete(path, headers={"Origin": self.extension_origin}).status_code)
        self.assertEqual({"revoked": True}, self.client.delete(path, headers=auth).json())
        self.assertIsNone(service.authenticate(first["token"]))
        self.assertEqual(second["request_id"], service.authenticate(second["token"])["pairing_id"])
        self.assertEqual(401, self.client.delete(path, headers=auth).status_code)

    def test_declined_and_expired_requests_do_not_create_pairings(self):
        service = self._isolated_connection_service()
        origin = "http://127.0.0.1:8050"
        declined = service.request_connection(origin)
        self.assertTrue(service.decide_connection(declined["request_id"], origin, False))
        self.assertIsNone(service.authenticate(declined["token"]))
        with patch("backend.services.chrome_extension.CONNECTION_REQUEST_SECONDS", 0):
            expired = service.request_connection(origin)
        self.assertFalse(service.decide_connection(expired["request_id"], origin, True))
        self.assertEqual({"status": "ended"}, service.connection_status(expired["request_id"], expired["token"]))
        self.assertEqual([], service.list_pairings())

    def test_custom_development_origin_controls_approval_and_job_links(self):
        self._isolated_connection_service()
        with patch.dict("os.environ", {"JOB_SEARCH_DEV_UI_ORIGIN": "http://localhost:5180"}):
            result = self.client.post("/api/extension/connection-requests", headers=self.headers).json()
            self.assertEqual("http://localhost:5180", result["approval_origin"])
            endpoint = f"/api/extension/connection-requests/{result['request_id']}"
            headers = {"Origin": "http://127.0.0.1:8050", "X-Requested-With": "Mission-Control"}
            self.assertEqual(404, self.client.post(f"{endpoint}/decision", headers=headers, json={"allow": True}).status_code)
            headers["Origin"] = result["approval_origin"]
            self.assertEqual(200, self.client.post(f"{endpoint}/decision", headers=headers, json={"allow": True}).status_code)
            self.assertEqual(result["approval_origin"], self.client.post(
                f"{endpoint}/status",
                headers={**self.headers, "Authorization": f"Bearer {result['token']}"},
            ).json()["app_origin"])

    def test_non_loopback_host_is_rejected(self):
        with patch.object(main.chrome_extension_service, "authenticate") as auth:
            response = self.client.get("http://remote.example/api/extension/context", headers=self.headers)
        self.assertEqual(403, response.status_code)
        auth.assert_not_called()

    def test_preflight_allows_identity_header_only_for_approved_origin(self):
        headers = {
            "Origin": self.extension_origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,x-mission-control-extension-id",
        }
        allowed = self.client.options("/api/extension/context", headers=headers)
        self.assertEqual(200, allowed.status_code)
        self.assertEqual(self.extension_origin, allowed.headers["access-control-allow-origin"])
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
