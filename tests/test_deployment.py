import unittest
from unittest.mock import patch

from backend import deployment, store
import test_operations


class HostedDeploymentTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def test_readiness_and_failure(self):
        self.assertEqual(self.client.get("/api/ready").json(), {"status": "ready"})
        with patch.object(store, "connection", side_effect=store.sqlite3.OperationalError("test detail")):
            unavailable = self.client.get("/api/ready")
        self.assertEqual(unavailable.status_code, 503)
        self.assertNotIn("test detail", unavailable.text)

    @patch.dict("os.environ", {
        "PULSEROUTE_HOSTED_DEMO": "1",
        "PULSEROUTE_SECURE_COOKIE": "1",
        "PULSEROUTE_PUBLIC_ORIGIN": "https://demo.example.test",
    })
    def test_hosted_access_and_login_limit(self):
        origin = {"Origin": "https://demo.example.test"}
        creds = {"username": "operator", "password": "operations-test-password"}
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/auth/login", json=creds).status_code, 403)
        for path in ("/api/auth/register", "/api/public/register", "/api/public/reports", "/api/public/extract"):
            self.assertEqual(self.client.post(path, headers=origin, json={}).status_code, 403)
        logged_in = self.client.post("/api/auth/login", headers=origin, json=creds)
        self.assertEqual(logged_in.status_code, 200)
        cookie = logged_in.headers["set-cookie"].lower()
        for flag in ("secure", "httponly", "samesite=strict"):
            self.assertIn(flag, cookie)
        self.assertEqual(logged_in.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get("/api/auth/accounts", cookies=logged_in.cookies).status_code, 401)
        with patch("backend.public_portal.limit", side_effect=deployment.HTTPException(429, "Limited")):
            self.assertEqual(self.client.post("/api/auth/login", headers=origin, json=creds).status_code, 429)

    @patch.dict("os.environ", {"PULSEROUTE_HOSTED_DEMO": "1", "PULSEROUTE_SECURE_COOKIE": "1",
                              "PULSEROUTE_PUBLIC_ORIGIN": "https://demo.example.test"})
    def test_hosted_startup_disallows_sqlite(self):
        with self.assertRaisesRegex(RuntimeError, "PostgreSQL"):
            deployment.validate_configuration()
