import base64
import io
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend import public_portal, store
from backend.main import app
from backend.routing import CITIES
import test_operations
from test_operations import PASSWORD, login
from test_workflow import INCIDENT, legacy_progress_fixture


POINT = CITIES["delhi"]["nodes"][14]
REPORT = {"city": "delhi", "latitude": POINT[0], "longitude": POINT[1],
          "assistance": "Road accident response", "description": "Fictional collision at the junction.",
          "contact": "demo@example.test", "tracking_token": "a" * 64}


class PublicPortalTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def test_multiple_images_and_private_short_tracking(self):
        images = []
        for format in ("JPEG", "PNG", "WEBP"):
            with io.BytesIO() as output:
                Image.new("RGB", (20, 20), "teal").save(output, format=format)
                images.append(base64.b64encode(output.getvalue()).decode())
        with TestClient(app) as guest:
            for invalid in ([images[0]] * 6, ["bm90IGFuIGltYWdl"], ["A" * 262145]):
                self.assertEqual(guest.post("/api/public/reports", json={
                    **REPORT, "photos_base64": invalid}).status_code, 422)
            result = guest.post("/api/public/reports", json={**REPORT, "photos_base64": images})
            self.assertEqual(result.status_code, 201, result.text)
            report_id = result.json()["id"]
            self.assertRegex(report_id, r"^PR-[2-9A-HJ-NP-Z]{6}$")
            path = f"/api/public/queue/{report_id}/photo"
            self.assertEqual(guest.get(path).status_code, 401)
            self.assertEqual(guest.post("/api/public/track", json={"report_id": report_id}).status_code, 422)
            self.assertEqual(guest.post("/api/public/track", json={
                "report_id": report_id, "tracking_token": REPORT["tracking_token"]}).status_code, 200)
            self.assertEqual(guest.post("/api/public/reports", content=b"x" * 3000001).status_code, 413)
        for index in range(3):
            attachment = self.client.get(path, params={"index": index})
            self.assertEqual(attachment.status_code, 200)
            with Image.open(io.BytesIO(attachment.content)) as cleaned:
                self.assertEqual(cleaned.format, "JPEG")
                self.assertFalse(cleaned.getexif())
        self.assertEqual(self.client.get(path, params={"index": 3}).status_code, 404)
        revision, snapshot = store.read()
        legacy_id = "REP-" + "A" * 16
        legacy = snapshot["public_reports"][report_id].copy()
        legacy.pop("photo_count")
        legacy.update(id=legacy_id, photo=images[0])
        snapshot["public_reports"][legacy_id] = legacy
        self.assertTrue(store.write(revision, snapshot))
        self.assertEqual(self.client.get(f"/api/public/queue/{legacy_id}/photo").status_code, 200)
        with TestClient(app) as guest:
            self.assertEqual(guest.post("/api/public/track", json={
                "report_id": legacy_id, "tracking_token": REPORT["tracking_token"]}).status_code, 200)
            second = {**REPORT, "description": "Different fictional test report.", "tracking_token": "b" * 64}
            with patch("backend.public_portal.choice", side_effect=list(report_id[3:] + "222222")):
                result = guest.post("/api/public/reports", json=second)
            self.assertEqual(result.status_code, 201)
            self.assertEqual(result.json()["id"], "PR-222222")

    def test_address_report_is_reviewable_and_corrections_keep_original(self):
        point = [31.2524109, 75.6957101]
        corrected = [31.2533133, 75.703277]
        with TestClient(app) as guest:
            response = guest.post("/api/public/reports", json={
                **REPORT, "latitude": point[0], "longitude": point[1], "location_label": "Law Gate",
                "location_quality": "Approximate", "patient_condition": {"alert": False}})
        self.assertEqual(response.status_code, 201)
        key = response.json()["id"]
        queued = next(item for item in self.client.get("/api/public/queue").json() if item["id"] == key)
        self.assertEqual(queued["point"], point)
        self.assertIs(queued["patient_condition"]["alert"], False)
        payload = {**INCIDENT, "report_id": key, "reviewed_point": point}
        with patch("backend.main.geographic_recommendation", return_value={"severity": "Critical"}) as plan:
            self.assertEqual(self.client.post("/api/recommend", json=payload).status_code, 200)
            self.assertEqual(plan.call_args.args[-1], point)
            url = "/api/public/queue/" + key
            self.assertEqual(self.client.patch(url, json={"decision": "reject"}).status_code, 422)
            correction = self.client.patch(url, json={"decision": "correct_location", "reason": "Confirmed pin",
                                                     "point": corrected})
            self.assertEqual(correction.json()["point"], point)
            self.assertEqual(correction.json()["corrected_point"], corrected)
            self.assertEqual(self.client.post("/api/recommend", json=payload).status_code, 409)
            self.assertEqual(self.client.post("/api/recommend", json={**payload, "reviewed_point": corrected}).status_code, 200)
            self.assertEqual(plan.call_args.args[-1], corrected)

    def test_guest_report_through_review_dispatch_and_completion(self):
        with TestClient(app) as guest:
            routes = guest.get("/api/public/cities").json()
            self.assertNotIn("units", routes["delhi"])
            created = guest.post("/api/public/reports", json=REPORT)
            self.assertEqual(created.status_code, 201, created.text)
            public = created.json()
            self.assertEqual(set(public), {"id", "status", "city", "created_at"})
            self.assertEqual(public["status"], "Pending Review")
            tracking = {"report_id": public["id"], "tracking_token": REPORT["tracking_token"]}
            track = lambda: guest.post("/api/public/track", json=tracking).json()["status"]
            self.assertEqual(track(), "Pending Review")
            self.assertEqual(guest.post("/api/public/track", json={
                **tracking, "tracking_token": "c" * 64}).status_code, 404)
            self.assertEqual(guest.get("/api/public/queue").status_code, 401)
            queued = self.client.get("/api/public/queue").json()[0]
            self.assertEqual(queued["contact"], REPORT["contact"])
            self.assertNotIn("token_hash", queued)
            path = "/api/public/queue/" + public["id"]
            intake = {**INCIDENT, "city": "delhi", "location": "", "report_id": public["id"]}
            self.assertEqual(self.client.post("/api/recommend", json=intake).status_code, 409)
            with patch("backend.main.geographic_recommendation", return_value={"severity": "Critical"}) as modern_review:
                modern = self.client.post("/api/recommend", json={**intake, "reviewed_point": POINT})
                self.assertEqual(modern.status_code, 200)
                self.assertEqual(modern_review.call_args.args[-1], POINT)
            self.assertEqual(self.client.patch(path, json={"decision": "verify"}).status_code, 200)
            self.assertEqual(track(), "Verified")
            plan = self.client.post("/api/recommend", json=intake).json()
            self.assertEqual(plan["scene"], 14)
            self.assertEqual(plan["severity"], "Critical")
            self.assertTrue(plan["units"][0]["leg"]["eta"] > 0)
            self.assertTrue(plan["hospitals"][0]["leg"]["points"])
            assignment = {**intake, "unit_id": plan["units"][0]["id"], "hospital_id": plan["hospitals"][0]["id"]}
            response = self.client.post("/api/missions", json=assignment)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertNotIn(REPORT["contact"], response.text)
            mission = response.json()
            self.assertEqual(track(), "Assignment pending acceptance")
            legacy_progress_fixture(mission)
            self.assertEqual(track(), "Ambulance dispatched")
            self.assertEqual(self.client.post("/api/missions", json=assignment).status_code, 409)
            statuses = set()
            for _ in range(60):
                moved = self.client.patch("/api/missions/" + mission["id"], json={"action": "advance"}).json()
                statuses.add(track())
                if moved["status"] == "Completed":
                    break
            self.assertIn("Transport underway", statuses)
            self.assertIn("Completed", statuses)
            saved = store.read()[1]["public_reports"][public["id"]]
            self.assertNotEqual(saved["token_hash"], tracking["tracking_token"])
            self.assertEqual([event["action"] for event in saved["events"]], ["submitted", "verified", "dispatched"])

    def test_private_tracking_personnel_controlled_journey(self):
        from backend import auth
        with TestClient(app, client=("192.0.2.42", 50000)) as guest, TestClient(app) as crew:
            created = guest.post("/api/public/reports", json=REPORT)
            self.assertEqual(created.status_code, 201, created.text)
            rid = created.json()["id"]
            key = {"report_id": rid, "tracking_token": REPORT["tracking_token"]}
            def track():
                response = guest.post("/api/public/track", json=key)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertEqual(set(response.json()["tracking"]), {"simulated", "ambulance_point", "pickup_point", "hospital", "route", "remaining_km", "eta_minutes", "mission_stage", "updated_at"})
                self.assertNotIn(REPORT["contact"], response.text)
                return response.json()["tracking"]
            self.assertIsNone(track()["ambulance_point"])
            self.assertEqual(self.client.patch("/api/public/queue/" + rid, json={"decision": "verify"}).status_code, 200)
            intake = {**INCIDENT, "city": "delhi", "location": "", "report_id": rid}
            plan = self.client.post("/api/recommend", json=intake).json()
            unit, hospital = plan["units"][0], plan["hospitals"][0]
            response = self.client.post("/api/missions", json={**intake, "unit_id": unit["id"], "hospital_id": hospital["id"], "patient_name": "Private fixture"})
            self.assertEqual(response.status_code, 201, response.text)
            mission = response.json()
            url = "/api/missions/" + mission["id"]
            pending = track()
            self.assertEqual(pending["mission_stage"], "Pending acceptance")
            self.assertEqual(pending["ambulance_point"], mission["position"])
            self.assertEqual(pending["pickup_point"], POINT)
            self.assertEqual(pending["hospital"]["name"], hospital["name"])
            self.assertEqual(pending["route"], {"points": mission["leg"]["points"], "source": mission["leg"]["source"]})
            self.assertIsNone(pending["eta_minutes"])
            self.assertEqual(guest.post("/api/public/track", json={**key, "tracking_token": "0" * 64}).status_code, 404)
            auth.create_account("tracking-crew", PASSWORD, "crew", unit["id"])
            self.assertEqual(login(crew, "tracking-crew").status_code, 200)
            def action(name):
                result = crew.patch(url, json={"action": name})
                self.assertEqual(result.status_code, 200, result.text)
                return result.json()
            action("accept")
            accepted = track()
            self.assertEqual(accepted["mission_stage"], "Accepted")
            self.assertEqual(accepted["ambulance_point"], pending["ambulance_point"])
            self.assertIsNone(accepted["eta_minutes"])
            self.assertEqual(crew.patch(url, json={"action": "advance"}).status_code, 409)
            for start, stop in (("start", "At pickup"), ("start_hospital", "At hospital")):
                started = action(start)
                live = track()
                self.assertEqual(live["eta_minutes"], started["leg"]["eta"])
                self.assertEqual(live["remaining_km"], started["leg"]["km"])
                for _ in range(100):
                    moved = action("advance")
                    if moved["status"] == stop:
                        break
                arrived = track()
                self.assertEqual(arrived["mission_stage"], stop)
                self.assertEqual(arrived["ambulance_point"], moved["position"])
                self.assertEqual(arrived["remaining_km"], 0)
                self.assertEqual(arrived["eta_minutes"], 0)
                self.assertIsNotNone(arrived["updated_at"])
                action("confirm_pickup" if stop == "At pickup" else "confirm_arrival")
                self.assertEqual(track()["mission_stage"], "Pickup Confirmed" if stop == "At pickup" else "Arrival Confirmed")
            action("complete")
            self.assertEqual(track()["mission_stage"], "Completed")
            self.assertIsNone(track()["route"])

    def test_account_isolation_validation_and_duplicate_retry(self):
        with TestClient(app, client=("192.0.2.10", 50000)) as first, TestClient(app) as second:
            for client, name in ((first, "public-one"), (second, "public-two")):
                signup = {"username": name, "email": name + "@example.test"}
                credentials = {"username": name, "password": PASSWORD}
                self.assertEqual(client.post("/api/public/register", json={
                    **signup, "role": "administrator"}).status_code, 422)
                with patch.dict(os.environ, {"EMAIL_PROVIDER": "brevo", "BREVO_API_KEY": "intercepted",
                                             "BREVO_SENDER_EMAIL": "demo@example.test",
                                             "PULSEROUTE_PUBLIC_ORIGIN": "http://localhost:5173"}), patch(
                    "backend.email_verification.send_link", return_value=True
                ) as send:
                    self.assertEqual(client.post("/api/public/register", json=signup).status_code, 201)
                self.assertEqual(client.post("/api/auth/login", json=credentials).status_code, 401)
                token = send.call_args.args[3]
                verify = {"token": token, "password": PASSWORD, "confirmation": PASSWORD}
                self.assertEqual(client.post("/api/public/register/verify", json=verify).status_code, 200)
                self.assertEqual(client.post("/api/public/register/verify", json=verify).status_code, 400)
                self.assertEqual(login(client, name).json()["role"], "public")
                for path in ("/api/state", "/api/public/queue", "/api/activity", "/api/notifications",
                             "/api/help/tickets", "/api/auth/accounts"):
                    self.assertEqual(client.get(path).status_code, 403, path)
            self.assertEqual(first.post("/api/public/reports", json={**REPORT, "latitude": 0}).status_code, 422)
            response = first.post("/api/public/reports", json=REPORT)
            self.assertEqual(response.status_code, 201)
            retry = first.post("/api/public/reports", json=REPORT)
            self.assertEqual(retry.status_code, 200)
            self.assertEqual(retry.json(), response.json())
            duplicate = first.post("/api/public/reports", json={**REPORT, "tracking_token": "b" * 64})
            self.assertEqual(duplicate.status_code, 409)
            owned = first.get("/api/public/my-reports").json()
            self.assertEqual(len(owned), 1)
            entry = dict(owned[0])
            code = entry.pop("tracking_code")
            self.assertEqual(entry, response.json())
            self.assertEqual(first.get("/api/public/my-reports").json()[0]["tracking_code"], code)
            report_id, capability = code.split(".")
            with TestClient(app) as anonymous:
                self.assertEqual(anonymous.get("/api/public/my-reports").status_code, 401)
                tracked = anonymous.post("/api/public/track", json={"report_id": report_id, "tracking_token": capability}).json()
                self.assertEqual({k: v for k, v in tracked.items() if k != "tracking"}, response.json())
                self.assertTrue(tracked["tracking"]["simulated"])
                self.assertTrue(all(v is None for k, v in tracked["tracking"].items() if k != "simulated"))
                self.assertEqual(anonymous.post("/api/public/track", json={"report_id": report_id, "tracking_token": "0"*64}).status_code, 404)
                self.assertEqual(anonymous.post("/api/public/track", json={"report_id": report_id, "tracking_token": REPORT["tracking_token"]}).json(), tracked)
            self.assertNotIn("tracking_code", self.client.get("/api/public/queue").json()[0])
            self.assertEqual(second.get("/api/public/my-reports").json(), [])
            self.assertEqual(first.patch("/api/public/queue/" + response.json()["id"],
                                         json={"decision": "verify"}).status_code, 403)
            rejected = self.client.patch("/api/public/queue/" + response.json()["id"], json={"decision": "reject"})
            self.assertEqual(rejected.json()["status"], "Rejected")
            self.assertEqual(first.get("/api/public/my-reports").json()[0]["status"], "Rejected")

    def test_intake_rate_limit(self):
        with patch.object(public_portal, "time", return_value=6060):
            with TestClient(app) as guest:
                for index in range(12):
                    result = guest.post("/api/public/reports", json={**REPORT, "description": f"Demo report number {index}",
                                       "tracking_token": f"{index:064x}"})
                    self.assertEqual(result.status_code, 201, result.text)
                blocked = guest.post("/api/public/reports", json=REPORT)
                self.assertEqual(blocked.status_code, 429)
                self.assertEqual(blocked.headers["Retry-After"], "540")
