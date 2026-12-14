"""Explicit-submit place search with local data and an optional managed provider."""
from collections import OrderedDict
from math import isfinite
import os
from threading import Lock
from time import monotonic
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends
import httpx
from pydantic import BaseModel, ConfigDict, StringConstraints

from . import auth
from .routing import CITIES

router = APIRouter(prefix="/api/maps")
cache = OrderedDict()
provider_lock = Lock()
next_request = 0.0


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


def local_results(query, selected_city=None):
    results = []
    for slug, city in CITIES.items():
        if selected_city and slug != selected_city:
            continue
        places = [(city["name"], city["center"])]
        places.extend((f'{site}, {city["name"]}', city["nodes"][node]) for site, node in city["sites"].items())
        results.extend({"label": label, "point": point, "city": slug, "source": "simulation"}
                       for label, point in places if query in label.casefold() or (slug == "bengaluru" and query == "bangalore"))
    if not results and ',' in query:
        # A formatted city address may be unavailable from the remote provider.
        # Offer only the known simulation city centre, never a guessed street.
        city_name = query.split(',', 1)[0].strip()
        for slug, city in CITIES.items():
            if (not selected_city or selected_city == slug) and city_name == city['name'].casefold():
                results.append({'label': city['name'], 'point': city['center'],
                                'city': slug, 'source': 'simulation'})
    return results[:8]


def provider_lookup(base, endpoint, params, user_agent):
    global next_request

    key = (base, endpoint, tuple(sorted(params.items())))
    if not provider_lock.acquire(blocking=False):
        return [], "busy"
    try:
        ts = monotonic()
        existing = cache.get(key)
        if existing and existing[0] > ts:
            cache.move_to_end(key)
            return existing[1], None
        if ts < next_request:
            return [], "rate_limited"
        next_request = ts + 1.1
        try:
            response = httpx.get(base.rstrip("/") + endpoint, params=params,
                                 headers={"User-Agent": user_agent}, timeout=4.0)
            if response.status_code == 429:
                next_request = monotonic() + 60
                return [], "rate_limited"
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return [], "unavailable"
        cache[key] = (monotonic() + 86400, payload)
        if len(cache) > 256:
            cache.popitem(last=False)
        return payload, None
    finally:
        provider_lock.release()


def geocoder_config():
    base = os.getenv("GEOCODER_URL", "").strip()
    agent = os.getenv("GEOCODER_USER_AGENT", "").strip()
    try:
        url = urlsplit(base)
        host = url.hostname
    except ValueError:
        return None
    # Use an authorized or self-hosted service. Never fall back to the public Nominatim API.
    if (not agent or url.scheme not in ("http", "https") or not host or
            host.casefold().rstrip(".") == "nominatim.openstreetmap.org"):
        return None
    return base, agent


def search_places(query, city=None, *, prefer_provider=False):
    query = " ".join(query.casefold().split())
    local = local_results(query, city)
    config = geocoder_config()
    if (local and not prefer_provider) or not config:
        return {"results": local, "provider": "local"}
    base, agent = config
    params = {"q": query, "format": "jsonv2", "limit": 5, "countrycodes": "in", "addressdetails": 0}
    if city:
        lat, lon = CITIES[city]["center"]
        params.update(viewbox=f"{lon-.16},{lat+.16},{lon+.16},{lat-.16}", bounded=1)
    items, warning = provider_lookup(base, "/search", params, agent)
    places = []
    if isinstance(items, list):
        for item in items[:5]:
            try:
                lat, lon = float(item["lat"]), float(item["lon"])
                label = str(item["display_name"]).strip()
                if label and isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
                    places.append({"label": label[:240], "point": [lat, lon],
                                   "city": city, "source": "OpenStreetMap"})
            except (KeyError, TypeError, ValueError):
                continue
    elif not warning:
        warning = "unavailable"
    return {"results": places, "provider": "OpenStreetMap", "warning": warning}


def reverse_place(point):
    config = geocoder_config()
    if not config:
        return {"label": None, "provider": "local"}
    base, agent = config
    lat, lon = (round(value, 4) for value in point)
    payload, warning = provider_lookup(base, "/reverse", {
        "lat": lat, "lon": lon, "format": "jsonv2", "zoom": 17, "addressdetails": 0
    }, agent)
    label = payload.get("display_name") if isinstance(payload, dict) else None
    return {"label": label[:240] if isinstance(label, str) else None,
            "provider": "OpenStreetMap", "warning": warning}


@router.post("/search")
def search(payload: Search, _: Annotated[dict, Depends(auth.staff)]):
    return search_places(payload.query)
