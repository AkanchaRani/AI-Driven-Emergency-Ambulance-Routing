import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import auth, geography, store
from backend.main import app
import test_operations
from test_operations import PASSWORD, login
from test_public_portal import POINT, REPORT
from test_workflow import INCIDENT


class DestinationChangeTests(unittest.TestCase):
    def setUp(self):
        test_operations.OperationsTest.setUp(self)
        self.guest = self.enterContext(TestClient(app))
        self.crew = self.enterContext(TestClient(app))
        hospitals = [
            {"id": "osm-node-1", "name": "Original fixture", "point": [POINT[0]+.003, POINT[1]], "address": "Fixture"},
            {"id": "osm-node-2", "name": "Alternative fixture", "point": [POINT[0]+.006, POINT[1]], "address": "Fixture"},
        ]
        self.original, self.alternative = hospitals
        self.enterContext(patch.object(geography, "discover", return_value=(hospitals, None)))
        self.enterContext(patch.object(geography, "osrm_request", return_value=({"code":"Ok",
            "distances":[[1500]*20]*20,"durations":[[300]*20]*20}, None)))
        self.routes = self.enterContext(patch.object(geography, "road_legs", side_effect=self.route))
        created = self.guest.post("/api/public/reports", json=REPORT)
        self.assertEqual(created.status_code, 201, created.text)
        rid = created.json()["id"]
        self.tracking = {"report_id": rid, "tracking_token": REPORT["tracking_token"]}
        self.assertEqual(self.client.patch("/api/public/queue/"+rid, json={"decision":"verify"}).status_code, 200)
        intake = {**INCIDENT, "report_id": rid, "reviewed_point": POINT}
        response = self.client.post("/api/recommend", json=intake)
        self.assertEqual(response.status_code, 200, response.text)
        unit = response.json()["units"][0]["id"]
        dispatched = self.client.post("/api/missions", json={**intake, "unit_id":unit, "hospital_id":self.original["id"]})
        self.assertEqual(dispatched.status_code, 201, dispatched.text)
        self.mission = dispatched.json()
        self.path = "/api/missions/" + self.mission["id"]
        self.change = self.path + "/destination-change"
        auth.create_account("assigned", PASSWORD, "crew", unit)
        self.assertEqual(login(self.crew, "assigned").status_code, 200)
        self.assertEqual(self.crew.patch(self.path, json={"action":"accept"}).status_code, 200)

    @staticmethod
    def route(points, traffic):
        return [{**geography.leg_metrics(1800, 420, traffic), "points":[list(start),list(end)]}
                for start, end in zip(points, points[1:])]

    def current(self):
        return self.client.get("/api/state").json()["missions"][0]

    def public(self):
        response = self.guest.post("/api/public/track", json=self.tracking)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("fixture reason", response.text)
        self.assertNotIn("destination_changes", response.text)
        return response.json()["tracking"]

    def request_change(self):
        r = self.crew.post(self.change, json={"hospital_id":self.alternative["id"],"reason":"fixture reason"})
        self.assertEqual(r.status_code, 201, r.text)
        return self.change+"/"+r.json()["id"]

    def test_operator_approval_updates_mapped_destination_and_tracking(self):
        options = self.crew.get(self.change+"/options").json()["hospitals"]
        self.assertEqual([h["id"] for h in options], [self.alternative["id"]])
        self.assertEqual(options[0]["road_eta"], 5)
        self.assertEqual(self.crew.post(self.change, json={"hospital_id":self.alternative["id"],"reason":"  "}).status_code, 422)
        path = self.request_change()
        self.assertEqual(self.crew.post(self.change, json={"hospital_id":self.alternative["id"],"reason":"duplicate"}).status_code, 409)
        self.assertEqual(self.public()["hospital"]["name"], self.original["name"])
        self.assertEqual(self.crew.patch(path, json={"decision":"approve"}).status_code, 403)
        self.assertEqual(self.guest.patch(path, json={"decision":"approve"}).status_code, 401)
        inbox = self.client.get("/api/notifications").json()
        self.assertTrue(any("fixture reason" in e["message"] and self.original["name"] in e["message"]
                            and self.alternative["name"] in e["message"] for e in inbox))
        before = self.current()
        with patch.object(geography, "road_legs", return_value=None):
            self.assertEqual(self.client.patch(path, json={"decision":"approve"}).status_code, 503)
        self.assertEqual(self.current(), before)
        approved = self.client.patch(path, json={"decision":"approve"})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["decided_by"], "operator")
        after = self.current()
        for key in ("status", "unit", "position", "leg"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after["hospital"]["id"], self.alternative["id"])
        self.assertEqual(after["route_history"][-1]["decision"], "Approved destination change")
        self.assertEqual(self.crew.get("/api/state").json()["missions"][0]["hospital"]["id"], self.alternative["id"])
        self.assertEqual(self.public()["hospital"]["name"], self.alternative["name"])
        self.assertEqual(self.public()["planned_hospital_leg"]["km"], 1.8)
        with store.connection() as (conn, p):
            self.assertEqual(conn.execute(f"SELECT ambulance_id,hospital_id FROM srs_assignments WHERE request_id={p}",
                                         (after["id"],)).fetchone(), (before["unit"]["id"], self.alternative["id"]))
        unit = next(u for u in self.client.get("/api/state").json()["units"] if u["id"]==before["unit"]["id"])
        self.assertFalse(unit["available"])
        self.assertEqual(self.client.patch(path, json={"decision":"approve"}).status_code, 409)

    def test_rejection_and_cancellation_keep_existing_destination(self):
        path = self.request_change()
        self.assertEqual(self.client.patch(path, json={"decision":"reject"}).json()["status"], "Rejected")
        self.assertEqual(self.current()["hospital"]["id"],self.original["id"])
        path = self.request_change()
        self.assertEqual(self.client.patch(self.path, json={"action":"cancel"}).status_code, 200)
        self.assertEqual(self.client.patch(path, json={"decision":"approve"}).status_code, 409)
        self.assertEqual(self.current()["destination_changes"][-1]["status"], "Closed")
        self.assertEqual(self.public()["hospital"]["name"], self.original["name"])

    def test_concurrent_requests_and_moving_hospital_leg(self):
        barrier = Barrier(2)

        def discover(_):
            barrier.wait(timeout=10)
            return [self.original, self.alternative], None

        def request(_):
            return self.crew.post(self.change, json={"hospital_id":self.alternative["id"],"reason":"fixture reason"})

        with patch.object(geography, "discover", side_effect=discover), ThreadPoolExecutor(2) as workers:
            results = list(workers.map(request, range(2)))
        self.assertEqual(sorted(r.status_code for r in results), [201, 409])
        path = self.change+"/"+next(r.json()["id"] for r in results if r.status_code==201)
        self.assertEqual(self.crew.patch(self.path, json={"action":"start"}).status_code, 200)
        for _ in range(100):
            advanced = self.crew.patch(self.path, json={"action":"advance"})
            self.assertEqual(advanced.status_code, 200, advanced.text)
            if advanced.json()["status"] == "At pickup":
                break
        self.assertEqual(advanced.json()["status"], "At pickup")
        for action in ("confirm_pickup", "start_hospital"):
            result = self.crew.patch(self.path, json={"action":action})
            self.assertEqual(result.status_code, 200, result.text)
        before = self.current()
        self.assertEqual(before["status"], "En route to hospital")
        response = self.client.patch(path, json={"decision":"approve"})
        self.assertEqual(response.status_code, 200, response.text)
        after = self.current()
        self.assertEqual(after["position"], before["position"])
        self.assertEqual(after["status"], before["status"])
        tracking = self.public()
        self.assertEqual(tracking["route"]["points"], [before["position"],self.alternative["point"]])
        self.assertEqual(tracking["remaining_km"], after["leg"]["km"])
        self.assertEqual(tracking["eta_minutes"], after["leg"]["eta"])
