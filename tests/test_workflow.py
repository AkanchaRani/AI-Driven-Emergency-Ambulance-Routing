import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

from fastapi.testclient import TestClient

from backend import auth, store
from backend.main import app
from backend.routing import route, simulated_route

INCIDENT = dict(location="LPU Main Gate", category="Road accident", traffic="Clear",
                alert=False, breathing_issue=False, bleeding=True, mobility=False, observations_reviewed=True)


def legacy_progress_fixture(mission):
    # Existing pre-5A missions must still support historical progression and completion.
    revision, snapshot = store.read()
    saved = next(m for m in snapshot["missions"] if m["id"] == mission["id"])
    assert saved["status"] == "Pending acceptance"
    saved.pop("crew_controlled", None)
    saved["status"] = "En route to scene"
    assert store.write(revision, snapshot)


class WorkflowTest(unittest.TestCase):
    def test_dispatch_through_hospital_and_release(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(store, "DB_PATH", Path(folder) / "test.sqlite3"), \
                 patch.object(store, "DATABASE_URL", None), TestClient(app) as client:
                auth.create_account("dispatch", "workflow-test-password", "dispatcher")
                login = client.post("/api/auth/login", json={
                    "username": "dispatch", "password": "workflow-test-password"})
                self.assertEqual(login.status_code, 200)
                response = client.post("/api/recommend", json=INCIDENT)
                self.assertEqual(response.status_code, 200)
                plan = response.json()
                self.assertEqual(plan["severity"], "Critical")
                self.assertTrue(all(u["advanced"] for u in plan["units"]))
                self.assertTrue(all("Trauma" in h["facilities"] and h["beds"] > 0 for h in plan["hospitals"]))
                unit, hospital = plan["units"][0], plan["hospitals"][0]
                payload = {**INCIDENT, "unit_id": unit["id"], "hospital_id": hospital["id"]}
                response = client.post("/api/missions", json=payload)
                self.assertEqual(response.status_code, 201)
                mission = response.json()
                self.assertEqual(client.post("/api/missions", json=payload).status_code, 409)
                legacy_progress_fixture(mission)
                path = "/api/missions/" + mission["id"]
                changed = client.patch(path, json={"action": "reroute", "traffic": "Road closure"}).json()
                self.assertTrue(changed["closure"])
                self.assertNotEqual(changed["leg"]["nodes"], mission["leg"]["nodes"])
                self.assertEqual(changed["position"], mission["position"])
                saw_transport = False
                for _ in range(60):
                    changed = client.patch(path, json={"action": "advance"}).json()
                    saw_transport |= changed["status"] == "En route to hospital"
                    if changed["status"] == "Completed":
                        break
                self.assertTrue(saw_transport)
                self.assertEqual(changed["status"], "Completed")
                state = client.get("/api/state").json()
                self.assertTrue(next(u for u in state["units"] if u["id"] == unit["id"])["available"])
                self.assertEqual(next(h for h in state["hospitals"]
                                      if h["id"] == hospital["id"])["beds"], hospital["beds"])
                self.assertEqual(client.patch(path, json={"action": "advance"}).status_code, 409)

    def test_session_and_administrator_permissions(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(store, "DB_PATH", Path(folder) / "test.sqlite3"), \
                 patch.object(store, "DATABASE_URL", None), TestClient(app) as client:
                with store.connection() as (conn, p):
                    auth.insert_account(conn, p, "review", "workflow-test-password", "administrator", None)
                self.assertEqual(client.get("/api/state").status_code, 401)
                self.assertEqual(client.post("/api/recommend", json=INCIDENT).status_code, 401)
                credentials = {"username": "REVIEW", "password": "wrong password"}
                self.assertEqual(client.post("/api/auth/login", json=credentials).status_code, 401)
                credentials["password"] = "workflow-test-password"
                response = client.post("/api/auth/login", json=credentials)
                self.assertEqual(response.status_code, 200)
                self.assertIn("HttpOnly", response.headers["set-cookie"])
                self.assertEqual(client.get("/api/auth/me").json()["role"], "administrator")
                self.assertEqual(client.get("/api/state").status_code, 200)
                self.assertEqual(client.post("/api/recommend", json=INCIDENT).status_code, 403)
                self.assertEqual(client.post("/api/missions", json={
                    **INCIDENT, "unit_id": "unit", "hospital_id": "hospital"}).status_code, 403)
                self.assertEqual(client.patch("/api/missions/example", json={
                    "action": "advance"}).status_code, 403)
                token = client.cookies.get(auth.COOKIE)
                with patch("backend.auth.time", return_value=auth.time() + auth.SESSION_SECONDS + 1):
                    self.assertEqual(client.get("/api/auth/me").status_code, 401)
                self.assertEqual(client.post("/api/auth/logout").status_code, 204)
                client.cookies.set(auth.COOKIE, token)
                self.assertEqual(client.get("/api/auth/me").status_code, 401)

    def test_route_avoids_closed_segment(self):
        result = simulated_route(25, 26, "Road closure", (25, 26))
        self.assertGreater(len(result["nodes"]), 2)
        self.assertNotIn([25, 26], [sorted(edge) for edge in zip(result["nodes"], result["nodes"][1:])])

    def test_osrm_conversion_and_fallback(self):
        response = Mock()
        response.json.return_value = {"routes": [{"distance": 1400, "duration": 132,
            "geometry": {"coordinates": [[75.7, 31.2], [75.71, 31.21]]}}]}
        with patch.dict("os.environ", {"OSRM_URL": "https://demo.invalid"}):
            with patch("backend.routing.httpx.get", return_value=response):
                result = route(25, 26, "Clear")
                self.assertEqual(result["source"], "OSRM")
                self.assertEqual(result["points"][0], [31.2, 75.7])
                self.assertEqual(result["km"], 1.4)
                self.assertEqual(result["base"], 2.2)
            with patch("backend.routing.httpx.get", side_effect=httpx.ConnectError("offline")):
                self.assertEqual(route(25, 26, "Clear")["source"], "Simulation")


if __name__ == "__main__":
    unittest.main()
