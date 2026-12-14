import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import admin, deployment, store
from backend.main import app
from test_operations import PASSWORD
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
        "PULSEROUTE_PUBLIC_SIGNUP": "0",
        "PULSEROUTE_PUBLIC_ORIGIN": "https://demo.example.test",
    })
    def test_hosted_access_and_login_limit(self):
        origin = {"Origin": "https://demo.example.test"}
        creds = {"username": "operator", "password": "operations-test-password"}
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/auth/login", json=creds).status_code, 403)
        for path in ("/api/public/register", "/api/public/register/verify", "/api/help/public/chat"):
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

    def test_hosted_guest_report_and_private_tracking(self):
        from test_public_portal import REPORT
        origin = "https://demo.example.test"
        env = {"PULSEROUTE_HOSTED_DEMO": "1", "PULSEROUTE_PUBLIC_ORIGIN": origin,
               "PULSEROUTE_SECURE_COOKIE": "1"}
        with patch.dict("os.environ", env):
            guest = TestClient(app, base_url=origin, headers={"Origin": origin})
            self.addCleanup(guest.close)
            self.assertEqual(guest.post("/api/public/reports", json=REPORT, headers={"Origin": "https://other.example.test"}).status_code, 403)
            result = guest.post("/api/public/reports", json=REPORT)
            self.assertEqual(result.status_code, 201, result.text)
            report_id = result.json()["id"]
            self.assertRegex(report_id, r"^PR-[2-9A-HJ-NP-Z]{6}$")
            self.assertEqual(guest.post("/api/public/track", json={"report_id": report_id,
                "tracking_token": REPORT["tracking_token"]}).status_code, 200)
            self.assertEqual(guest.post("/api/public/track", json={"report_id": report_id,
                "tracking_token": "b" * 64}).status_code, 404)
            self.assertEqual(guest.get("/api/public/queue").status_code, 401)
            self.assertEqual(guest.post("/api/auth/login", json={"username": "operator", "password": PASSWORD}).status_code, 200)
            self.assertEqual(guest.post("/api/public/reports", json=REPORT).status_code, 403)

    @patch.dict("os.environ", {"PULSEROUTE_HOSTED_DEMO": "1", "PULSEROUTE_SECURE_COOKIE": "1",
                              "PULSEROUTE_PUBLIC_ORIGIN": "https://demo.example.test"})
    def test_hosted_startup_disallows_sqlite(self):
        with self.assertRaisesRegex(RuntimeError, "PostgreSQL"):
            deployment.validate_configuration()

    def test_hosted_verified_signup_and_staff_access(self):
        url = "https://demo.example.test"
        admin.bootstrap("hosted-owner", PASSWORD)
        staff = dict(employee_id="HOSTED-01", full_name="Fictional Dispatcher",
                     organization="Simulation Lab", email="dispatcher@example.test",
                     username="hosted-staff", password=PASSWORD, role="dispatcher")
        with store.connection() as (conn, p):
            conn.execute(f"INSERT INTO staff_registry VALUES ({p},{p},{p},{p},{p},'active')",
                         tuple(staff[k] for k in ("employee_id", "full_name", "organization", "email", "role")))
        env = {"PULSEROUTE_HOSTED_DEMO": "1", "PULSEROUTE_SECURE_COOKIE": "1",
               "PULSEROUTE_PUBLIC_ORIGIN": url, "PULSEROUTE_PUBLIC_SIGNUP": "1",
               "EMAIL_PROVIDER": "brevo", "BREVO_API_KEY": "intercepted",
               "BREVO_SENDER_EMAIL": "sender@example.test"}
        with patch.dict("os.environ", env), patch(
            "backend.email_verification.send_link", return_value=True
        ) as send:
            guest = TestClient(app, base_url=url, headers={"Origin": url})
            owner = TestClient(app, base_url=url, headers={"Origin": url})
            self.addCleanup(guest.close)
            self.addCleanup(owner.close)
            public = {"username": "hosted-public", "email": "public@example.test"}
            self.assertEqual(guest.post("/api/public/register", json=public,
                                       headers={"Origin": "https://other.example.test"}).status_code, 403)
            self.assertEqual(guest.post("/api/public/register", json=public).status_code, 201)
            verify = {"token": send.call_args.args[-1], "password": PASSWORD, "confirmation": PASSWORD}
            credentials = {"username": public["username"], "password": PASSWORD}
            self.assertEqual(guest.post("/api/auth/login", json=credentials).status_code, 401)
            self.assertEqual(guest.post("/api/public/register/verify", json=verify).status_code, 200)
            self.assertEqual(guest.post("/api/auth/login", json=credentials).json()["role"], "public")
            self.assertEqual(guest.get("/api/auth/accounts").status_code, 403)
            self.assertEqual(guest.post("/api/auth/logout").status_code, 204)
            self.assertEqual(guest.get("/api/auth/me").status_code, 401)
            self.assertEqual(guest.post("/api/auth/register", json={**staff, "role": "super_admin"}).status_code, 422)
            self.assertEqual(guest.post("/api/auth/register", json=staff).status_code, 201)
            staff_credentials = {"username": staff["username"], "password": PASSWORD}
            pending = guest.post("/api/auth/login", json=staff_credentials)
            self.assertEqual(pending.status_code, 403)
            self.assertIn("Verify your official email", pending.json()["detail"])
            approval = "/api/auth/accounts/" + staff["username"]
            self.assertEqual(owner.post("/api/auth/login", json={"username": "hosted-owner", "password": PASSWORD}).status_code, 200)
            self.assertEqual(owner.patch(approval, json={"role": "dispatcher", "current_password": PASSWORD}).status_code, 409)
            self.assertEqual(guest.post("/api/staff-identity/verify", json={"token": send.call_args.args[-1]}).status_code, 200)
            pending = guest.post("/api/auth/login", json=staff_credentials)
            self.assertEqual(pending.status_code, 403)
            self.assertIn("awaiting administrator approval", pending.json()["detail"])
            self.assertEqual(owner.patch(approval, json={"role": "dispatcher", "current_password": PASSWORD}).status_code, 204)
            self.assertEqual(guest.post("/api/auth/login", json=staff_credentials).json()["role"], "dispatcher")
            self.assertEqual(guest.get("/api/auth/accounts").status_code, 403)
