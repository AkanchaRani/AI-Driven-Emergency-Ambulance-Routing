"""FastAPI service for the academic dispatch simulator."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import admin, auth, deployment, geocode, geography, helpdesk, history, operations, public_portal, resources, store
from . import destination_change, email_ownership, recovery, staff_identity
from .models import METRICS, SEVERITY_FIELDS, classify, predict_eta
from .routing import (CITIES, DEFAULT_CITY, EDGES, NODES, SITES, TRAFFIC, advance_position,
                      distance, route, simulated_route)
from .settings import load_local_environment, street_tile_config
from .stability import MIN_SAVING_FRACTION, MIN_SAVING_MINUTES, connect, recost, remaining_nodes, stabilize

Traffic = Literal["Clear", "Moderate", "Heavy", "Road closure"]
DONE = {"Completed", "Cancelled"}


class PatientDetails(BaseModel):
    patient_name: str = Field(default="", max_length=100)
    patient_contact: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=500)


Severity = Literal["Low", "Moderate", "High", "Critical"]
IncidentId = Annotated[str, StringConstraints(pattern=r"^INC-[A-F0-9]{6}$")]


class SeverityChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: Severity
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=400)]


class Incident(PatientDetails):
    report_id: public_portal.ReportId | None = None
    reviewed_point: tuple[float, float] | None = None
    request_id: IncidentId | None = None
    severity_override: SeverityChange | None = None
    description: str = Field(default="", max_length=500)
    pin_node: int | None = Field(default=None, ge=0, le=10000, strict=True)
    city: str = DEFAULT_CITY
    location: str = Field(max_length=240)
    point: tuple[float, float] | None = None
    temporary_fleet: bool = Field(default=False, strict=True)
    category: Literal["Road accident", "Medical emergency", "Other"]
    traffic: Traffic
    alert: bool | None = Field(default=None, strict=True)
    breathing_issue: bool | None = Field(default=None, strict=True)
    bleeding: bool | None = Field(default=None, strict=True)
    mobility: bool | None = Field(default=None, strict=True)
    observations_reviewed: bool = Field(default=False, strict=True)


class Dispatch(Incident):
    unit_id: str
    hospital_id: str


class Update(BaseModel):
    action: Literal["accept", "start", "confirm_pickup", "start_hospital", "confirm_arrival", "complete", "advance", "reroute", "cancel"]
    traffic: Traffic | None = None


@asynccontextmanager
async def lifespan(_app):
    load_local_environment()
    deployment.validate_configuration()
    store.initialize()
    auth.initialize()
    recovery.mail.initialize()
    staff_identity.initialize()
    email_ownership.initialize()
    store.initialize_relationships()
    admin.initialize()
    operations.initialize()
    helpdesk.initialize()
    public_portal.initialize()
    yield


app = FastAPI(title="AI-Driven Emergency Ambulance Routing", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(recovery.router)
app.include_router(staff_identity.router)
app.add_api_route("/api/auth/register", staff_identity.register, methods=["POST"], status_code=201)
app.include_router(admin.router)
app.include_router(operations.router)
app.include_router(destination_change.router)
app.include_router(helpdesk.router)
app.include_router(geocode.router)
app.include_router(geography.router)
app.include_router(public_portal.router)

app.middleware("http")(deployment.guard)


@app.exception_handler(RequestValidationError)
async def validate_request(request: Request, error: RequestValidationError):
    if request.url.path.rstrip("/") == "/api/public/reports":
        return JSONResponse({"detail": "Check the report fields and attachment limits (five compressed images)."},
                            status_code=422, headers={"Cache-Control": "no-store"})
    if request.url.path.startswith(("/api/auth/", "/api/recovery/", "/api/staff-identity/", "/api/public/register")):
        return JSONResponse({"detail": "Check the form fields and try again."},
                            status_code=422, headers={"Cache-Control": "no-store"})
    return await request_validation_exception_handler(request, error)



@app.get("/api/ready", include_in_schema=False)
def readiness(response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        with store.connection() as (conn, _):
            ready = conn.execute("SELECT 1 FROM dispatch_state WHERE id=1").fetchone()
    except (store.sqlite3.Error, store.PostgresError):
        ready = None
    if not ready:
        raise HTTPException(503, "Database unavailable.", headers={"Cache-Control": "no-store"})
    return {"status": "ready"}



def now():
    return datetime.now(timezone.utc).isoformat()


def inventory(snapshot):
    active = [m for m in snapshot["missions"] if m["status"] not in DONE]
    units = [{**unit, "available": unit.get("in_service", True) and not any(m["unit"]["id"] == unit["id"] for m in active)}
             for unit in snapshot["units"]]
    hospitals = [{**h, "capacity": h["beds"], "beds": h["beds"] - sum(
        m["hospital"]["id"] == h["id"] for m in active)} for h in snapshot["hospitals"]]
    return units, hospitals


def make_leg(start, end, traffic, closure=None, demo_only=False, city=DEFAULT_CITY):
    if traffic == "Road closure" and closure is None:
        closure = CITIES[city]["closure"]
    result = (simulated_route if demo_only else route)(start, end, traffic, closure, city)
    return {**result, "eta": predict_eta(result["km"], result["base"], result["congestion"])}


def assessment(incident, snapshot):
    observations = {key: getattr(incident, key) for key in SEVERITY_FIELDS}
    missing = [key for key, value in observations.items() if type(value) is not bool]
    ready = incident.observations_reviewed and not missing
    predicted = classify(list(observations.values())) if ready else None
    return {"predicted_severity": predicted, "severity": history.assess(incident, predicted),
            "prediction_status": "Available" if ready else "Prediction Unavailable",
            "missing_observations": missing, "observations_reviewed": incident.observations_reviewed,
            "similar_patterns": history.match_patterns(incident.category, observations, snapshot["missions"])
            if ready else {"sample": 0, "exact": 0, "severity": {}, "outcomes": {}}}


def geographic_recommendation(incident, snapshot, point):
    geography.check_point(point)
    city = geography.coverage_city(point)
    result = assessment(incident, snapshot)
    severity = result["severity"]
    configured = geography.nearby_units(snapshot, point)
    reserved = {m["unit"]["id"] for m in snapshot["missions"] if m["status"] not in DONE}
    authorized = geography.temporary_authorized(snapshot, point)
    fleet = configured or (geography.demo_units(point) if incident.temporary_fleet and authorized else [])
    units = [unit for unit in fleet if unit["id"] not in reserved and (severity != "Critical" or unit["advanced"])]
    units = sorted(units, key=lambda unit: distance(point, geography.unit_point(unit)))[:20]
    hospitals, discovery_warning = geography.discover(point)
    eligible, candidates, route_warning = geography.route_options(point, units, hospitals, incident.traffic)
    return {**result, "required": [], "units": eligible, "hospitals": candidates,
            "scene": None, "point": point, "city": city, "mode": "geographic",
            "fleet_configured": bool(configured), "temporary_fleet": bool(fleet and not configured),
            "temporary_authorized": authorized, "radius_km": geography.hospital_radius(),
            "discovery_warning": discovery_warning, "route_warning": route_warning}


def requested_location(incident, snapshot):
    if incident.report_id:
        if incident.point is not None or incident.pin_node is not None:
            raise HTTPException(422, "Use the verified report location.")
        report = public_portal.dispatchable_report(snapshot, incident.report_id, incident.reviewed_point)
        effective = report.get("corrected_point") or report["point"]
        if ("location_label" in report or report.get("corrected_point")) and incident.reviewed_point != tuple(effective):
            raise HTTPException(409, "The report location changed. Reopen it before continuing.")
        if report["node"] is None or incident.reviewed_point is not None:
            return geography.coverage_city(effective) or geography.GEOGRAPHIC, effective
        if report["city"] != incident.city:
            raise HTTPException(422, "Use the city recorded on the public report.")
        return report["city"], CITIES[report["city"]]["nodes"][report["node"]]
    if incident.point is not None:
        if incident.pin_node is not None:
            raise HTTPException(422, "Use one incident location source.")
        geography.check_point(incident.point)
        return geography.coverage_city(incident.point) or geography.GEOGRAPHIC, incident.point
    graph = CITIES.get(incident.city)
    node = incident.pin_node if incident.pin_node is not None else graph and graph["sites"].get(incident.location)
    if not graph or node not in graph["nodes"]:
        raise HTTPException(422, "Choose a location in the selected simulation city.")
    return incident.city, graph["nodes"][node]


def saved_request(incident, snapshot):
    if not incident.request_id:
        return None
    record = snapshot.get("requests", {}).get(incident.request_id)
    if not record or record["status"] != "Awaiting dispatch":
        raise HTTPException(409, "The saved request is unavailable or already assigned.")
    fields = ("report_id", "pin_node", "point", "location") if incident.point is not None else (
        "city", "report_id", "pin_node", "point", "location")
    intake = incident.model_dump(mode="json")
    for name in fields:
        value = intake[name]
        if record["intake"].get(name) != value:
            raise HTTPException(422, "The saved request location must remain unchanged. Open it from Incident history.")
    if record["intake"].get("severity_override") and incident.severity_override is None:
        raise HTTPException(422, "Replace the saved override with a new reason to change it.")
    return record


@app.post("/api/incidents", status_code=201, dependencies=[Depends(auth.dispatcher)])
def create_request(incident: Incident, user: Annotated[dict, Depends(auth.staff)]):
    if incident.request_id:
        raise HTTPException(422, "This request is already saved.")
    revision, snapshot = store.read()
    city, scene = requested_location(incident, snapshot)
    if incident.report_id and any(item["report_id"] == incident.report_id for item in snapshot.get("requests", {}).values()):
        raise HTTPException(409, "A request already exists for this report.")
    result = assessment(incident, snapshot)
    timestamp = now()
    record = {"id": "INC-" + uuid4().hex[:6].upper(), "status": "Awaiting dispatch",
              "created_by": user["username"], "created_at": timestamp, "report_id": incident.report_id,
              "city": city, "location": incident.location or ("Public report " + incident.report_id
                                                              if incident.report_id else "Selected map pin"),
              "scene_point": scene, "category": incident.category, "severity": result["severity"],
              "predicted_severity": result["predicted_severity"],
              "severity_history": [history.severity_entry(result["predicted_severity"], incident.severity_override.level,
                                                           incident.severity_override.reason, user["username"], timestamp)]
                                  if incident.severity_override else [],
              "intake": incident.model_dump(mode="json")}
    snapshot.setdefault("requests", {})[record["id"]] = record
    if not store.write(revision, snapshot):
        raise HTTPException(409, "Dispatch state changed. Try saving again.")
    return record


def recommendation(incident, snapshot):
    saved_request(incident, snapshot)
    if incident.point is not None:
        if incident.report_id or incident.pin_node is not None:
            raise HTTPException(422, "Use one incident location source.")
        return geographic_recommendation(incident, snapshot, incident.point)
    graph = CITIES.get(incident.city)
    report = None
    if incident.report_id:
        report = public_portal.dispatchable_report(snapshot, incident.report_id, incident.reviewed_point)
        effective = report.get("corrected_point") or report["point"]
        if ("location_label" in report or report.get("corrected_point")) and incident.reviewed_point != tuple(effective):
            raise HTTPException(409, "The report location changed. Reopen it before continuing.")
        if report["node"] is None or incident.reviewed_point is not None:
            return geographic_recommendation(incident, snapshot, effective)
        if report["city"] != incident.city:
            raise HTTPException(422, "Use the city recorded on the public report.")
        scene = report["node"]
    elif incident.pin_node is not None:
        if not graph or incident.pin_node not in graph["nodes"]:
            raise HTTPException(422, "Choose a map pin within the selected simulation city.")
        scene = incident.pin_node
    else:
        if not graph or incident.location not in graph["sites"]:
            raise HTTPException(422, "Choose a location in the selected simulation city.")
        scene = graph["sites"][incident.location]
    result = assessment(incident, snapshot)
    severity = result["severity"]
    required = ["Emergency"]
    if severity == "Critical":
        required.append("ICU")
    if incident.category == "Road accident":
        required.append("Trauma")
    units, hospitals = inventory(snapshot)
    unit_options = [{**u, "leg": make_leg(u["node"], scene, incident.traffic, city=incident.city)}
                    for u in units if u["city"] == incident.city and u["available"] and (u["advanced"] or severity != "Critical")]
    hospital_options = [{**h, "leg": make_leg(scene, h["node"], incident.traffic, city=incident.city)}
                        for h in hospitals if h["city"] == incident.city and h["beds"] > 0 and set(required) <= set(h["facilities"])]
    unit_options.sort(key=lambda u: (u["leg"]["eta"], u["leg"]["km"]))
    hospital_options.sort(key=lambda h: (h["leg"]["eta"], h["leg"]["km"], -h["beds"]))
    return {**result, "required": required, "units": unit_options,
            "hospitals": hospital_options, "scene": scene, "city": incident.city}


@app.get("/api/state")
def state(user: Annotated[dict, Depends(auth.staff)]):
    revision, snapshot = store.read()
    missions = snapshot['missions']
    units, hospitals = inventory(snapshot)
    cities = {**CITIES, geography.GEOGRAPHIC: geography.INDIA_MAP}
    street_tiles = street_tile_config()
    if user["role"] == "crew":
        units = [unit for unit in units if unit["id"] == user["unit_id"]]
        missions = operations.visible_missions(snapshot, user)
        hospital_ids = {mission["hospital"]["id"] for mission in missions}
        hospitals = [hospital for hospital in hospitals if hospital["id"] in hospital_ids]
        visible_cities = {item["city"] for item in units + missions}
        cities = {code: graph for code, graph in cities.items() if code in visible_cities}
        return {"revision": revision, "missions": missions, "units": units, "hospitals": hospitals, "cities": cities, "street_tiles": street_tiles,
                "nodes": NODES, "edges": EDGES, "sites": SITES}
    return {"revision": revision, "missions": missions, "units": units, "hospitals": hospitals,
            "requests": [item for item in snapshot.get("requests", {}).values() if item["status"] == "Awaiting dispatch"],
            "sites": SITES, "nodes": NODES, "edges": EDGES, "metrics": METRICS,
            "address_autocomplete": geography.autocomplete_enabled(), "cities": cities, "street_tiles": street_tiles}


@app.post("/api/recommend", dependencies=[Depends(auth.dispatcher)])
def recommend(incident: Incident):
    return recommendation(incident, store.read()[1])


def chosen_resources(incident, plan):
    unit = next((item for item in plan["units"] if item["id"] == incident.unit_id), None)
    hospital = next((item for item in plan["hospitals"] if item["id"] == incident.hospital_id), None)
    if not unit or not hospital:
        raise HTTPException(409, "Availability changed. Generate a fresh recommendation.")
    return unit, hospital


def geographic_legs(plan, unit, hospital, traffic):
    start, scene, destination = geography.unit_point(unit), plan["point"], hospital["point"]
    return geography.full_route(start, scene, destination, traffic) or (
        geography.fallback_leg(start, scene, traffic), geography.fallback_leg(scene, destination, traffic))


@app.post("/api/missions/preview", dependencies=[Depends(auth.dispatcher)])
def preview_mission(incident: Dispatch):
    plan = recommendation(incident, store.read()[1])
    unit, hospital = chosen_resources(incident, plan)
    if plan.get("mode") != "geographic":
        raise HTTPException(422, "Select a geographic incident to preview both road legs.")
    pickup, transport = geographic_legs(plan, unit, hospital, incident.traffic)
    return {"pickup": pickup, "transport": transport, "combined_eta": round(pickup["eta"] + transport["eta"], 1)}


@app.post("/api/missions", status_code=201, dependencies=[Depends(auth.dispatcher)])
def dispatch(incident: Dispatch, user: Annotated[dict, Depends(auth.staff)]):
    revision, snapshot = store.read()
    missions = snapshot["missions"]
    request = saved_request(incident, snapshot)
    if incident.report_id and request is None and any(item["report_id"] == incident.report_id
                                                       for item in snapshot.get("requests", {}).values()):
        raise HTTPException(409, "Open the saved request from Incident history to dispatch it.")
    plan = recommendation(incident, snapshot)
    unit, hospital = chosen_resources(incident, plan)
    geographic = plan.get("mode") == "geographic"
    city = plan["city"] or geography.GEOGRAPHIC
    if geographic:
        if incident.traffic == "Road closure":
            raise HTTPException(422, "Road-closure scenarios use the demo road graph. Select another traffic profile.")
        pickup, transport = geographic_legs(plan, unit, hospital, incident.traffic)
        unit, hospital = {**unit, "leg": pickup}, {**hospital, "leg": transport}
    location = incident.location or "Selected map pin"
    if incident.report_id:
        location = snapshot["public_reports"][incident.report_id].get("location_label") or ("Public report " + incident.report_id)
    elif incident.pin_node is not None:
        location = "Map pin in " + CITIES[incident.city]["name"]
    timestamp = now()
    mission = {"id": request["id"] if request else "INC-" + uuid4().hex[:6].upper(),
               "city": city, "location": location,
               "scene": plan["scene"],
               "category": incident.category, "severity": plan["severity"],
               "patient": {"name": incident.patient_name.strip(), "contact": incident.patient_contact.strip()},
               "notes": incident.notes.strip(), "created_by": user["username"], "created_at": now(),
               "traffic": incident.traffic, "unit": unit, "hospital": hospital,
               "description": incident.description.strip(), "report_id": incident.report_id,
               "predicted_severity": plan["predicted_severity"], "severity_history": [],
               "observations": {key: getattr(incident, key) for key in SEVERITY_FIELDS},
               "observations_reviewed": incident.observations_reviewed,
               "hospital_history": history.hospital_choices(plan, hospital["id"]),
               "route_history": [history.leg_record(item["leg"], stage, incident.traffic, user["username"],
                                                    timestamp, "Initial assignment")
                                 for item, stage in ((unit, "Pickup"), (hospital, "Hospital"))],
               "simulated_minutes": {"pickup": 0, "transport": 0}, "simulation_milestones": [],
               "leg": unit["leg"], "status": "Pending acceptance", "crew_controlled": True,
               "position": unit["leg"]["points"][0],
               "closure": CITIES[city]["closure"] if incident.traffic == "Road closure" else None,
               "events": [{"message": "Assignment forwarded · awaiting ambulance personnel acceptance", "time": now(), "actor": user["username"], "action": "dispatch"}]}
    if request:
        request["status"] = "Assigned"
        mission.update(created_by=request["created_by"], requested_at=request["created_at"],
                       severity_history=list(request.get("severity_history", [])))
    if incident.severity_override and (not request or request["intake"].get("severity_override") !=
                                       incident.severity_override.model_dump()):
        change = incident.severity_override
        mission["severity_history"].append(history.severity_entry(request["severity"] if request else plan["predicted_severity"], change.level,
                                                                  change.reason, user["username"], timestamp))
    if geographic:
        mission["scene_point"] = list(plan["point"])
    if incident.report_id:
        report = snapshot["public_reports"][incident.report_id]
        report.update(status="Dispatched", mission_id=mission["id"])
        public_portal.audit(report, "dispatched", user["username"])
    if not store.write(revision, {**snapshot, "missions": [mission, *missions]}):
        if incident.report_id and store.read()[1].get("public_reports", {}).get(incident.report_id, {}).get("mission_id"):
            raise HTTPException(409, "Another operator has already dispatched this report.")
        raise HTTPException(409, "Dispatch state changed. Try again.")
    return mission


@app.patch("/api/missions/{mission_id}/severity", dependencies=[Depends(auth.dispatcher)])
def override_severity(mission_id: IncidentId, change: SeverityChange, user: Annotated[dict, Depends(auth.staff)]):
    revision, snapshot = store.read()
    mission = next((item for item in snapshot["missions"] if item["id"] == mission_id), None)
    if not mission:
        raise HTTPException(404, "Incident not found.")
    if mission["status"] in DONE or mission["severity"] == change.level:
        raise HTTPException(409, "Select a different severity on an active dispatch.")
    previous, timestamp = mission["severity"], now()
    mission.setdefault("severity_history", []).append(
        history.severity_entry(previous, change.level, change.reason, user["username"], timestamp))
    mission.update(severity=change.level)
    required = {"Emergency"} | ({"Trauma"} if mission["category"] == "Road accident" else set())
    if change.level == "Critical":
        required.add("ICU")
    facilities = set(mission["hospital"].get("facilities", []))
    mission["severity_review"] = (change.level == "Critical" and not mission["unit"]["advanced"]) or not required <= facilities
    mission["events"].append({"message": f"Severity changed from {previous} to {change.level}",
                              "time": timestamp, "actor": user["username"], "action": "severity"})
    if not store.write(revision, snapshot):
        raise HTTPException(409, "Dispatch state changed. Retry the severity update.")
    return mission


@app.patch("/api/missions/{mission_id}")
def update(mission_id: str, change: Update, user: Annotated[dict, Depends(auth.staff)]):
    if user['role'] not in ('dispatcher', 'crew'):
        raise HTTPException(403, 'Dispatch controls require an operator or assigned crew.')
    revision, snapshot = store.read()
    missions = snapshot['missions']
    mission = next((m for m in missions if m["id"] == mission_id), None)
    if not mission:
        raise HTTPException(404, "Incident not found.")
    if mission["status"] in DONE:
        raise HTTPException(409, "This incident is closed.")
    if change.action in ("start_hospital", "confirm_arrival", "complete"):
        if user["role"] != "crew" or user["unit_id"] != mission["unit"]["id"]:
            raise HTTPException(403, "Only assigned ambulance personnel can control this journey.")
        transitions = {
            "start_hospital": ("Pickup Confirmed", "En route to hospital", "Simulated hospital journey started"),
            "confirm_arrival": ("At hospital", "Arrival Confirmed", "Simulated hospital arrival confirmed"),
            "complete": ("Arrival Confirmed", "Completed", "Simulated mission completed by personnel"),
        }
        expected, status, message = transitions[change.action]
        if mission["status"] != expected or not mission.get("crew_controlled"):
            raise HTTPException(409, "This journey action is not available yet.")
        timestamp = now()
        if change.action == "start_hospital":
            if mission.get("scene_point") is not None:
                next_leg = {**mission["hospital"]["leg"], "congestion": TRAFFIC[mission["traffic"]]}
                next_leg["eta"] = predict_eta(next_leg["km"], next_leg["base"], next_leg["congestion"])
            else:
                closure = tuple(mission["closure"]) if mission["closure"] else None
                next_leg = make_leg(mission["scene"], mission["hospital"]["node"], mission["traffic"], closure, city=mission["city"])
            mission["leg"] = next_leg
            mission.setdefault("route_history", []).append(history.leg_record(next_leg, "Hospital", mission["traffic"], user["username"], timestamp, message))
        mission["status"] = status
        mission[change.action + "_at"] = timestamp
        mission["events"].append({"message": message, "time": timestamp, "actor": user["username"], "action": change.action})
        if not store.write(revision, snapshot):
            raise HTTPException(409, "Dispatch state changed. Refresh and try again.")
        return {k: v for k, v in mission.items() if k != "severity_history"}
    if change.action == "confirm_pickup":
        if user["role"] != "crew" or user["unit_id"] != mission["unit"]["id"]:
            raise HTTPException(403, "Only assigned ambulance personnel can confirm pickup.")
        if mission["status"] != "At pickup":
            raise HTTPException(409, "Pickup can only be confirmed after simulated arrival.")
        mission["status"] = "Pickup Confirmed"
        mission["pickup_confirmed_at"] = now()
        mission["events"].append({"message": "Simulated pickup confirmed by assigned personnel",
                                  "time": mission["pickup_confirmed_at"], "actor": user["username"], "action": "confirm_pickup"})
        if not store.write(revision, snapshot):
            raise HTTPException(409, "Dispatch state changed. Refresh and try again.")
        return {k: v for k, v in mission.items() if k != "severity_history"}
    if change.action in ("accept", "start"):
        if user["role"] != "crew" or user["unit_id"] != mission["unit"]["id"]:
            raise HTTPException(403, "Only assigned ambulance personnel can accept.")
        expected = "Pending acceptance" if change.action == "accept" else "Accepted"
        if mission["status"] != expected:
            raise HTTPException(409, "Journey action is not available in this assignment state.")
        timestamp = now()
        mission["status"] = "Accepted" if change.action == "accept" else "En route to scene"
        mission["accepted_at" if change.action == "accept" else "started_at"] = timestamp
        mission["crew_controlled"] = True
        mission["events"].append({"message": "Assignment accepted; awaiting journey start" if change.action == "accept" else "Simulated pickup journey started", "time": timestamp, "actor": user["username"], "action": change.action})
        if not store.write(revision, snapshot):
            raise HTTPException(409, "Dispatch state changed. Refresh and try again.")
        return {k: v for k, v in mission.items() if k not in {"patient", "notes", "description", "severity_history"}}
    assigned = user["role"] == "crew" and user["unit_id"] == mission["unit"]["id"]
    if change.action == "advance" and mission.get("crew_controlled"):
        if not assigned:
            raise HTTPException(403, "Only assigned ambulance personnel can advance this journey.")
    elif user["role"] != "dispatcher":
        raise HTTPException(403, "Only an emergency operator can use these dispatch controls.")
    if mission["status"] in ("Pending acceptance", "Accepted", "At pickup", "Pickup Confirmed", "At hospital", "Arrival Confirmed") and change.action != "cancel":
        raise HTTPException(409, "Journey is stationary awaiting personnel action.")
    city = mission["city"]
    leg = mission["leg"]
    stage = "pickup" if mission["status"] == "En route to scene" else "transport"
    if change.action == "cancel":
        mission["status"] = "Cancelled"
        message = "Dispatch cancelled"
    elif change.action == "reroute" and mission.get("scene_point") is not None:
        traffic = change.traffic or mission["traffic"]
        if traffic == "Road closure":
            raise HTTPException(422, "Road-closure scenarios use the demo road graph.")
        current = mission["position"]
        destination = mission["scene_point"] if mission["status"] == "En route to scene" else mission["hospital"]["point"]
        leg = {**leg, "congestion": TRAFFIC[traffic]}
        leg["eta"] = predict_eta(leg["km"], leg["base"], leg["congestion"])
        alternatives = geography.road_legs([current, destination], traffic)
        decision = "Existing route retained with a new simulated traffic estimate"
        if alternatives:
            candidate = alternatives[0]
            saving = leg["eta"] - candidate["eta"]
            if leg["source"] == "Simulation fallback" or saving >= max(MIN_SAVING_MINUTES, leg["eta"] * MIN_SAVING_FRACTION):
                leg = candidate
                decision = "Road route restored" if mission["leg"]["source"] == "Simulation fallback" else "Material travel-time saving"
        else:
            decision = "Road provider unavailable. Existing route retained with updated simulated traffic"
        mission.update(leg=leg, traffic=traffic, route_decision=decision)
        message = f"Simulated traffic checked · {traffic} · {decision}"
    elif change.action == "reroute":
        nodes = CITIES[city]["nodes"]
        traffic = change.traffic or mission["traffic"]
        current = mission["position"]
        start = min(nodes, key=lambda node: distance(current, nodes[node]))
        end = mission["scene"] if mission["status"] == "En route to scene" else mission["hospital"]["node"]
        baseline = simulated_route(start, end, "Clear", city=city)["nodes"]
        closure = None
        if traffic == "Road closure" and mission["traffic"] == traffic and mission["closure"]:
            closure = tuple(mission["closure"])
        elif traffic == "Road closure":
            nodes = remaining_nodes(leg) or baseline
            legs = list(zip(nodes, nodes[1:]))
            if legs:
                closure = tuple(sorted(legs[len(legs) // 2]))
        new_leg = connect(make_leg(start, end, traffic, closure, city=city), current, traffic)
        if mission["status"] == "En route to scene":
            hospital = mission["hospital"]
            hospital["leg"] = make_leg(mission["scene"], hospital["node"], traffic, closure, city=city)
        new_leg, decision = stabilize(leg, new_leg, traffic, closure)
        new_leg["eta"] = predict_eta(new_leg["km"], new_leg["base"], new_leg["congestion"])
        mission.update(leg=new_leg, traffic=traffic, closure=closure, route_decision=decision)
        message = f"Traffic checked · {traffic} · {decision}"
    else:
        points = advance_position(leg["points"])
        mission["position"] = points[0]
        if "simulated_minutes" in mission:
            remaining_length = sum(distance(a, b) for a, b in zip(points, points[1:]))
            previous_length = sum(distance(a, b) for a, b in zip(leg["points"], leg["points"][1:]))
            fraction = max(0, min(1, 1 - remaining_length / previous_length)) if previous_length else 0
            mission["simulated_minutes"][stage] += leg["base"] * leg["congestion"] * fraction
            if len(points) == 1:
                mission["simulation_milestones"].append(stage)
        if len(points) == 1 and mission["status"] == "En route to scene" and mission.get("crew_controlled"):
            mission.update(status="At pickup", leg={**leg, "points": points, "eta": 0, "km": 0, "base": 0})
            message = "Simulated pickup location reached; awaiting personnel confirmation"
        elif len(points) == 1 and mission["status"] == "En route to scene":
            closure = tuple(mission["closure"]) if mission["closure"] else None
            if mission.get("scene_point") is not None:
                next_leg = {**mission["hospital"]["leg"], "congestion": TRAFFIC[mission["traffic"]]}
                next_leg["eta"] = predict_eta(next_leg["km"], next_leg["base"], next_leg["congestion"])
            else:
                next_leg = make_leg(mission["scene"], mission["hospital"]["node"],
                                    mission["traffic"], closure, city=city)
            mission.update(status="En route to hospital", leg=next_leg,
                           position=next_leg["points"][0])
            message = "Scene reached · heading to hospital"
        elif len(points) == 1 and mission.get("crew_controlled"):
            mission.update(status="At hospital", leg={**leg, "points": points, "eta": 0, "km": 0, "base": 0})
            message = "Simulated hospital reached; awaiting arrival confirmation"
        elif len(points) == 1:
            mission.update(status="Completed", leg={**leg, "points": points, "eta": 0, "km": 0, "base": 0})
            message = "Hospital reached · dispatch completed"
        else:
            remaining = {**leg, "points": points}
            if leg["source"] == "Simulation":
                remaining = recost(remaining, mission["traffic"])
            else:
                length = sum(distance(a, b) for a, b in zip(points, points[1:]))
                previous = sum(distance(a, b) for a, b in zip(leg["points"], leg["points"][1:]))
                fraction = length / previous if previous else 0
                remaining.update(km=leg["km"] * fraction, base=leg["base"] * fraction)
            remaining["eta"] = predict_eta(remaining["km"], remaining["base"], remaining["congestion"])
            mission["leg"] = remaining
            message = "Simulated ambulance position updated"
    timestamp = now()
    if change.action == "reroute" or (stage == "pickup" and mission["status"] == "En route to hospital"):
        mission.setdefault("route_history", []).append(history.leg_record(
            mission["leg"], "Hospital" if mission["status"] == "En route to hospital" else "Pickup",
            mission["traffic"], user["username"], timestamp,
            mission.get("route_decision", "Route recalculated") if change.action == "reroute" else "Hospital leg started"))
    destination_change.close_pending(mission, user["username"], timestamp)
    mission["events"].append({"message": message, "time": timestamp, "actor": user["username"], "action": change.action})
    if not store.write(revision, snapshot):
        raise HTTPException(409, "Dispatch state changed. Refresh and try again.")
    return {k: v for k, v in mission.items() if k not in {"patient", "notes", "description", "severity_history"}} if assigned else mission


@app.put("/api/missions/{mission_id}/patient", dependencies=[Depends(auth.dispatcher)])
def update_patient(mission_id: str, details: PatientDetails,
                   user: Annotated[dict, Depends(auth.staff)]):
    revision, snapshot = store.read()
    mission = next((item for item in snapshot["missions"] if item["id"] == mission_id), None)
    if mission is None:
        raise HTTPException(404, "Incident not found.")
    if mission["status"] in DONE:
        raise HTTPException(409, "This incident is closed.")
    mission.update(patient={"name": details.patient_name.strip(), "contact": details.patient_contact.strip()},
                   notes=details.notes.strip())
    mission["events"].append({"message": "Patient details updated", "time": now(),
                              "actor": user["username"], "action": "patient"})
    if not store.write(revision, snapshot):
        raise HTTPException(409, "Dispatch state changed. Refresh and try again.")
    return mission


def save_resource(kind, resource_id, payload):
    revision, snapshot = store.read()
    active = [mission for mission in snapshot["missions"] if mission["status"] not in DONE]
    record = resources.edit(snapshot, kind, resource_id, payload, active)
    if not store.write(revision, snapshot):
        raise HTTPException(409, "Inventory changed. Refresh and try again.")
    return record


@app.post("/api/units", status_code=201, dependencies=[Depends(auth.administrator)])
def add_unit(payload: resources.UnitInput):
    return save_resource("units", None, payload)


@app.put("/api/units/{resource_id}", dependencies=[Depends(auth.administrator)])
def edit_unit(resource_id: str, payload: resources.UnitInput):
    return save_resource("units", resource_id, payload)


@app.delete("/api/units/{resource_id}", status_code=204, dependencies=[Depends(auth.administrator)])
def delete_unit(resource_id: str):
    save_resource("units", resource_id, None)


@app.post("/api/hospitals", status_code=201, dependencies=[Depends(auth.administrator)])
def add_hospital(payload: resources.HospitalInput):
    return save_resource("hospitals", None, payload)


@app.put("/api/hospitals/{resource_id}", dependencies=[Depends(auth.administrator)])
def edit_hospital(resource_id: str, payload: resources.HospitalInput):
    return save_resource("hospitals", resource_id, payload)


@app.delete("/api/hospitals/{resource_id}", status_code=204, dependencies=[Depends(auth.administrator)])
def delete_hospital(resource_id: str):
    save_resource("hospitals", resource_id, None)


frontend = Path(__file__).resolve().parents[1] / "web" / "dist"
if frontend.is_dir():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="dashboard")
