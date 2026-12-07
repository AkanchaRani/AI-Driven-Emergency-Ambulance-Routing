"""Authenticated assistant tests using the isolated mapped-dispatch fixture."""
import unittest
from unittest.mock import patch

from backend import auth, store
import test_destination_change
from test_operations import PASSWORD, login


class AssistantCurrentFactsTest(unittest.TestCase):
    setUp = test_destination_change.DestinationChangeTests.setUp
    route = staticmethod(test_destination_change.DestinationChangeTests.route)

    def test_fresh_destination_and_permissions_across_roles(self):
        report_id = self.tracking["report_id"]
        incident_id = self.mission["id"]
        auth.create_account("report-owner", PASSWORD, "public")
        auth.create_account("other-public", PASSWORD, "public")
        auth.create_account("other-unit", PASSWORD, "crew", "MUM-02")
        revision, snapshot = store.read()
        snapshot["public_reports"][report_id]["owner"] = "report-owner"
        self.assertTrue(store.write(revision, snapshot))

        def chat(client, question, **payload):
            return client.post("/api/help/chat", json={"question": question, **payload})

        def answer(client, question, **payload):
            response = chat(client, question, **payload)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["answer"]

        with patch("backend.helpdesk.gemini") as provider:
            original = answer(self.crew, "What is the current destination?", selected_incident_id=incident_id)
            self.assertIn("Original fixture", original)
            self.assertIn("Reserved", original)
            self.assertIn("ETA is unavailable", original)
            request = self.crew.post(self.change, json={"hospital_id":self.alternative["id"],"reason":"private test reason"})
            self.assertEqual(request.status_code, 201)
            proposal = self.change+"/"+request.json()["id"]
            self.assertIn("Original fixture", answer(self.client, f"Status of {incident_id}?"))
            self.assertEqual(self.client.patch(proposal,json={"decision":"approve"}).status_code, 200)
            # Move through the real lifecycle to a stage with a travel ETA.
            self.assertEqual(self.crew.patch(self.path, json={"action":"start"}).status_code, 200)
            for _ in range(100):
                advanced = self.crew.patch(self.path, json={"action":"advance"})
                self.assertEqual(advanced.status_code, 200)
                if advanced.json()["status"] == "At pickup":
                    break
            self.assertEqual(advanced.json()["status"], "At pickup")
            for action in ("confirm_pickup", "start_hospital"):
                self.assertEqual(self.crew.patch(self.path, json={"action":action}).status_code, 200)
            latest = answer(self.crew, "Phir kya?", context_incident_id=incident_id, turn=0)
            self.assertIn("Alternative fixture", latest)
            self.assertIn("arrival confirmation", latest)
            self.assertNotIn("Original fixture", latest)
            self.assertIn("Alternative fixture", answer(self.client, "किस अस्पताल की ओर?",
                                                        selected_incident_id=incident_id))
            login(self.client, "admin")
            daily = answer(self.client, "What is its ETA?", context_incident_id=incident_id, topic="maps", turn=0)
            self.assertIn("Simulated ETA to hospital", daily)
            self.assertIn("Alternative fixture", daily)
            self.assertIn("unverified", daily)
            login(self.guest, "report-owner")
            owned = answer(self.guest, f"Where is {report_id} going?", context_incident_id="INC-000000", turn=0)
            self.assertIn("Alternative fixture", owned)
            self.assertIn("Simulated ETA to hospital", owned)
            self.assertNotIn(self.mission["unit"]["id"], owned)
            self.assertNotIn("private test reason", owned)
            self.assertEqual(chat(self.guest, f"Where is {incident_id}?").status_code, 404)
            login(self.guest, "other-public")
            self.assertEqual(chat(self.guest, "ETA?", context_report_id=report_id).status_code, 404)
            login(self.crew, "other-unit")
            self.assertEqual(chat(self.crew, "What is the status?", selected_incident_id=incident_id).status_code, 404)
            self.assertEqual(self.guest.post("/api/help/public/chat",json={"question":f"Status of {report_id}?"}).status_code, 404)
            self.assertIn("include its incident ID", answer(self.client, "What is the current ETA?"))
            provider.assert_not_called()
