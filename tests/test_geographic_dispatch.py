import unittest
from unittest.mock import patch

import httpx

from backend import geography
from backend.routing import CITIES
import test_operations
from test_operations import login
from test_workflow import INCIDENT, legacy_progress_fixture


class GeographicDispatchTest(unittest.TestCase):
    setUp = test_operations.OperationsTest.setUp

    def test_geographic_dispatch_in_six_cities(self):
        login(self.client, "admin")
        for city in ("patna", "bengaluru", "kolkata"):
            result = self.client.post("/api/units", json={
                "id": city[:3].upper() + "-94", "city": city, "node": 14, "advanced": True
            })
            self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(self.client.post("/api/recommend", json=INCIDENT).status_code, 403)
        login(self.client, "operator")
        for index, (city, graph) in enumerate(CITIES.items()):
            with self.subTest(city=city):
                lat, lon = graph["center"]
                hospital = {"type": "node", "id": index + 1, "lat": lat + .005, "lon": lon + .005,
                            "tags": {"name": "Test-only hospital fixture", "phone": "01230000000"}}

                def routing(service, points, params):
                    if service == "table":
                        rows = len(params["sources"].split(";"))
                        columns = len(params["destinations"].split(";"))
                        return {"code": "Ok", "distances": [[1600] * columns for _ in range(rows)],
                                "durations": [[300] * columns for _ in range(rows)]}, None

                    def leg(start, end):
                        return {"distance": 1600, "duration": 300, "steps": [
                            {"geometry": {"coordinates": [point[::-1] for point in (start, end)]}}]}
                    start, scene, end = points
                    return {"routes": [{"legs": [leg(start, scene), leg(scene, end)]}]}, None

                with patch.object(geography.overpass, "get", return_value=({"elements": [hospital]}, None)), \
                     patch.object(geography, "osrm_request", side_effect=routing):
                    found = self.client.post("/api/geography/hospitals", json={"point": [lat, lon]}).json()
                    payload = {**INCIDENT, "location": graph["name"], "point": [lat, lon], "city": "bogus"}
                    response = self.client.post("/api/recommend", json=payload)
                    self.assertEqual(response.status_code, 200, response.text)
                    plan = response.json()
                    self.assertEqual(plan["city"], city)
                    pick = plan["hospitals"][0]
                    self.assertEqual(pick["id"], found["hospitals"][0]["id"])
                    self.assertEqual(pick["leg"]["road_eta"], 5)
                    self.assertEqual(pick["emergency_availability"], "Unverified")
                    dispatch = {**payload, "unit_id": plan["units"][0]["id"], "hospital_id": pick["id"]}
                    invalid = self.client.post("/api/missions", json={**dispatch, "hospital_id": "fake"})
                    self.assertEqual(invalid.status_code, 409)
                    mission = self.client.post("/api/missions", json=dispatch)
                    self.assertEqual(mission.status_code, 201, mission.text)
                    mission = mission.json()
                    self.assertEqual(mission["leg"]["source"], "OSRM")
                    self.assertEqual(self.client.post("/api/missions", json=dispatch).status_code, 409)
                    legacy_progress_fixture(mission)
                    path = "/api/missions/" + mission["id"]
                    for _ in range(10):
                        current = self.client.patch(path, json={"action": "advance"}).json()
                        if current["status"] == "Completed":
                            break
                    self.assertEqual(current["status"], "Completed")
                    self.assertEqual(current["position"], pick["point"])

    def test_hospital_metadata_from_osm_and_photon(self):
        point = [28.41668, 77.06117]
        tags = {"name": "Synthetic mapped fixture", "website": "https://example.test/hospital",
                "contact:website": "javascript:invalid", "contact:phone": "01230000000",
                "phone": "01230000000;01230000001", "healthcare:speciality": "cardiology; neurology",
                "department": "cardiology"}
        item = {"type": "node", "id": 101, "lat": point[0], "lon": point[1], "tags": tags}
        with patch.object(geography.overpass, "get", return_value=({"elements": [item]}, None)):
            record = self.client.post("/api/geography/hospitals", json={"point": point}).json()["hospitals"][0]
            self.assertEqual(record["website"], tags["website"])
            self.assertEqual(record["phone"], "01230000000; 01230000001")
            self.assertEqual(record["departments"], ["cardiology", "neurology"])
            self.assertEqual(record["information_source"], "OpenStreetMap via Overpass")
            self.assertEqual(record["metadata_status"], "Mapped; unverified")
            self.assertIsNone(record["bed_availability"])
            self.assertIsNone(record["icu_availability"])
        feature = {"geometry": {"coordinates": point[::-1]}, "properties": {
            "name": tags["name"], "osm_key": "amenity", "osm_value": "hospital",
            "osm_type": "N", "osm_id": 101, "website": tags["website"],
            "extra": {"contact:phone": tags["contact:phone"], "healthcare:speciality": "cardiology"}}}
        with patch.object(geography.overpass, "get", return_value=(None, "unavailable")), \
             patch.object(geography.photon, "get", return_value=({"features": [feature]}, None)):
            found, warning = geography.discover(point)
            self.assertIsNone(warning)
            self.assertEqual(found[0]["website"], tags["website"])
            self.assertEqual(found[0]["phone"], tags["contact:phone"])
            self.assertEqual(found[0]["departments"], ["cardiology"])
            self.assertEqual(found[0]["information_source"], "OpenStreetMap via Photon")
        empty = geography.hospital_record({**item, "tags": {"name": tags["name"]}}, point)
        self.assertEqual(empty["metadata_status"], "Unknown")
        self.assertIsNone(empty["website"])
        self.assertIsNone(empty["phone"])
        self.assertEqual(empty["departments"], [])

    def test_full_city_address_falls_back_to_approximate_point(self):
        with patch.object(geography.geocode, 'geocoder_config', return_value=None), \
             patch.object(geography.photon, 'get', return_value=(None, 'unavailable')):
            result = geography.search_india('Phagwara, Phagwara Tahsil, Punjab, India')
            self.assertEqual(result['results'], [{'label': 'Phagwara',
                'point': CITIES['phagwara']['center'], 'city': 'phagwara', 'source': 'simulation'}])
            self.assertEqual(geography.search_india('Unknown Street, Punjab')['results'], [])

    def test_phagwara_cached_mapped_hospitals_on_provider_failure(self):
        with patch.object(geography.overpass, "get", return_value=(None, "unavailable")), \
             patch.object(geography.photon, "get", return_value=(None, "unavailable")):
            point = CITIES["phagwara"]["center"]
            records, warning = geography.discover(point)
            self.assertEqual(warning, "cached_map_data")
            self.assertTrue(records)
            self.assertIn("Civil Hospital Phagwara", [record["name"] for record in records])
            self.assertTrue(all(record["id"].startswith("osm-") and record["km_air"] <= geography.hospital_radius()
                                and record["bed_availability"] is None for record in records))
            other, warning = geography.discover(CITIES["delhi"]["center"])
            self.assertEqual(other, [])
            self.assertEqual(warning, "unavailable")

    def test_provider_failure_and_fleet_coverage(self):
        with patch.object(geography, "discover", return_value=([], "unavailable")):
            result = self.client.post("/api/recommend", json={
                **INCIDENT, "point": [26.9124, 75.7873], "city": "delhi"}).json()
        self.assertIsNone(result["city"])
        self.assertFalse(result["fleet_configured"])
        self.assertEqual(result["discovery_warning"], "unavailable")
        self.assertEqual(self.client.post("/api/geography/hospitals", json={"point": [52, 13]}).status_code, 422)

    def test_provider_caches_and_backs_off_after_rate_limit(self):
        provider = geography.Provider(0)
        endpoint = "https://example.test"
        request = httpx.Request("GET", endpoint)
        with patch("backend.geography.httpx.get") as get:
            get.return_value = httpx.Response(200, request=request, json={"elements": []})
            first = provider.get(endpoint, {"query": "one"}, 60)
            self.assertEqual(first, ({"elements": []}, None))
            self.assertEqual(provider.get(endpoint, {"query": "one"}, 60), first)
            self.assertEqual(get.call_count, 1)
            get.return_value = httpx.Response(429, request=request, headers={"Retry-After": "90"})
            self.assertEqual(provider.get(endpoint, {"query": "two"}, 60), (None, "rate_limited"))
            self.assertEqual(provider.get(endpoint, {"query": "three"}, 60), (None, "rate_limited"))
            self.assertEqual(get.call_count, 2)

    def test_mapped_place_takes_priority_over_demo_and_unrelated_route_is_rejected(self):
        mapped = [31.2524109, 75.6957101]
        feature = {"properties": {"name": "Law gate", "countrycode": "IN", "city": "Phagwara",
                                  "type": "street", "state": "Punjab"},
                   "geometry": {"coordinates": mapped[::-1]}}
        with patch.object(geography.geocode, "geocoder_config", return_value=None), \
             patch.object(geography.photon, "get", return_value=({"features": [feature, feature]}, None)):
            places = self.client.post("/api/geography/search", json={"query": "Law Gate, Phagwara"}).json()["results"]
        self.assertEqual(len(places), 1)
        self.assertEqual(places[0]["point"], mapped)
        self.assertEqual(places[0]["source"], "OpenStreetMap")
        leg = {"distance": 2000, "duration": 180, "steps": [
            {"geometry": {"coordinates": [[77.20, 28.62], [77.23, 28.63]]}}]}
        with patch.object(geography, "osrm_request", return_value=({"routes": [{"legs": [leg]}]}, None)):
            self.assertIsNone(geography.road_legs([mapped, [31.26, 75.70]], "Clear"))
            self.assertEqual(geography.road_legs([[28.62, 77.20], [28.63, 77.23]], "Clear")[0]["points"],
                             [[28.62, 77.20], [28.63, 77.23]])
