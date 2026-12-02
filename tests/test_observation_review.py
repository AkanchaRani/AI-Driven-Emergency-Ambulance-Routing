import unittest
from unittest.mock import patch
import test_operations
from test_operations import login
from test_workflow import INCIDENT
from backend import history, store

FIELDS = ('alert', 'breathing_issue', 'bleeding', 'mobility')

class ObservationReviewTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def test_unknown_incomplete_and_unreviewed(self):
        cases = [({**dict.fromkeys(FIELDS), 'observations_reviewed': False}, 4),
                 ({'alert': None, 'observations_reviewed': True}, 1),
                 ({'observations_reviewed': False}, 0)]
        with patch('backend.main.classify') as classify:
            for changes, missing in cases:
                with self.subTest(changes=changes):
                    response = self.client.post('/api/recommend', json={**INCIDENT, **changes})
                    self.assertEqual(response.status_code, 200, response.text)
                    plan = response.json()
                    self.assertIsNone(plan['predicted_severity'])
                    self.assertEqual(len(plan['missing_observations']), missing)
                    self.assertTrue(plan['units'])
                    self.assertTrue(plan['hospitals'])
            classify.assert_not_called()

    def test_reviewed_prediction_and_strict_values(self):
        with patch('backend.main.classify', return_value='Critical') as classify:
            response = self.client.post('/api/recommend', json=INCIDENT)
            self.assertEqual(response.json()['predicted_severity'], 'Critical')
            classify.assert_called_once_with([False, False, True, False])
        self.assertEqual(self.client.post('/api/recommend', json={**INCIDENT, 'alert': 'false'}).status_code, 422)

    def test_manual_allocation_and_nullable_history(self):
        intake = {**INCIDENT, **dict.fromkeys(FIELDS), 'observations_reviewed': False}
        plan = self.client.post('/api/recommend', json=intake).json()
        payload = {**intake, 'unit_id': plan['units'][0]['id'], 'hospital_id': plan['hospitals'][0]['id']}
        result = self.client.post('/api/missions', json=payload)
        self.assertEqual(result.status_code, 201, result.text)
        self.assertIsNone(result.json()['severity'])
        self.assertEqual(result.json()['status'], 'Pending acceptance')
        self.assertEqual(self.client.post('/api/missions', json=payload).status_code, 409)
        self.assertEqual(login(self.client, 'admin').status_code, 200)
        report = self.client.get('/api/reports').json()
        self.assertEqual(report['severity'], {'Unspecified': 1})
        mission = store.read()[1]['missions'][0]
        self.assertEqual(mission['observations'], dict.fromkeys(FIELDS))
        self.assertEqual(history.match_patterns(INCIDENT['category'], {k: INCIDENT[k] for k in FIELDS}, [mission])['sample'], 0)
