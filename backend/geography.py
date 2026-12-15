"""Rate-limited geographic providers for the dispatch simulator."""
from collections import OrderedDict
from math import isfinite
from urllib.parse import urlsplit
import os
import json
from pathlib import Path
from threading import Lock
from time import monotonic, sleep, time

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import auth, geocode, store
from .models import predict_eta
from .routing import CITIES, TRAFFIC, distance

router = APIRouter(prefix="/api/geography", dependencies=[Depends(auth.staff)])
INDIA_BOX = (6.5, 68.0, 37.5, 97.5)
COVERAGE_KM = 12
GEOGRAPHIC = "geographic"
INDIA_MAP = {"name": "India · coordinate-based", "center": [22.8, 79], "zoom": 5,
             "nodes": {}, "edges": [], "sites": {}}
HOSPITAL_RADIUS_METRES = 8000
AGENT = "PulseRoute academic ambulance routing simulator"
OVERPASS = "https://overpass-api.de/api/interpreter"
OSRM = "https://routing.openstreetmap.de/routed-car"
PHOTON = "https://photon.komoot.io"


class Provider:
    def __init__(self, interval):
        self.interval = interval
        self.cache = OrderedDict()
        self.lock = Lock()
        self.next_request = 0.0

    def get(self, url, params, ttl):
        if not url:
            return None, "not_configured"
        key = (url, tuple(sorted(params.items())))
        if not self.lock.acquire(timeout=12):
            return None, "busy"
        try:
            now = monotonic()
            cached = self.cache.get(key)
            if cached and cached[0] > now:
                self.cache.move_to_end(key)
                return cached[1], None
            remaining = self.next_request - now
            if remaining > self.interval:
                return None, "rate_limited"
            if remaining > 0:
                sleep(remaining)
            self.next_request = monotonic() + self.interval
            try:
                response = httpx.get(url, params=params, headers={"User-Agent": AGENT}, timeout=9)
                if response.status_code == 429:
                    try:
                        wait = max(30, min(3600, int(response.headers.get("Retry-After", ""))))
                    except ValueError:
                        wait = 60
                    self.next_request = monotonic() + wait
                    return None, "rate_limited"
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or payload.get("remark"):
                    return None, "unavailable"
            except (httpx.HTTPError, ValueError):
                return None, "unavailable"
            self.cache[key] = (monotonic() + ttl, payload)
            if len(self.cache) > 256:
                self.cache.popitem(last=False)
            return payload, None
        finally:
            self.lock.release()


overpass = Provider(2)
photon = Provider(1.1)
osrm = Provider(1.1)


def configured_distance(name, default, minimum, maximum):
    try:
        value = float(os.getenv(name, default))
    except ValueError:
        return default
    return min(maximum, max(minimum, value)) if isfinite(value) else default


def hospital_radius():
    return configured_distance("HOSPITAL_RADIUS_KM", HOSPITAL_RADIUS_METRES / 1000, 1, 25)


def autocomplete_enabled():
    setting = os.getenv("INDIA_AUTOCOMPLETE")
    if setting is not None:
        return setting == "1"
    # Managed geocoders require explicit opt-in according to the deployment's terms.
    return not geocode.geocoder_config() and bool(os.getenv("INDIA_PHOTON_URL", PHOTON).strip())


def india_region(point):
    lat, lon = point
    south, west, north, east = INDIA_BOX
    return south <= lat <= north and west <= lon <= east


def coverage_city(point):
    closest = min(CITIES, key=lambda city: distance(point, CITIES[city]["center"]))
    return closest if distance(point, CITIES[closest]["center"]) <= COVERAGE_KM else None


class Coordinates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    point: tuple[float, float]


def check_point(point):
    if not india_region(point):
        raise HTTPException(422, "Choose a location in the India map region.")


def clean(value):
    return value.strip()[:240] if isinstance(value, str) else ""


def feature_point(feature):
    try:
        lon, lat = feature["geometry"]["coordinates"]
        if india_region((lat, lon)):
            return [lat, lon]
    except (KeyError, TypeError, ValueError):
        pass
    return None


def street_address(tags):
    street = " ".join(filter(None, (clean(tags.get("addr:housenumber")),
                                      clean(tags.get("addr:street")) or clean(tags.get("addr:place")))))
    return ", ".join(dict.fromkeys(filter(None, (street, clean(tags.get("addr:suburb")),
                          clean(tags.get("addr:city")), clean(tags.get("addr:postcode")))))) or None


def published_website(value):
    value = clean(value)
    try:
        parsed = urlsplit(value)
        return value if parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username and not parsed.password else None
    except ValueError:
        return None


# Only explicit public map tags, never inferred services or availability.
HOSPITAL_METADATA_TAGS = (
    "website", "contact:website", "phone", "contact:phone",
    "healthcare:speciality", "healthcare:specialty", "department", "departments",
)


def hospital_metadata(tags):
    website = next((url for key in ("contact:website", "website")
                    if (url := published_website(tags.get(key)))), None)
    phones = list(dict.fromkeys(part.strip() for key in ("contact:phone", "phone")
                                for part in clean(tags.get(key)).split(";") if part.strip()))
    departments = list(dict.fromkeys(part.strip() for key in
                       ("healthcare:speciality", "healthcare:specialty", "department", "departments")
                       for part in clean(tags.get(key)).split(";") if part.strip()))
    return {"website": website, "phone": "; ".join(phones) or None,
            "departments": departments, "metadata_status": "Mapped; unverified" if
            website or phones or departments else "Unknown"}


def hospital_record(element, origin):
    tags = element.get("tags") or {}
    center = element.get("center") or element
    point = [center.get("lat"), center.get("lon")]
    name = clean(tags.get("name:en")) or clean(tags.get("name"))
    osm_type, osm_id = element.get("type"), element.get("id")
    if (not name or osm_type not in {"node", "way", "relation"} or type(osm_id) is not int
            or not all(isinstance(n, (float, int)) for n in point) or not india_region(point)):
        return None
    gap = distance(origin, point)
    if gap > hospital_radius():
        return None
    return {"id": f"osm-{osm_type}-{osm_id}", "name": name, "point": point,
            "address": street_address(tags), **hospital_metadata(tags),
            "information_source": "OpenStreetMap via " + element.get("provider", "Overpass"),
            "bed_availability": None, "icu_availability": None,
            "km_air": round(gap, 2), "osm_url": f"https://www.openstreetmap.org/{osm_type}/{osm_id}",
            "suitability": "Unknown", "emergency_availability": "Unverified"}


def national_search_configured():
    return bool(geocode.geocoder_config() or os.getenv("INDIA_PHOTON_URL", PHOTON).strip())


def reverse_india(point):
    if geocode.geocoder_config():
        return geocode.reverse_place(point)
    base = os.getenv("INDIA_PHOTON_URL", PHOTON).rstrip("/")
    lat, lon = (round(value, 4) for value in point)
    payload, warning = photon.get(base + "/reverse" if base else "",
                                  {"lat": lat, "lon": lon}, 86400)
    for feature in (payload or {}).get("features", []):
        props = feature.get("properties", {})
        if str(props.get("countrycode", "")).upper() != "IN":
            continue
        area = clean(props.get("city") or props.get("locality") or props.get("district") or props.get("county"))
        street = " ".join(filter(None, (clean(props.get("housenumber")), clean(props.get("street")))))
        parts = (clean(props.get("name")), street, clean(props.get("locality")),
                 clean(props.get("district")), clean(props.get("city")), clean(props.get("county")),
                 clean(props.get("state")), clean(props.get("postcode")))
        address = list(dict.fromkeys(filter(None, parts)))
        if not address:
            continue
        label = ", ".join(address + ["India"])[:240]
        return {"label": label, "area": area, "provider": "OpenStreetMap", "warning": warning}
    return {"label": None, "provider": "OpenStreetMap", "warning": warning}


def photon_hospitals(point):
    base = os.getenv("INDIA_PHOTON_URL", PHOTON).rstrip("/")
    lat, lon = point
    # Location names may be ambiguous or smaller than the search radius.
    # Search around the actual incident coordinates, not a reverse-geocoded area.
    from math import cos, radians
    radius = hospital_radius()
    dlat = radius / 110.5
    dlon = radius / (110.5 * cos(radians(lat)))
    params = {"q": "hospital", "lat": round(lat, 3), "lon": round(lon, 3), "limit": 20,
              "bbox": f"{lon-dlon:.5f},{lat-dlat:.5f},{lon+dlon:.5f},{lat+dlat:.5f}"}
    payload, warning = photon.get(base + "/api/" if base else "", params, 86400)
    if payload is None:
        return [], warning
    elements = []
    for feature in payload.get("features", []):
        if not isinstance(feature, dict):
            continue
        coords = feature_point(feature)
        props = feature.get("properties") or {}
        if not isinstance(props, dict):
            continue
        if not coords or (props.get("osm_key"), props.get("osm_value")) not in {
                ("amenity", "hospital"), ("healthcare", "hospital")}:
            continue
        extra = props.get("extra")
        extra = extra if isinstance(extra, dict) else {}
        tags = {"name": props.get("name"), "addr:street": props.get("street"),
                "addr:housenumber": props.get("housenumber"), "addr:suburb": props.get("district"),
                "addr:city": props.get("city"), "addr:postcode": props.get("postcode"),
                **{k: extra.get(k) or props.get(k) for k in HOSPITAL_METADATA_TAGS}}
        kind = {"N": "node", "W": "way", "R": "relation"}.get(props.get("osm_type"))
        elements.append({"type": kind, "id": props.get("osm_id"), "tags": tags,
                         "lat": coords[0], "lon": coords[1], "provider": "Photon"})
    return elements, None


def discover(point):
    check_point(point)
    lat, lon = (round(value, 4) for value in point)
    query = (f'[out:json][timeout:7];nwr["amenity"="hospital"]["name"]'
             f'(around:{int(hospital_radius() * 1000)},{lat},{lon});out center;')
    payload, warning = overpass.get(os.getenv("HOSPITAL_OVERPASS_URL", OVERPASS), {"data": query}, 86400)
    items = (payload or {}).get("elements")
    if not isinstance(items, list):
        items, fallback_warning = photon_hospitals(point)
        warning = fallback_warning if fallback_warning else (warning if not items else None)
    nearest = {}
    records = [hospital_record(item, point) for item in items if isinstance(item, dict)]
    for record in sorted(filter(None, records), key=lambda item: item["km_air"]):
        same_name = nearest.setdefault(record["name"].casefold(), [])
        if not any(distance(item["point"], record["point"]) < .35 for item in same_name):
            same_name.append(record)
    records = sorted((item for group in nearest.values() for item in group),
                     key=lambda item: (item["km_air"], item["id"]))
    if not records and coverage_city(point) == "phagwara":
        # Dated public OSM records, limited to the original mapped search area.
        # Never substitute fictional facilities or infer availability.
        snapshot = json.loads(Path(__file__).with_name("phagwara_mapped_hospitals.json").read_text(encoding="utf-8"))
        cached = [hospital_record(item, point) for item in snapshot["elements"]]
        records = sorted(filter(None, cached), key=lambda item: (item["km_air"], item["id"]))
        if records:
            warning = "cached_map_data"
    return records, warning


def unit_point(unit):
    return unit.get("point") or CITIES[unit["city"]]["nodes"][unit["node"]]


def nearby_units(snapshot, point):
    return [unit for unit in snapshot["units"]
            if unit.get("in_service", True) and distance(point, unit_point(unit)) <= configured_distance("FLEET_COVERAGE_KM", COVERAGE_KM, 1, 80)]


def temporary_authorized(snapshot, point):
    return any(area["expires"] > time() and distance(point, area["point"]) <= area["radius"]
               for area in snapshot.get("temporary_areas", []))


@router.post("/temporary-areas", status_code=201, dependencies=[Depends(auth.administrator)])
def authorize_temporary_area(payload: Coordinates):
    check_point(payload.point)
    now = time()
    area = {"point": list(payload.point), "expires": now + 8 * 3600, "radius": 8}
    for _ in range(4):
        revision, snapshot = store.read()
        areas = [entry for entry in snapshot.get("temporary_areas", [])
                 if entry["expires"] > now and distance(payload.point, entry["point"]) > .1]
        if len(areas) >= 100:
            raise HTTPException(409, "The active temporary area limit has been reached.")
        snapshot["temporary_areas"] = [*areas, area]
        if store.write(revision, snapshot):
            return area
    raise HTTPException(409, "Fleet configuration changed. Try again.")


def demo_units(point):
    # Cell-bound IDs keep concurrent analyses tied to the same temporary units.
    lat, lon = (round(value, 2) for value in point)
    prefix = f"TMP-{round(lat * 100)}-{round(lon * 100)}"
    return [
        {"id": f"{prefix}-{i}", "city": GEOGRAPHIC, "point": [lat + offset, lon],
         "type": capability, "advanced": i == 1, "temporary": True, "driver": f"Simulated driver {i}"}
        for i, offset, capability in [(1, .003, "Advanced life support"), (2, -.003, "Basic life support")]
    ]


@router.post("/hospitals")
def hospitals(payload: Coordinates):
    records, warning = discover(payload.point)
    city = coverage_city(payload.point)
    snapshot = store.read()[1]
    fleet = nearby_units(snapshot, payload.point)
    reserved = {mission["unit"]["id"] for mission in snapshot["missions"]
                if mission["status"] not in ("Completed", "Cancelled")}
    return {"hospitals": records, "warning": warning, "city": city, "fleet_configured": bool(fleet), "available_units": sum(unit["id"] not in reserved for unit in fleet),
            "temporary_authorized": temporary_authorized(snapshot, payload.point),
            "radius_km": hospital_radius()}


def search_india(query):
    query = " ".join(query.split())
    config = geocode.geocoder_config()
    if config:
        result = geocode.search_places(query, prefer_provider=True)
        valid = [item for item in result["results"] if india_region(item["point"])]
        if valid:
            return {**result, "results": valid}
        return {**result, "results": geocode.local_results(query.casefold())}
    base = os.getenv("INDIA_PHOTON_URL", PHOTON).rstrip("/")
    south, west, north, east = INDIA_BOX
    payload, warning = photon.get(base + "/api/" if base else "", {
        "q": query, "limit": 8, "bbox": f"{west},{south},{east},{north}"}, 86400)
    places = []
    seen = set()
    for feature in (payload or {}).get("features", []):
        if not isinstance(feature, dict):
            continue
        point = feature_point(feature)
        props = feature.get("properties") or {}
        if not point or str(props.get("countrycode", "")).upper() != "IN":
            continue
        street = " ".join(filter(None, (clean(props.get("housenumber")), clean(props.get("street")))))
        parts = dict.fromkeys(filter(None, (clean(props.get("name")), street, clean(props.get("district")),
                                            clean(props.get("city")), clean(props.get("county")),
                                            clean(props.get("state")), clean(props.get("postcode")), "India")))
        label = ", ".join(parts)
        key = (label.casefold(), *point)
        if len(parts)>1 and key not in seen:
            seen.add(key)
            places.append({"label": label, "point": point, "city": coverage_city(point),
                           "source": "OpenStreetMap", "kind": clean(props.get("type"))})
    return {"results": places or geocode.local_results(query.casefold()),
            "provider": "OpenStreetMap" if places else "local", "warning": warning}


@router.post("/search")
def search(payload: geocode.Search):
    return search_india(payload.query)


def osrm_request(service, points, params):
    base = os.getenv("GEOGRAPHIC_OSRM_URL", OSRM).rstrip("/")
    coordinates = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in points)
    return osrm.get(f"{base}/{service}/v1/driving/{coordinates}" if base else "", params, 3600)


def leg_metrics(km, minutes, traffic):
    if not all(isinstance(x, (float, int)) and isfinite(x) and x >= 0 for x in (km, minutes)):
        return None
    return {"km": km / 1000, "base": minutes / 60, "congestion": TRAFFIC[traffic],
            "road_eta": round(minutes / 60, 1),
            "eta": predict_eta(km / 1000, minutes / 60, TRAFFIC[traffic]), "source": "OSRM", "points": []}


def route_options(scene, units, records, traffic):
    starts = [unit_point(unit) for unit in units]
    available, ranked = [], []
    warning = None
    # OSRM's table has a coordinate limit. Batch without dropping discovered hospitals.
    for offset in range(0, max(1, len(records)), 45):
        nearby = records[offset:offset + 45]
        origins = starts if offset == 0 else []
        points = [scene, *(h["point"] for h in nearby), *origins]
        if len(points) == 1:
            continue
        destinations = ";".join(map(str, range(len(nearby) + 1)))
        sources = ";".join(map(str, (0, *range(len(nearby) + 1, len(points)))))
        payload, error = osrm_request("table", points, {"annotations": "distance,duration",
                                                       "sources": sources, "destinations": destinations})
        try:
            if not payload or payload.get("code") != "Ok":
                raise ValueError("No road table")
            distances, durations = payload["distances"], payload["durations"]
            hospital_legs = [leg_metrics(distances[0][i], durations[0][i], traffic) for i in range(1, len(nearby) + 1)]
            unit_legs = [leg_metrics(distances[i][0], durations[i][0], traffic) for i in range(1, len(origins) + 1)]
        except (KeyError, TypeError, IndexError, ValueError):
            warning = error or "no_road_route"
            hospital_legs, unit_legs = [None] * len(nearby), [None] * len(origins)
        for record, leg in zip(nearby, hospital_legs):
            if leg:
                reason = "Ranked by estimated driving time, then road distance. Medical suitability is unverified."
            else:
                warning = warning or "no_road_route"
                leg = fallback_leg(scene, record["point"], traffic)
                reason = "Straight-line simulation estimate because a road ETA was unavailable."
            ranked.append({**record, "leg": leg, "reason": reason, "simulated_traffic": traffic})
        for unit, start, leg in zip(units, origins, unit_legs):
            if leg is None:
                warning = warning or "no_road_route"
                leg = fallback_leg(start, scene, traffic)
            available.append({**unit, "leg": leg})
    ranked.sort(key=lambda h: (h["leg"]["road_eta"] is None,
                                h["leg"]["road_eta"] if h["leg"]["road_eta"] is not None else h["leg"]["eta"],
                                h["leg"]["km"]))
    available.sort(key=lambda unit: (unit["leg"]["source"] != "OSRM", unit["leg"]["eta"], unit["leg"]["km"]))
    for rank, hospital in enumerate(ranked, 1):
        hospital["travel_rank"] = rank
    return available, ranked, warning


def fallback_leg(start, end, traffic):
    km = distance(start, end)
    base = km * 1.7
    return {"km": km, "base": base, "eta": predict_eta(km, base, TRAFFIC[traffic]),
            "congestion": TRAFFIC[traffic], "road_eta": None,
            "source": "Simulation fallback", "points": [list(start), list(end)] if km else [list(end)]}


def road_legs(points, traffic):
    payload, _ = osrm_request("route", points, {
        "steps": "true", "overview": "false", "geometries": "geojson",
        "radiuses": ";".join(["300"] * len(points))})
    try:
        routes = payload["routes"][0]["legs"]
        if len(routes) != len(points) - 1:
            return None
        legs = []
        for route, start, end in zip(routes, points, points[1:]):
            leg = leg_metrics(route["distance"], route["duration"], traffic)
            geometry = []
            for step in route["steps"]:
                for lon, lat in step["geometry"]["coordinates"]:
                    pair = [lat, lon]
                    if not india_region(pair):
                        return None
                    if not geometry or geometry[-1] != pair:
                        geometry.append(pair)
            if (not leg or not geometry or (leg["km"] > 0 and len(geometry) < 2)
                    or distance(start, geometry[0]) > .35 or distance(end, geometry[-1]) > .35):
                return None
            legs.append({**leg, "points": geometry})
        return legs
    except (KeyError, TypeError, IndexError, ValueError):
        return None


def full_route(start, scene, end, traffic):
    return road_legs([start, scene, end], traffic)
