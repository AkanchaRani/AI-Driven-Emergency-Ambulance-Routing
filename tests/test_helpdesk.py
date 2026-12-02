import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import auth, geocode
from backend.main import app
import test_operations
from test_operations import PASSWORD, login
from test_workflow import INCIDENT, legacy_progress_fixture


class HelpCenterTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def test_articles_ticket_visibility_and_reply(self):
        query = self.client.get("/api/help/articles", params={"q": "eta"}).json()
        self.assertEqual([article["id"] for article in query], ["maps"])
        ticket = self.client.post("/api/help/tickets", json={
            "category": "Technical", "subject": "Map preview issue", "description": "Demo map did not load."
        })
        self.assertEqual(ticket.status_code, 201)
        path = "/api/help/tickets/" + ticket.json()["id"]
        reply = {"status": "Resolved", "reply": "Choose the simulation map."}
        self.assertEqual(self.client.patch(path, json=reply).status_code, 403)
        auth.create_account("other-user", PASSWORD, "crew", "MUM-02")
        with TestClient(app) as guest:
            self.assertEqual(guest.get("/api/help/tickets").status_code, 401)
            login(guest, "other-user")
            self.assertEqual(guest.get("/api/help/tickets").json(), [])
            self.assertNotIn("dispatch", [a["id"] for a in guest.get("/api/help/articles").json()])
        login(self.client, "admin")
        self.assertEqual(self.client.get("/api/help/tickets").json()[0]["subject"], "Map preview issue")
        self.assertEqual(self.client.patch(path, json=reply).status_code, 204)
        login(self.client, "operator")
        self.assertEqual(self.client.get("/api/help/tickets").json()[0]["reply"], reply["reply"])
        self.assertEqual(self.client.get("/api/help/tickets").json()[0]["status"], reply["status"])

    def test_gemini_failover_and_only_static_content_leaves_backend(self):
        message = {"question": "ETA kya hai? My account and patient name is Private Example."}
        request = httpx.Request("POST", "https://example.test")
        success = httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ETA is an estimate."}]}}]},
                                 request=request)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-key"}), \
             patch("backend.helpdesk.httpx.post", return_value=success) as post:
            result = self.client.post("/api/help/chat", json=message).json()
            self.assertEqual(result["source"], "gemini")
            outbound = post.call_args.kwargs
            self.assertIn("Hinglish", str(outbound["json"]))
            self.assertIn("dispatcher", str(outbound["json"]))
            self.assertNotIn("Private Example", str(outbound["json"]))
            self.assertNotIn("operator", str(outbound["json"]))
            self.assertEqual(outbound["headers"]["x-goog-api-key"], "fixture-key")
            for status, reason in [(429, "rate_limited"), (500, "unavailable"), (403, "invalid_key")]:
                post.return_value = httpx.Response(status, request=request)
                result = self.client.post("/api/help/chat", json=message).json()
                self.assertEqual((result["source"], result["fallback_reason"]), ("help", reason))
            post.side_effect = httpx.ReadTimeout("timed out")
            self.assertEqual(self.client.post("/api/help/chat", json=message).json()["fallback_reason"], "timeout")
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            self.assertEqual(self.client.post("/api/help/chat", json=message).json()["fallback_reason"], "disabled")

    def test_offline_context_cycles_english_and_hinglish(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            def ask(question, previous=None):
                context = {"topic": previous["topic"], "turn": previous["turn"],
                           "previous_language": previous["language"]} if previous else {}
                return self.client.post("/api/help/chat", json={"question": question, **context}).json()

            english = ask("What does ETA mean?")
            second = ask("And then?", english)
            third = ask("Explain more", second)
            self.assertEqual([item["turn"] for item in (english, second, third)], [0, 1, 2])
            self.assertEqual(len({item["answer"] for item in (english, second, third)}), 3)
            self.assertIn("pickup", second["answer"])
            hindi = ask("ETA kya hai?")
            continued = ask("phir kya?", hindi)
            more = ask("और समझाओ", continued)
            self.assertEqual([item["language"] for item in (hindi, continued, more)], ["hi"] * 3)
            self.assertEqual(len({item["answer"] for item in (hindi, continued, more)}), 3)
            change = ask("Where is my password?", more)
            self.assertEqual(change["topic"], "security")
            self.assertEqual(change["turn"], 0)


    def test_project_topics_and_record_permissions(self):
        reference = "REP-" + "A" * 16
        auth.create_account("public-owner", PASSWORD, "public")
        auth.create_account("public-stranger", PASSWORD, "public")
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            def chat(client, question, **context):
                return client.post("/api/help/chat", json={"question": question, **context})

            first = chat(self.client, "How does Dijkstra choose a path?").json()
            self.assertEqual(first["topic"], "routing")
            self.assertIn("backend/routing.py", first["source_label"])
            follow = chat(self.client, "Phir kya?", topic="routing", turn=0, previous_language="en").json()
            self.assertEqual((follow["turn"], follow["language"]), (1, "hi"))
            self.assertIn("edge cost", follow["answer"])
            hospital = chat(self.client, "अस्पताल ICU recommendation kaise milti hai?").json()
            self.assertEqual(hospital["topic"], "hospital-choice")

        snapshot = {"missions": [], "public_reports": {reference: {
            "id": reference, "status": "Pending Review", "owner": "public-owner", "city": "delhi",
            "created_at": "2026-01-01", "description": "Fixture private description"}}}
        with patch("backend.helpdesk.store.read", return_value=(1, snapshot)), \
             patch("backend.helpdesk.httpx.post") as external:
            login(self.client, "public-owner")
            result = chat(self.client, f"What is the status of {reference}?").json()
            self.assertEqual(result["source"], "report")
            self.assertIn("Pending Review", result["answer"])
            self.assertNotIn("Fixture private description", str(result))
            local = chat(self.client, "And then?", context_report_id=reference, turn=0).json()
            self.assertEqual(local["source"], "report")
            self.assertEqual(chat(self.client, "Show INC-123ABC").status_code, 404)
            login(self.client, "public-stranger")
            self.assertEqual(chat(self.client, "And then?", context_report_id=reference, turn=0).status_code, 404)
            external.assert_not_called()

    def test_map_pin_resolves_only_in_selected_city(self):
        from backend.routing import CITIES

        for city, node in (("phagwara", 25), ("delhi", 14), ("mumbai", 20)):
            response = self.client.post("/api/recommend", json={**INCIDENT, "city":city, "location":"", "pin_node":node})
            self.assertEqual(response.status_code, 200, response.text)
            plan = response.json()
            self.assertEqual(plan["scene"], node)
            self.assertTrue(all(item["city"] == city for item in plan["units"] + plan["hospitals"]))
            self.assertEqual(plan["units"][0]["leg"]["points"][-1], CITIES[city]["nodes"][node])
        self.assertEqual(self.client.post("/api/recommend", json={
            **INCIDENT, "city": "delhi", "pin_node": 52}).status_code, 422)

    def test_incident_summary_and_activity_are_role_scoped(self):
        plan = self.client.post("/api/recommend", json=INCIDENT).json()
        unit_id = plan["units"][0]["id"]
        mission = self.client.post("/api/missions", json={
            **INCIDENT, "unit_id": unit_id, "hospital_id": plan["hospitals"][0]["id"],
            "patient_name": "Example Person", "patient_contact": "5550100", "notes": "Private note"
        }).json()
        mission_id = mission["id"]
        path = "/api/missions/" + mission_id
        legacy_progress_fixture(mission)
        self.assertEqual(self.client.patch(path, json={"action": "advance"}).status_code, 200)
        auth.create_account("assigned", PASSWORD, "crew", unit_id)
        auth.create_account("unassigned", PASSWORD, "crew", "MUM-02")
        body = {"question": "Explain this incident", "incident_id": mission_id}
        with TestClient(app) as crew, patch("backend.helpdesk.httpx.post") as external:
            self.assertEqual(crew.post("/api/help/chat", json=body).status_code, 401)
            login(crew, "unassigned")
            self.assertEqual(crew.post("/api/help/chat", json=body).status_code, 404)
            self.assertEqual(crew.get("/api/activity").json(), [])
            self.assertEqual(crew.get("/api/notifications").json(), [])
            login(crew, "assigned")
            answer = crew.post("/api/help/chat", json=body).json()
            self.assertEqual(answer["source"], "incident")
            self.assertNotIn("Example Person", answer["answer"])
            self.assertNotIn("5550100", answer["answer"])
            self.assertNotIn("Private note", answer["answer"])
            self.assertEqual(len(crew.get("/api/notifications").json()), 1)
            self.assertEqual(len(crew.get("/api/activity").json()), 2)
            external.assert_not_called()

    def test_public_map_search_and_reverse_are_city_scoped(self):
        with TestClient(app) as guest, patch.dict(os.environ, {"GEOCODER_URL": ""}):
            config = guest.get("/api/public/map/config").json()
            self.assertFalse(config["geocoder_configured"])
            self.assertIn("{z}", config["street_tiles"]["url"])
            local = guest.post("/api/public/map/search", json={"city":"delhi", "query":"India Gate"}).json()
            self.assertEqual(local["results"][0]["label"], "India Gate District, Delhi")
            outside = guest.post("/api/public/map/search", json={"city":"mumbai", "query":"India Gate"}).json()
            self.assertEqual(outside["results"], [])
        with TestClient(app) as guest, patch.dict(os.environ, {
            "GEOCODER_URL": "https://geocoder.example.test", "GEOCODER_USER_AGENT": "PulseRoute test"
        }), patch.object(geocode, "next_request", 0.0), patch.dict(geocode.cache, clear=True), \
             patch("backend.geocode.httpx.get") as fetch:
            request = httpx.Request("GET","https://geocoder.example.test")
            fetch.return_value = httpx.Response(200, json=[
                {"lat":"28.61","lon":"77.21","display_name":"Demo Road, Delhi"},
                {"lat":"19.07","lon":"72.87","display_name":"Other Road, Mumbai"}
            ], request=request)
            result = guest.post("/api/public/map/search", json={"city":"delhi", "query":"Demo Road"}).json()
            self.assertEqual([place["label"] for place in result["results"]], ["Demo Road, Delhi"])
            self.assertEqual(fetch.call_args.kwargs["params"]["bounded"], 1)
            geocode.next_request = 0
            fetch.return_value = httpx.Response(200, json={"display_name":"Demo Road, New Delhi"},request=request)
            payload={"city":"delhi","latitude":28.610012,"longitude":77.210045}
            reverse = guest.post("/api/public/map/reverse", json=payload)
            self.assertEqual(reverse.json()["label"], "Demo Road, New Delhi")
            self.assertEqual(fetch.call_args.kwargs["params"]["lat"], 28.61)
            self.assertEqual(reverse.headers["cache-control"], "no-store")
            self.assertEqual(guest.post("/api/public/map/reverse", json={**payload,"city":"mumbai"}).status_code,422)
            self.assertEqual(fetch.call_count,2)

    def test_geocoder_local_cache_limit_and_public_endpoint_exclusion(self):
        with patch.dict(os.environ, {"GEOCODER_URL": "https://nominatim.openstreetmap.org",
                                    "GEOCODER_USER_AGENT": "PulseRoute Test"}), patch("backend.geocode.httpx.get") as fetch:
            local = self.client.post("/api/maps/search", json={"query":"Delhi"}).json()
            self.assertEqual(local["results"][0]["city"], "delhi")
            self.client.post("/api/maps/search", json={"query":"Unknown Road"})
            fetch.assert_not_called()
        with patch.dict(os.environ, {"GEOCODER_URL": "https://geocoder.example.test",
                                    "GEOCODER_USER_AGENT": "PulseRoute Test"}), \
             patch.object(geocode, "next_request", 0.0), patch.dict(geocode.cache, clear=True), \
             patch("backend.geocode.httpx.get") as fetch:
            fetch.return_value = httpx.Response(200, json=[
                {"lat":"28.6","lon":"77.2","display_name":"A Demo Road"}
            ], request=httpx.Request("GET","https://geocoder.example.test"))
            first = self.client.post("/api/maps/search", json={"query":"A Demo Road"}).json()
            self.assertEqual(first["results"][0]["point"], [28.6, 77.2])
            self.assertEqual(self.client.post("/api/maps/search", json={"query":"a demo road"}).json(), first)
            self.assertEqual(self.client.post("/api/maps/search", json={"query":"Another Road"}).json()["warning"],
                             "rate_limited")
            self.assertEqual(fetch.call_count, 1)
