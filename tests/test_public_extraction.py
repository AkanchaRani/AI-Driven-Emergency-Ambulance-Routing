import os,json,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import httpx
from backend.main import app
from test_operations import OperationsTest
from test_public_portal import REPORT

class ExtractionTest(unittest.TestCase):
    setUp=OperationsTest.setUp
    def test_reviewed_extraction_and_fallback(self):
        data={"description":"Fictional person is alert.","fictional_confirmation":True}
        with TestClient(app) as guest, patch.dict(os.environ,{"GEMINI_API_KEY":"fixture"}), patch("backend.public_portal.httpx.post") as post:
            post.return_value=httpx.Response(200,request=httpx.Request("POST","https://example.test"),json={"candidates":[{"content":{"parts":[{"text":json.dumps({"summary":"Fictional person is alert.","observations":{"alert":{"value":True,"evidence":"person is alert"},"bleeding":{"value":True,"evidence":"not stated"}}})}]}}]})
            r=guest.post("/api/public/extract",json=data).json()
            self.assertTrue(r["available"])
            self.assertTrue(r["observations"]["alert"]["value"])
            self.assertIsNone(r["observations"]["bleeding"])
            self.assertEqual(guest.post("/api/public/extract",json={**data,"fictional_confirmation":False}).status_code,422)
            post.side_effect=httpx.ReadTimeout("fixture")
            self.assertFalse(guest.post("/api/public/extract",json=data).json()["available"])
            payload={**REPORT,"location_label":"Fictional map pin","description":data["description"],"patient_condition":{"alert":False},"confirmed_extraction":{"summary":r["summary"],"observations":{"alert":False}}}
            self.assertEqual(guest.post("/api/public/reports",json=payload).status_code,201)
            item=self.client.get("/api/public/queue").json()[0]
            self.assertEqual(item["description"],data["description"])
            self.assertFalse(item["patient_condition"]["alert"])
            self.assertFalse(item["confirmed_extraction"]["observations"]["alert"])
            self.assertEqual(guest.get("/api/public/queue").status_code,401)

    def test_hosted_guest_extraction(self):
        origin = 'https://demo.example.test'
        data = {'description': 'Fictional person is alert.', 'fictional_confirmation': True}
        env = {'PULSEROUTE_HOSTED_DEMO': '1', 'PULSEROUTE_PUBLIC_ORIGIN': origin,
               'GEMINI_API_KEY': 'fixture', 'GEMINI_MODEL': 'fixture'}
        guest = TestClient(app, base_url=origin, headers={'Origin': origin})
        self.addCleanup(guest.close)
        with patch.dict(os.environ, env), patch('backend.public_portal.httpx.post') as post:
            post.return_value = httpx.Response(200, request=httpx.Request('POST', 'https://example.test'),
                json={'candidates': [{'content': {'parts': [{'text': json.dumps({
                    'summary': data['description'], 'observations': {}})}]}}]})
            result = guest.post('/api/public/extract', json=data)
            self.assertEqual(result.status_code, 200)
            self.assertTrue(result.json()['available'])
            schema = post.call_args.kwargs['json']['generationConfig']['responseJsonSchema']
            self.assertIn('observations', schema['properties'])
            self.assertEqual(guest.post('/api/public/extract', json=data,
                headers={'Origin': 'https://other.example.test'}).status_code, 403)
            self.assertEqual(guest.post('/api/public/extract', json={**data,
                'fictional_confirmation': False}).status_code, 422)
            with patch('backend.public_portal.limit', side_effect=__import__('fastapi').HTTPException(429, 'Limited')):
                self.assertEqual(guest.post('/api/public/extract', json=data).status_code, 429)
