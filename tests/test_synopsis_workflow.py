import unittest
from fastapi.testclient import TestClient

from backend import auth, store
from backend.main import app
import test_operations
from test_operations import PASSWORD, login
from test_workflow import INCIDENT, legacy_progress_fixture


class SynopsisWorkflowTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def test_saved_request_assignment_audits_and_relations(self):
        body = {**INCIDENT, "description": "Fictional synopsis exercise",
                "severity_override": {"level": "High", "reason": "Operator reviewed the simulated scenario"}}
        invalid = {**body, "severity_override": {"level": "High", "reason": "  "}}
        self.assertEqual(self.client.post("/api/incidents", json=invalid).status_code, 422)
        response = self.client.post("/api/incidents", json=body)
        self.assertEqual(response.status_code, 201, response.text)
        record = response.json()
        self.assertEqual((record["predicted_severity"], record["severity"]), ("Critical", "High"))
        self.assertEqual(len(record["severity_history"]), 1)
        state = self.client.get("/api/state").json()
        self.assertFalse(state["missions"])
        self.assertEqual([item["id"] for item in state["requests"]], [record["id"]])
        intake = {**body, "request_id": record["id"]}
        self.assertEqual(self.client.post("/api/recommend", json={**intake, "location": "Law Gate"}).status_code, 422)
        plan = self.client.post("/api/recommend", json=intake).json()
        self.assertEqual(plan["severity"], "High")
        self.assertFalse(plan["similar_patterns"]["sample"])
        dispatch = {**intake, "unit_id": plan["units"][0]["id"], "hospital_id": plan["hospitals"][0]["id"]}
        created = self.client.post("/api/missions", json=dispatch)
        self.assertEqual(created.status_code, 201, created.text)
        mission = created.json()
        self.assertEqual(mission["id"], record["id"])
        self.assertEqual(len(mission["severity_history"]), 1)
        self.assertTrue(mission["hospital_history"][0]["selected"])
        self.assertEqual(len(mission["route_history"]), 2)
        self.assertEqual(self.client.post("/api/missions", json=dispatch).status_code, 409)

        path = "/api/missions/" + mission["id"]
        auth.create_account("test-crew", PASSWORD, "crew", mission["unit"]["id"])
        change = {"level": "Critical", "reason": "Updated simulated observations"}
        with TestClient(app) as crew:
            login(crew, "test-crew")
            self.assertEqual(crew.patch(path + "/severity", json=change).status_code, 403)
            view = crew.get("/api/state").json()
            self.assertNotIn("requests", view)
            self.assertNotIn("severity_history", view["missions"][0])
        updated = self.client.patch(path + "/severity", json=change)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["severity_history"][-1]["actor"], "operator")
        self.assertEqual(updated.json()["unit"]["id"], mission["unit"]["id"])
        legacy_progress_fixture(mission)
        route = self.client.patch(path, json={"action": "reroute", "traffic": "Heavy"}).json()
        self.assertEqual(len(route["route_history"]), 3)
        self.assertTrue(route["route_history"][-1]["decision"])
        for _ in range(90):
            moved = self.client.patch(path, json={"action": "advance"}).json()
            if moved["status"] == "Completed":
                break
        self.assertEqual(moved["status"], "Completed")
        match = self.client.post("/api/recommend", json=INCIDENT).json()["similar_patterns"]
        self.assertEqual(match, {"sample": 1, "exact": 1, "severity": {"Critical": 1}, "outcomes": {"Completed": 1}})
        self.assertEqual(self.client.get("/api/reports").status_code, 403)
        login(self.client, "admin")
        report = self.client.get("/api/reports").json()
        self.assertEqual(report["performance"]["pickup"]["sample"], 1)
        self.assertGreater(report["performance"]["pickup"]["mean"], 0)
        self.assertEqual(report["performance"]["transport"]["sample"], 1)
        self.assertEqual(report["hospital_recommendations"][0]["selected"], 1)
        self.assertEqual(report["severity_overrides"], 2)
        with store.connection() as (conn, _):
            self.assertEqual(conn.execute(
                "SELECT status, created_by FROM srs_requests").fetchone(), ("Completed", "operator"))
            self.assertEqual(conn.execute("SELECT count(*) FROM srs_assignments").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM srs_routes").fetchone()[0], 4)
            self.assertGreater(conn.execute("SELECT count(*) FROM srs_notifications").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
