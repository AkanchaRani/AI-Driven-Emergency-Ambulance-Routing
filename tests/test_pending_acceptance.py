import unittest
from fastapi.testclient import TestClient
from backend import auth,store
from backend.main import app
import test_operations
from test_operations import login,PASSWORD
from test_workflow import INCIDENT

class PendingAcceptanceTest(unittest.TestCase):
    setUp=test_operations.OperationsTest.setUp

    def test_pending_assignment_requires_assigned_crew(self):
        plan=self.client.post('/api/recommend',json=INCIDENT).json()
        body={**INCIDENT,'unit_id':plan['units'][0]['id'],'hospital_id':plan['hospitals'][0]['id']}
        result=self.client.post('/api/missions',json=body)
        self.assertEqual(result.status_code,201,result.text)
        mission=result.json()
        self.assertEqual(mission['status'],'Pending acceptance')
        path='/api/missions/'+mission['id']
        for action in ('advance','reroute','accept'):
            self.assertIn(self.client.patch(path,json={'action':action}).status_code,(403,409))
        self.assertEqual(store.read()[1]['missions'][0]['position'],mission['position'])
        self.assertEqual(self.client.post('/api/missions',json=body).status_code,409)
        auth.create_account('assigned-crew',PASSWORD,'crew',body['unit_id'])
        auth.create_account('other-crew',PASSWORD,'crew','MUM-02')
        with TestClient(app) as crew:
            login(crew,'other-crew')
            self.assertEqual(crew.patch(path,json={'action':'accept'}).status_code,403)
            login(crew,'assigned-crew')
            self.assertEqual(crew.get('/api/state').json()['missions'][0]['status'],'Pending acceptance')
            accepted=crew.patch(path,json={'action':'accept'})
            self.assertEqual(accepted.status_code,200,accepted.text)
            self.assertEqual(accepted.json()['status'],'Accepted')
            self.assertEqual(accepted.json()['position'],mission['position'])
            self.assertEqual(crew.patch(path,json={'action':'accept'}).status_code,409)
            self.assertEqual(crew.patch(path,json={'action':'advance'}).status_code,409)
            self.assertEqual(self.client.patch(path,json={'action':'start'}).status_code,403)
            started=crew.patch(path,json={'action':'start'})
            self.assertEqual(started.status_code,200)
            self.assertEqual(crew.patch(path,json={'action':'confirm_pickup'}).status_code,409)
            self.assertEqual(started.json()['position'],mission['position'])
            self.assertEqual(started.json()['status'],'En route to scene')
            self.assertEqual(self.client.patch(path,json={'action':'advance'}).status_code,403)
            for _ in range(100):
                response=crew.patch(path,json={'action':'advance'})
                self.assertEqual(response.status_code,200,response.text)
                if response.json()['status']=='At pickup':break
            self.assertEqual(response.json()['status'],'At pickup')
            self.assertEqual(crew.patch(path,json={'action':'advance'}).status_code,409)
            self.assertEqual(self.client.get('/api/state').json()['missions'][0]['status'],'At pickup')
            self.assertEqual(self.client.patch(path,json={'action':'confirm_pickup'}).status_code,403)
            login(crew,'other-crew')
            self.assertEqual(crew.patch(path,json={'action':'confirm_pickup'}).status_code,403)
            login(crew,'assigned-crew')
            pickup=crew.patch(path,json={'action':'confirm_pickup'})
            self.assertEqual(pickup.status_code,200,pickup.text)
            self.assertEqual(pickup.json()['status'],'Pickup Confirmed')
            self.assertEqual(pickup.json()['position'],response.json()['position'])
            self.assertEqual(crew.patch(path,json={'action':'confirm_pickup'}).status_code,409)
            self.assertEqual(crew.patch(path,json={'action':'advance'}).status_code,409)
            self.assertEqual(self.client.get('/api/state').json()['missions'][0]['status'],'Pickup Confirmed')
            def reserved():
                state=self.client.get('/api/state').json()
                return not next(u for u in state['units'] if u['id']==body['unit_id'])['available']
            self.assertTrue(reserved())
            self.assertEqual(crew.patch(path,json={'action':'complete'}).status_code,409)
            self.assertEqual(self.client.patch(path,json={'action':'start_hospital'}).status_code,403)
            started=crew.patch(path,json={'action':'start_hospital'})
            self.assertEqual(started.status_code,200,started.text)
            self.assertEqual(started.json()['status'],'En route to hospital')
            self.assertEqual(started.json()['position'],pickup.json()['position'])
            for _ in range(100):
                arrived=crew.patch(path,json={'action':'advance'})
                self.assertEqual(arrived.status_code,200,arrived.text)
                if arrived.json()['status']=='At hospital':break
            self.assertEqual(arrived.json()['status'],'At hospital')
            self.assertTrue(reserved())
            self.assertEqual(crew.patch(path,json={'action':'advance'}).status_code,409)
            self.assertEqual(crew.patch(path,json={'action':'complete'}).status_code,409)
            confirmed=crew.patch(path,json={'action':'confirm_arrival'})
            self.assertEqual(confirmed.json()['status'],'Arrival Confirmed')
            self.assertTrue(reserved())
            self.assertEqual(self.client.patch(path,json={'action':'complete'}).status_code,403)
            completed=crew.patch(path,json={'action':'complete'})
            self.assertEqual(completed.status_code,200,completed.text)
            self.assertEqual(completed.json()['status'],'Completed')
            self.assertFalse(reserved())
            self.assertEqual(crew.patch(path,json={'action':'complete'}).status_code,409)
