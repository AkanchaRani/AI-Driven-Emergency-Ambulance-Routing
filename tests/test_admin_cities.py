"""Privilege boundaries, competing role changes and city-scoped dispatch."""
from concurrent.futures import ThreadPoolExecutor
import unittest
from threading import Barrier

from fastapi.testclient import TestClient

from backend import admin, auth
from backend.main import app
from backend.routing import CITIES
import test_operations
from test_operations import PASSWORD, login
from test_workflow import INCIDENT, legacy_progress_fixture


class AdminCityTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def root(self):
        admin.bootstrap("owner", PASSWORD)
        self.assertEqual(login(self.client, "owner").status_code, 200)

    def test_owner_reviews_pending_registrations(self):
        applicants = ("new-operator", "new-crew", "rejected-applicant")
        with TestClient(app) as guest:
            for name in applicants:
                from test_staff_identity import register_verified
                register_verified(guest, name, "crew" if name == "new-crew" else "dispatcher")
                self.assertEqual(login(guest, name).status_code, 403)
            self.assertEqual(guest.get("/api/auth/accounts").status_code, 401)
        rejected_path = "/api/auth/accounts/rejected-applicant/reject"
        self.assertEqual(self.client.post(rejected_path, json={"current_password": PASSWORD}).status_code, 403)
        self.root()
        self.assertCountEqual(self.client.get("/api/auth/accounts").json(), applicants)
        self.assertEqual(self.client.patch("/api/auth/accounts/new-operator",
                                          json={"role": "dispatcher", "current_password": PASSWORD}).status_code, 204)
        self.assertEqual(self.client.patch("/api/auth/accounts/new-crew",
                                          json={"role": "crew", "unit_id": "MUM-02", "current_password": PASSWORD}).status_code, 204)
        self.assertEqual(self.client.post(rejected_path, json={"current_password": PASSWORD}).status_code, 204)
        self.assertEqual(self.client.post(rejected_path, json={"current_password": PASSWORD}).status_code, 404)
        self.assertEqual(self.client.get("/api/auth/accounts").json(), [])
        events = self.client.get("/api/admin/audit").json()
        self.assertTrue(any(e["action"] == "rejected" and e["actor"] == "owner" for e in events))
        self.assertEqual(self.client.patch("/api/admin/accounts/rejected-applicant", json={
            "role": "administrator", "current_password": PASSWORD}).status_code, 409)
        with TestClient(app) as guest:
            self.assertIn("rejected", login(guest, "rejected-applicant").json()["detail"])
            self.assertEqual(guest.get("/api/state").status_code, 401)
            self.assertEqual(login(guest, "new-operator").json()["role"], "dispatcher")
            self.assertEqual(guest.post("/api/recommend", json=INCIDENT).status_code, 200)
            self.assertEqual(login(guest, "new-crew").json()["role"], "crew")
            self.assertEqual(set(guest.get("/api/state").json()["cities"]), {"mumbai"})
            self.assertEqual(guest.post("/api/recommend", json=INCIDENT).status_code, 403)

    def test_verified_admin_management(self):
        self.root()
        with self.assertRaisesRegex(ValueError, "already"):
            admin.bootstrap("another", PASSWORD)
        with self.assertRaisesRegex(ValueError, "Invalid account role"):
            auth.create_account("another", PASSWORD, "super_admin")
        self.assertEqual(self.client.post("/api/auth/register", json={
            "username": "injected", "password": PASSWORD, "role": "administrator"}).status_code, 422)
        credentials = {"username": "reviewer", "password": PASSWORD, "role": "administrator",
                       "current_password": "incorrect"}
        self.assertEqual(self.client.post("/api/admin/accounts", json=credentials).status_code, 403)
        credentials["current_password"] = PASSWORD
        self.assertEqual(self.client.post("/api/admin/accounts", json=credentials).status_code, 201)
        self.assertEqual(self.client.patch("/api/admin/accounts/owner", json={
            "role": "disabled", "current_password": PASSWORD}).status_code, 409)
        self.assertEqual(self.client.patch("/api/admin/accounts/owner", json={
            "role": "dispatcher", "current_password": PASSWORD}).status_code, 409)
        with TestClient(app) as reviewer:
            self.assertEqual(login(reviewer, "reviewer").status_code, 200)
            self.assertEqual(reviewer.get("/api/auth/accounts").status_code, 200)
            self.assertEqual(reviewer.get("/api/admin/audit").status_code, 403)
            self.assertEqual(reviewer.post("/api/admin/accounts", json=credentials).status_code, 403)
            from test_staff_identity import register_verified
            register_verified(reviewer, "pendingcrew", "crew")
            self.assertEqual(reviewer.patch("/api/auth/accounts/pendingcrew", json={
                "role": "super_admin"}).status_code, 422)
            self.assertEqual(reviewer.patch("/api/auth/accounts/pendingcrew", json={
                "role": "crew", "unit_id": "MUM-02", "current_password": PASSWORD}).status_code, 204)
            self.assertEqual(self.client.patch("/api/admin/accounts/reviewer", json={
                "role": "super_admin", "current_password": PASSWORD}).status_code, 204)
            self.assertEqual(reviewer.get("/api/auth/me").status_code, 401)
        events = self.client.get("/api/admin/audit").json()
        self.assertEqual({event["action"] for event in events}, {"created", "approved", "promoted"})
        self.assertEqual(events[0]["target"], "reviewer")
        self.assertNotIn(PASSWORD, str(events))

    def test_concurrent_self_demotion_preserves_one_super_admin(self):
        self.root()
        self.assertEqual(self.client.post("/api/admin/accounts", json={
            "username": "otherowner", "password": PASSWORD, "current_password": PASSWORD,
            "role": "super_admin"}).status_code, 201)
        with TestClient(app) as second:
            self.assertEqual(login(second, "otherowner").status_code, 200)
            gate = Barrier(2, timeout=10)

            def demote(entry):
                client, username = entry
                gate.wait()
                return client.patch("/api/admin/accounts/" + username, json={
                    "role": "dispatcher", "current_password": PASSWORD}).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                result = list(pool.map(demote, [(self.client, "owner"), (second, "otherowner")]))
        self.assertEqual(sorted(result), [204, 409])

    def test_city_scoped_analysis_and_dispatch(self):
        results = {}
        for city, location in (("delhi", "India Gate District"), ("mumbai", "Harbour District")):
            payload = {**INCIDENT, "city": city, "location": location}
            response = self.client.post("/api/recommend", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            plan = response.json()
            self.assertTrue(plan["units"] and plan["hospitals"])
            for resource in plan["units"] + plan["hospitals"]:
                self.assertEqual(resource["city"], city)
                self.assertGreater(resource["leg"]["eta"], 0)
                self.assertTrue(all(abs(point[0] - CITIES[city]["center"][0]) < .1
                                    for point in resource["leg"]["points"]))
            results[city] = (payload, plan)
        payload, plan = results["delhi"]
        self.assertEqual(self.client.post("/api/recommend", json={**payload, "city": "mumbai"}).status_code, 422)
        self.assertEqual(self.client.post("/api/missions", json={
            **payload, "unit_id": results["mumbai"][1]["units"][0]["id"],
            "hospital_id": plan["hospitals"][0]["id"]}).status_code, 409)
        created = self.client.post("/api/missions", json={
            **payload, "unit_id": plan["units"][0]["id"], "hospital_id": plan["hospitals"][0]["id"]})
        self.assertEqual(created.status_code, 201)
        legacy_progress_fixture(created.json())
        path = "/api/missions/" + created.json()["id"]
        rerouted = self.client.patch(path, json={"action": "reroute", "traffic": "Road closure"})
        self.assertEqual(rerouted.status_code, 200, rerouted.text)
        self.assertEqual(rerouted.json()["city"], "delhi")
        self.assertTrue(all(28 < point[0] < 29 for point in rerouted.json()["leg"]["points"]))
        for _ in range(60):
            progress = self.client.patch(path, json={"action": "advance"}).json()
            if progress["status"] == "Completed":
                break
        self.assertEqual(progress["status"], "Completed")
        auth.create_account("mumbai-crew", PASSWORD, "crew", "MUM-02")
        self.assertEqual(login(self.client, "mumbai-crew").status_code, 200)
        state = self.client.get("/api/state").json()
        self.assertEqual(set(state["cities"]), {"mumbai"})
        self.assertEqual(state["missions"], [])
