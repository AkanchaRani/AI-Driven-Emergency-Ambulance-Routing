import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import auth, store
from backend.main import app
from backend.models import classify
from backend.routing import simulated_route
from backend.stability import stabilize
from test_workflow import INCIDENT

PASSWORD = "operations-test-password"


def login(client, username, password=PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


class OperationsTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DB_PATH", Path(folder) / "demo.sqlite3"))
        self.enterContext(patch.object(store, "DATABASE_URL", None))
        self.client = self.enterContext(TestClient(app))
        with store.connection() as (conn, p):
            auth.insert_account(conn, p, "admin", PASSWORD, "administrator", None)
        auth.create_account("operator", PASSWORD, "dispatcher")
        self.assertEqual(login(self.client, "operator").status_code, 200)

    def test_resource_edits_and_persistence(self):
        unit = {"id": "AMB-05", "node": 22, "advanced": True, "in_service": False}
        hospital = {"id": "H-05", "name": "Test hospital", "node": 21,
                    "beds": 3, "facilities": ["Emergency", "ICU", "Trauma"]}
        self.assertEqual(self.client.post("/api/units", json=unit).status_code, 403)
        self.assertEqual(login(self.client, "admin").status_code, 200)
        self.assertEqual(self.client.post("/api/units", json=unit).status_code, 201)
        self.assertEqual(self.client.post("/api/units", json=unit).status_code, 409)
        self.assertEqual(self.client.post("/api/hospitals", json=hospital).status_code, 201)
        self.assertEqual(self.client.put("/api/hospitals/H-05", json={**hospital, "beds": 2}).status_code, 200)
        self.assertEqual(self.client.put("/api/units/AMB-05", json={**unit, "node": 99}).status_code, 422)
        with TestClient(app) as restarted:
            self.assertEqual(login(restarted, "operator").status_code, 200)
            state = restarted.get("/api/state").json()
            self.assertFalse(next(u for u in state["units"] if u["id"] == "AMB-05")["available"])
            self.assertEqual(next(h for h in state["hospitals"] if h["id"] == "H-05")["beds"], 2)
        self.assertEqual(self.client.delete("/api/units/AMB-05").status_code, 204)
        self.assertEqual(self.client.delete("/api/hospitals/H-05").status_code, 204)

    def test_registration_crew_scope_and_password(self):
        plan = self.client.post("/api/recommend", json=INCIDENT).json()
        hospital = plan["hospitals"][0]["id"]
        unit1, unit2 = (unit["id"] for unit in plan["units"])
        first = self.client.post("/api/missions", json={
            **INCIDENT, "unit_id": unit1, "hospital_id": hospital, "patient_name": "Fictional patient"}).json()
        second = self.client.post("/api/missions", json={
            **INCIDENT, "unit_id": unit2, "hospital_id": hospital})
        self.assertEqual(second.status_code, 201)
        credentials = {"username": "crew", "password": PASSWORD}
        from test_staff_identity import register_verified
        register_verified(self.client, "crew", "crew")
        self.assertEqual(login(self.client, "crew").status_code, 403)
        approval = {"role": "crew", "unit_id": unit1, "current_password": PASSWORD}
        self.assertEqual(self.client.patch("/api/auth/accounts/crew", json=approval).status_code, 403)
        self.assertEqual(login(self.client, "admin").status_code, 200)
        self.assertEqual(self.client.patch("/api/auth/accounts/crew", json=approval).status_code, 204)
        self.assertEqual(self.client.get("/api/reports").json()["total"], 2)
        self.assertEqual(self.client.delete("/api/units/" + unit1).status_code, 409)
        self.assertEqual(login(self.client, "crew").status_code, 200)
        state = self.client.get("/api/state").json()
        self.assertEqual([mission["id"] for mission in state["missions"]], [first["id"]])
        self.assertEqual(state["missions"][0]["patient"]["name"], "Fictional patient")
        self.assertEqual(self.client.get("/api/reports").status_code, 403)
        events = self.client.get("/api/notifications").json()
        self.assertEqual([event["mission_id"] for event in events], [first["id"]])
        self.assertFalse(events[0]["read"])
        self.assertEqual(self.client.post("/api/notifications/read", json={"ids": [events[0]["id"]]}).status_code, 204)
        self.assertTrue(self.client.get("/api/notifications").json()[0]["read"])
        new_password = "changed-crew-password"
        result = self.client.post("/api/auth/password", json={
            "current_password": PASSWORD, "new_password": new_password})
        self.assertEqual(result.status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(login(self.client, "crew").status_code, 401)
        self.assertEqual(login(self.client, "crew", new_password).status_code, 200)

    def test_concurrent_dispatch_reserves_a_single_unit_and_bed(self):
        plan = self.client.post("/api/recommend", json=INCIDENT).json()
        unit_id = plan["units"][0]["id"]
        hospital_id = plan["hospitals"][0]["id"]
        payload = {**INCIDENT, "unit_id": unit_id, "hospital_id": hospital_id}
        barrier = Barrier(2, timeout=10)
        original = store.write

        def competing_write(revision, snapshot):
            barrier.wait()
            return original(revision, snapshot)

        with patch.object(store, "write", side_effect=competing_write):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: self.client.post("/api/missions", json=payload), range(2)))
        self.assertEqual(sorted(result.status_code for result in results), [201, 409])
        state = self.client.get("/api/state").json()
        self.assertEqual(len(state["missions"]), 1)
        self.assertFalse(next(u for u in state["units"] if u["id"] == unit_id)["available"])
        expected = plan["hospitals"][0]["beds"] - 1
        self.assertEqual(next(h for h in state["hospitals"] if h["id"] == hospital_id)["beds"], expected)

    def test_last_bed_conflict_uses_different_ambulances(self):
        self.assertEqual(login(self.client, "admin").status_code, 200)
        hospital = self.client.get("/api/state").json()["hospitals"][0]
        self.assertEqual(self.client.put("/api/hospitals/" + hospital["id"],
                                        json={**hospital, "beds": 1}).status_code, 200)
        self.assertEqual(login(self.client, "operator").status_code, 200)
        plan = self.client.post("/api/recommend", json=INCIDENT).json()
        barrier = Barrier(2, timeout=10)
        original = store.write

        def competing_write(revision, snapshot):
            barrier.wait()
            return original(revision, snapshot)

        def reserve(unit):
            return self.client.post("/api/missions", json={
                **INCIDENT, "unit_id": unit["id"], "hospital_id": hospital["id"]})

        with patch.object(store, "write", side_effect=competing_write):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(reserve, plan["units"]))
        self.assertEqual(sorted(result.status_code for result in results), [201, 409])
        state = self.client.get("/api/state").json()
        self.assertEqual(next(h for h in state["hospitals"] if h["id"] == hospital["id"])["beds"], 0)
        self.assertEqual(sum(not unit["available"] for unit in state["units"]), 1)

    def test_legacy_account_and_dispatch_upgrade(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(store, "DB_PATH", Path(folder) / "old.sqlite3"):
                store.initialize()
                with store.connection() as (conn, p):
                    conn.execute("CREATE TABLE accounts (username TEXT PRIMARY KEY, role TEXT NOT NULL, "
                                 "salt TEXT NOT NULL, password_hash TEXT NOT NULL)")
                    conn.execute(f"INSERT INTO accounts VALUES ({p}, {p}, {p}, {p})",
                                 ("reviewer", "supervisor", "0" * 32, auth.password_hash(PASSWORD, "0" * 32)))
                    conn.execute(f"UPDATE dispatch_state SET payload={p} WHERE id=1",
                                 ('[{"id":"INC-OLD","status":"Completed","severity":"Stable"}]',))
                with TestClient(app) as upgraded:
                    self.assertEqual(login(upgraded, "reviewer").json()["role"], "supervisor")
                    self.assertEqual(upgraded.get("/api/state").json()["missions"][0]["id"], "INC-OLD")
                    self.assertEqual(upgraded.get("/api/reports").status_code, 403)

    def test_four_levels_and_stability(self):
        cases = [([True, False, False, True], "Low"), ([True, False, False, False], "Moderate"),
                 ([True, False, True, True], "High"), ([False, False, True, True], "Critical")]
        for features, label in cases:
            self.assertEqual(classify(features), label)
        initial = simulated_route(25, 26, "Clear")
        retained, decision = stabilize(initial, simulated_route(25, 26, "Moderate"), "Moderate", None)
        self.assertEqual(decision, "existing route retained")
        self.assertEqual(retained["points"], initial["points"])
        closure = (25, 26)
        selected, decision = stabilize(retained, simulated_route(25, 26, "Road closure", closure),
                                       "Road closure", closure)
        self.assertEqual(decision, "closed segment bypassed")
        self.assertGreater(len(selected["nodes"]), 2)
