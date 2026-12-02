"""Offline demonstration graph and optional OSRM road geometry."""
from heapq import heappop, heappush
from math import asin, cos, isfinite, radians, sin, sqrt
import os

import httpx

SITES = {"LPU Main Gate": 25, "Law Gate": 18, "Chaheru": 31,
         "Phagwara Junction": 53, "Model Town": 47}
UNITS = [
    {"id": "AMB-01", "type": "Advanced life support", "node": 10, "advanced": True},
    {"id": "AMB-02", "type": "Basic life support", "node": 26, "advanced": False},
    {"id": "AMB-03", "type": "Advanced life support", "node": 50, "advanced": True},
    {"id": "AMB-04", "type": "Basic life support", "node": 43, "advanced": False},
]
HOSPITALS = [
    {"id": "H-01", "name": "Northside Medical Centre", "node": 6,
     "facilities": ["Emergency", "ICU", "Trauma"], "beds": 3},
    {"id": "H-02", "name": "Central Community Hospital", "node": 33,
     "facilities": ["Emergency", "ICU"], "beds": 4},
    {"id": "H-03", "name": "South City Trauma Centre", "node": 54,
     "facilities": ["Emergency", "ICU", "Trauma"], "beds": 2},
    {"id": "H-04", "name": "Eastside General Hospital", "node": 23,
     "facilities": ["Emergency"], "beds": 0},
]
NODES = {r * 8 + c: [round(31.286 - r * .0089 + sin(c * 1.4) * .0016, 6),
                    round(75.683 + c * .009 + sin(r * 1.3) * .0021, 6)]
         for r in range(7) for c in range(8)}
EDGES = [(n, n + delta) for n in NODES for delta in (1, 8)
         if n + delta in NODES and (delta == 8 or n % 8 < 7)
         and (n % 5 != 2 or delta == 1 or n % 8 in (0, 7))]
DEFAULT_CITY = "phagwara"
CITIES = {
    DEFAULT_CITY: {"name": "Phagwara", "center": [31.260, 75.716],
                   "nodes": NODES, "edges": EDGES, "sites": SITES, "closure": (25, 26)}
}


def city_graph(name, center, spacing, sites, corridors):
    lat, lon = center
    dy, dx = spacing
    nodes = {r * 6 + c: [round(lat + (2 - r) * dy + sin(c + r) * dy * .12, 6),
                         round(lon + (c - 2.5) * dx + cos(r + c) * dx * .12, 6)]
             for r in range(5) for c in range(6)}
    edges = [(n, n + 1) for n in nodes if n % 6 < 5]
    edges += [(n, n + 6) for n in nodes if n + 6 in nodes and n % 6 in corridors]
    return {"name": name, "center": center, "nodes": nodes, "edges": edges, "sites": sites,
            "closure": (13, 14)}


CITIES.update({
    "delhi": city_graph("Delhi", [28.6139, 77.2090], [.010, .012],
                        {"Central Station": 7, "India Gate District": 14, "South Market": 25}, (0, 2, 5)),
    "mumbai": city_graph("Mumbai", [19.0760, 72.8777], [.013, .008],
                         {"Central Exchange": 10, "Harbour District": 20, "North Junction": 3}, (0, 3, 4, 5)),
})

# These cities start without inventory. Admins add simulated units in Ambulance fleet.
for slug, name, center in (
    ("patna", "Patna", [25.5941, 85.1376]),
    ("bengaluru", "Bengaluru", [12.9716, 77.5946]),
    ("kolkata", "Kolkata", [22.5726, 88.3639]),
):
    CITIES[slug] = city_graph(name, center, [.010, .010], {}, (0, 2, 5))


CITY_RESOURCES = {
    "delhi": {"units": [("DEL-01", 2, True), ("DEL-02", 17, False), ("DEL-03", 28, True)],
              "hospitals": [("DEL-H1", "Capital Trauma Centre", 23, 3, ["Emergency", "ICU", "Trauma"]),
                            ("DEL-H2", "Central Community Hospital", 6, 2, ["Emergency", "ICU"])]},
    "mumbai": {"units": [("MUM-01", 4, False), ("MUM-02", 18, True), ("MUM-03", 27, True)],
               "hospitals": [("MUM-H1", "Harbour Trauma Centre", 16, 4, ["Emergency", "ICU", "Trauma"]),
                             ("MUM-H2", "Westside General Hospital", 1, 2, ["Emergency"])]},
}


def extra_inventory():
    units, hospitals = [], []
    for city, resources in CITY_RESOURCES.items():
        units.extend({"city": city, "id": uid, "node": node, "advanced": advanced,
                      "type": "Advanced life support" if advanced else "Basic life support"}
                     for uid, node, advanced in resources["units"])
        hospitals.extend({"city": city, "id": hid, "name": name, "node": node, "beds": beds,
                          "facilities": list(facilities)}
                         for hid, name, node, beds, facilities in resources["hospitals"])
    return units, hospitals


TRAFFIC = {"Clear": 1.0, "Moderate": 1.25, "Heavy": 1.65, "Road closure": 1.35}


def distance(a, b):
    lat, lon = map(radians, a)
    lat2, lon2 = map(radians, b)
    h = sin((lat2 - lat) / 2)**2 + cos(lat) * cos(lat2) * sin((lon2 - lon) / 2)**2
    return 12742 * asin(sqrt(min(1, h)))


def factor(a, b, traffic):
    if traffic == "Heavy" and min(a, b) % 8 in (1, 2, 3):
        return 2.5
    return TRAFFIC[traffic]


def simulated_route(start, end, traffic, closed=None, city=DEFAULT_CITY):
    graph = CITIES[city]
    queue = [(0.0, start, [start], 0.0)]
    visited = set()
    while queue:
        cost, node, path, km = heappop(queue)
        if node in visited:
            continue
        visited.add(node)
        if node == end:
            base = km * 1.7
            return {"nodes": path, "points": [graph["nodes"][n] for n in path],
                    "km": km, "base": base, "congestion": cost / base if base else 1,
                    "source": "Simulation"}
        for a, b in graph["edges"]:
            if (a, b) == closed or node not in (a, b):
                continue
            target = b if a == node else a
            if target not in visited:
                leg = distance(graph["nodes"][node], graph["nodes"][target])
                heappush(queue, (cost + leg * 1.7 * factor(a, b, traffic),
                                 target, path + [target], km + leg))
    raise ValueError("No route available")


def route(start, end, traffic, closed=None, city=DEFAULT_CITY):
    nodes = CITIES[city]["nodes"]
    simulation = simulated_route(start, end, traffic, closed, city)
    host = os.environ.get("OSRM_URL")
    if not host or traffic in ("Road closure", "Heavy") or start == end:
        return simulation
    coordinates = ";".join(f"{nodes[n][1]},{nodes[n][0]}" for n in (start, end))
    try:
        response = httpx.get(f"{host.rstrip('/')}/route/v1/driving/{coordinates}",
                             params={"overview": "full", "geometries": "geojson"},
                             headers={"User-Agent": "PulseRoute academic map simulator"},
                             timeout=2.5)
        response.raise_for_status()
        option = response.json()["routes"][0]
        points = [[float(lat), float(lon)] for lon, lat in option["geometry"]["coordinates"]]
        length, minutes = float(option["distance"]) / 1000, float(option["duration"]) / 60
        if (len(points) < 2 or not all(isfinite(n) and n >= 0 for n in (length, minutes)) or
                any(not (-90 <= lat <= 90 and -180 <= lon <= 180) for lat, lon in points)):
            return simulation
        return {**simulation, "points": points, "km": length, "base": minutes,
                "congestion": TRAFFIC[traffic], "source": "OSRM"}
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError):
        return simulation


def advance_position(path, step_km=0.65):
    """Return remaining geometry after one simulated tracking update."""
    remaining = step_km
    for index, (start, end) in enumerate(zip(path, path[1:])):
        leg = distance(start, end)
        if leg > remaining:
            fraction = remaining / leg
            point = [a + (b - a) * fraction for a, b in zip(start, end)]
            return [point, *path[index + 1:]]
        remaining -= leg
    return path[-1:]
