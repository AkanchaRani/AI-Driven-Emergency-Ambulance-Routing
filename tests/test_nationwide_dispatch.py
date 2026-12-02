import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import geography, store
from backend.main import app
import test_operations
from test_operations import login
from test_workflow import INCIDENT, legacy_progress_fixture


class NationwideDispatchTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp
    point = [23.3441, 85.3096]

    def hospital(self):
        return {"id": "osm-node-1", "name": "Test-only mapped hospital",
                "point": [self.point[0] + .005, self.point[1] + .005]}

    def test_guest_to_temporary_dispatch_with_routing_outage(self):
        lat, lon = self.point
        token = "a" * 64
        with TestClient(app) as guest:
            response = guest.post("/api/public/reports", json={
                "latitude": lat, "longitude": lon, "description": "A fictional nationwide demo report",
                "assistance": "Road accident response", "tracking_token": token})
            self.assertEqual(response.status_code, 201, response.text)
            report_id = response.json()["id"]
            report = self.client.patch("/api/public/queue/" + report_id, json={"decision": "verify"}).json()
            self.assertEqual(report["point"], self.point)
            self.assertIsNone(report["node"])
            payload = {**INCIDENT, "location": "", "report_id": report_id}
            with patch.object(geography, "discover", return_value=([self.hospital()], None)), \
                 patch.object(geography, "osrm_request", return_value=(None, "unavailable")):
                plan = self.client.post("/api/recommend", json=payload).json()
                self.assertFalse(plan["units"])
                payload["temporary_fleet"] = True
                self.assertEqual(self.client.post("/api/geography/temporary-areas", json={"point": self.point}).status_code, 403)
                self.assertFalse(self.client.post("/api/recommend", json=payload).json()["units"])
                login(self.client, "admin")
                self.assertEqual(self.client.post("/api/geography/temporary-areas", json={"point": self.point}).status_code, 201)
                login(self.client, "operator")
                revision, before = store.read()
                plan = self.client.post("/api/recommend", json=payload).json()
                self.assertEqual(store.read()[0], revision)
                self.assertTrue(plan["temporary_fleet"])
                self.assertEqual(len(plan["units"]), 1)  # Critical incidents require ALS.
                self.assertIsNone(plan["hospitals"][0]["leg"]["road_eta"])
                preview = self.client.post("/api/missions/preview", json={
                    **payload, "unit_id": plan["units"][0]["id"], "hospital_id": self.hospital()["id"]})
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.json()["pickup"]["source"], "Simulation fallback")
                self.assertGreater(preview.json()["combined_eta"], 0)
                self.assertEqual(store.read()[0], revision)
                result = self.client.post("/api/missions", json={
                    **payload, "unit_id": plan["units"][0]["id"], "hospital_id": self.hospital()["id"]})
                self.assertEqual(result.status_code, 201, result.text)
                mission = result.json()
                self.assertEqual(mission["city"], "geographic")
                self.assertEqual(mission["leg"]["source"], "Simulation fallback")
                self.assertEqual(store.read()[1]["units"], before["units"])
                separate = self.client.post("/api/recommend", json={
                    **payload, "report_id": None, "point": self.point}).json()
                self.assertFalse(separate["units"])
                legacy_progress_fixture(mission)
                for _ in range(10):
                    current = self.client.patch("/api/missions/" + mission["id"], json={"action": "advance"}).json()
                    if current["status"] == "Completed":
                        break
                self.assertEqual(current["status"], "Completed")
                tracked = guest.post("/api/public/track", json={"report_id": report_id, "tracking_token": token})
                self.assertEqual(tracked.json()["status"], "Completed")

    def test_coordinate_inventory_permission_and_no_hospital_behavior(self):
        unit = {"id": "RAN-99", "point": self.point, "advanced": True, "label": "Ranchi test base"}
        self.assertEqual(self.client.post("/api/units", json=unit).status_code, 403)
        login(self.client, "admin")
        created = self.client.post("/api/units", json=unit)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["city"], "geographic")
        login(self.client, "operator")
        with patch.object(geography, "discover", return_value=([], None)), \
             patch.object(geography, "osrm_request", return_value=(None, "unavailable")):
            payload = {**INCIDENT, "point": self.point, "temporary_fleet": True}
            plan = self.client.post("/api/recommend", json=payload).json()
            self.assertFalse(plan["temporary_fleet"])
            self.assertEqual(plan["units"][0]["id"], unit["id"])
            self.assertEqual(plan["hospitals"], [])
            result = self.client.post("/api/missions", json={
                **payload, "unit_id": unit["id"], "hospital_id": "fabricated"})
            self.assertEqual(result.status_code, 409)


    def test_returns_all_hospitals_across_router_batches(self):
        records = [{"id": f"osm-node-{i}", "point": [self.point[0]+.001*i, self.point[1]]}
                   for i in range(51)]
        with patch.object(geography, "osrm_request", return_value=(None, "unavailable")) as router:
            units, candidates, warning = geography.route_options(self.point, [], records, "Clear")
        self.assertEqual(router.call_count, 2)
        self.assertEqual(len(candidates), 51)
        self.assertFalse(units)
        self.assertEqual(warning, "unavailable")
        self.assertTrue(all(item["leg"]["road_eta"] is None for item in candidates))
