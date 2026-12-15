"""Staff identity API regression fixtures using intercepted delivery."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import admin
from backend.main import app
import test_operations
from test_operations import PASSWORD, login


def register_verified(client, name, role):
    from backend import store
    fixture = dict(employee_id=name, full_name="Fictional Person", organization="Simulation Lab",
                   email=name+"@example.test", role=role)
    with store.connection() as (conn, p):
        conn.execute(f"INSERT INTO staff_registry VALUES ({p},{p},{p},{p},{p},'active')",
                     (name.upper(), fixture["full_name"], fixture["organization"], fixture["email"], role))
    with patch("backend.email_verification.configured", return_value=True), patch(
            "backend.email_verification.send_link", return_value=True) as send:
        result = client.post("/api/auth/register", json={**fixture, "username": name, "password": PASSWORD})
        assert result.status_code == 201, result.text
        result = client.post("/api/staff-identity/verify", json={"token": send.call_args.args[-1]})
        assert result.status_code == 200, result.text


class StaffIdentityTests(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def test_registration_gate_and_suspension(self):
        admin.bootstrap("registry-owner", PASSWORD)
        self.assertEqual(login(self.client, "registry-owner").status_code, 200)
        data = dict(employee_id="STAFF-001", full_name="Fictional Person",
                    organization="Simulation Lab", email="crew@example.test", role="crew")
        registry = "/api/staff-identity/registry"
        created = self.client.post(registry, json={**data, "status":"active"})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json(), {"message": "Registry record added."})
        self.assertTrue(any(record["employee_id"] == data["employee_id"] for record in self.client.get(registry).json()))
        account = dict(**data, username="new-crew", password=PASSWORD)
        approve = "/api/auth/accounts/new-crew"
        with TestClient(app) as guest, patch("backend.email_verification.configured", return_value=True), patch(
                "backend.email_verification.send_link", return_value=True) as send:
            self.assertEqual(guest.get(registry).status_code, 401)
            for field, value in [("employee_id","UNKNOWN"),("role","dispatcher"),("organization","Wrong Lab"),("email","wrong@example.test")]:
                self.assertEqual(guest.post("/api/auth/register", json={**account, field:value}).status_code, 400)
            send.assert_not_called()
            self.assertEqual(guest.post("/api/auth/register", json=account).status_code, 201)
            token = send.call_args.args[-1]
            self.assertEqual(guest.post("/api/auth/register", json={**account,"username":"duplicate"}).status_code, 409)
            self.assertEqual(login(guest, "new-crew").status_code, 403)
            self.assertEqual(guest.get("/api/state").status_code, 401)
            assignment = {"role":"crew","unit_id":"AMB-01","current_password":PASSWORD}
            self.assertEqual(self.client.patch(approve, json=assignment).status_code, 409)
            self.assertEqual(guest.post("/api/staff-identity/verify", json={"token":token}).status_code, 200)
            self.assertEqual(guest.post("/api/staff-identity/verify", json={"token":token}).status_code, 400)
            self.assertEqual(login(guest, "new-crew").status_code, 403)
            self.assertEqual(self.client.patch(approve,json={"role":"dispatcher","current_password":PASSWORD}).status_code, 409)
            self.assertEqual(self.client.patch(approve,json=assignment).status_code, 204)
            self.assertEqual(login(guest, "new-crew").json()["unit_id"], "AMB-01")
            self.assertEqual(guest.get("/api/state").status_code, 200)
            self.assertEqual(self.client.patch(registry+"/STAFF-001",json={"status":"suspended"}).status_code, 204)
            self.assertEqual(guest.get("/api/state").status_code, 401)
            self.assertIn(login(guest,"new-crew").status_code, (401,403))
            self.assertEqual(self.client.patch(registry+"/STAFF-001",json={"status":"active"}).status_code, 204)
            self.assertEqual(login(guest,"new-crew").json()["unit_id"], "AMB-01")

    def test_existing_staff_enrollment_preserves_access(self):
        admin.bootstrap("registry-owner", PASSWORD)
        self.assertEqual(login(self.client, "registry-owner").status_code, 200)
        data = dict(employee_id="STAFF-002", full_name="Existing Fictional Operator",
                    organization="Simulation Lab", email="operator@example.test", role="dispatcher")
        registry = "/api/staff-identity/registry"
        self.assertEqual(self.client.post(registry, json={**data,"status":"active"}).status_code, 201)
        with TestClient(app) as staff, patch("backend.email_verification.configured", return_value=True), patch(
                "backend.email_verification.send_link", return_value=True) as send:
            self.assertEqual(login(staff, "operator").status_code, 200)
            self.assertEqual(staff.post("/api/staff-identity/enroll",
                json={**data,"current_password":"wrong"}).status_code, 403)
            self.assertEqual(staff.post("/api/staff-identity/enroll",
                json={**data,"current_password":PASSWORD}).status_code, 200)
            record = self.client.get(registry).json()[0]
            self.assertEqual((record["verified"],record["legacy"],record["account_role"]), (0,1,"dispatcher"))
            self.assertEqual(staff.get("/api/state").status_code, 200)
            self.assertEqual(staff.post("/api/staff-identity/verify",json={"token":send.call_args.args[-1]}).status_code, 200)
            self.assertEqual(self.client.get(registry).json()[0]["verified"], 1)
