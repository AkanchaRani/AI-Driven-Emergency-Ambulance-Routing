"""Operator-reviewed destination changes for mapped simulation missions."""
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints

from . import auth, geography, history, store

router = APIRouter(prefix="/api/missions")
ELIGIBLE = {"Accepted", "En route to scene", "At pickup", "Pickup Confirmed", "En route to hospital"}


class RequestChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hospital_id: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def eligible(mission):
    return (mission.get("scene_point") is not None and mission.get("crew_controlled")
            and mission["status"] in ELIGIBLE)


def pending(mission):
    return next((item for item in mission.get("destination_changes", [])
                 if item["status"] == "Pending"), None)


def close_pending(mission, actor, time):
    proposal = pending(mission)
    if proposal and not eligible(mission):
        proposal.update(status="Closed", decided_at=time, decided_by=actor)


def load(mission_id, crew=None):
    revision, snapshot = store.read()
    mission = next((item for item in snapshot["missions"] if item["id"] == mission_id), None)
    if not mission or (crew and mission["unit"]["id"] != crew["unit_id"]):
        raise HTTPException(404, "Dispatch not found.")
    if not eligible(mission):
        raise HTTPException(409, "Destination changes require an accepted mapped mission before hospital arrival.")
    return revision, snapshot, mission


def assigned_crew(user: Annotated[dict, Depends(auth.staff)]):
    if user["role"] != "crew":
        raise HTTPException(403, "Only assigned ambulance personnel can request a destination change.")
    return user


def route_origin(mission):
    return mission["position"] if mission["status"] == "En route to hospital" else mission["scene_point"]


def alternative_records(mission):
    records, warning = geography.discover(route_origin(mission))
    return [h for h in records if h["id"] != mission["hospital"]["id"]], warning


def destination(hospital):
    return {field: hospital[field] for field in ("id", "name", "point", "address") if field in hospital}


@router.get("/{mission_id}/destination-change/options")
def options(mission_id: str, user: Annotated[dict, Depends(assigned_crew)]):
    _, _, mission = load(mission_id, crew=user)
    if pending(mission):
        raise HTTPException(409, "This mission already has a pending destination request.")
    records, warning = alternative_records(mission)
    _, ranked, route_warning = geography.route_options(route_origin(mission), [], records, mission["traffic"])
    return {
        "hospitals": [{**destination(h), "road_km": h["leg"]["km"] if h["leg"]["road_eta"] is not None else None,
                       "road_eta": h["leg"]["road_eta"]} for h in ranked],
        "warning": bool(warning or route_warning),
    }


@router.post("/{mission_id}/destination-change", status_code=201)
def request_change(mission_id: str, payload: RequestChange, user: Annotated[dict, Depends(assigned_crew)]):
    revision, snapshot, mission = load(mission_id, crew=user)
    if pending(mission):
        raise HTTPException(409, "This mission already has a pending destination request.")
    records, warning = alternative_records(mission)
    hospital = next((h for h in records if h["id"] == payload.hospital_id), None)
    if not hospital:
        if warning and not records:
            raise HTTPException(503, "Mapped hospital discovery is unavailable. Try again.")
        raise HTTPException(422, "Select an alternative from the mapped hospital options.")
    time = timestamp()
    proposal = {"id": uuid4().hex, "status": "Pending", "previous": destination(mission["hospital"]),
                "proposed": destination(hospital), "reason": payload.reason,
                "requested_by": user["username"], "requested_at": time,
                "decided_by": None, "decided_at": None}
    mission.setdefault("destination_changes", []).append(proposal)
    mission["events"].append({
        "message": (f'Hospital change requested: {proposal["previous"]["name"]} → '
                    f'{proposal["proposed"]["name"]}. Reason: {proposal["reason"]}'),
        "time": time, "actor": user["username"], "action": "hospital_change_requested",
    })
    if not store.write(revision, snapshot):
        raise HTTPException(409, "Dispatch updated while submitting. Refresh and try again.")
    return proposal


@router.patch("/{mission_id}/destination-change/{proposal_id}")
def decide(mission_id: str, proposal_id: str, payload: Decision,
           user: Annotated[dict, Depends(auth.current_user)]):
    auth.dispatcher(user)
    for _ in range(3):
        revision, snapshot, mission = load(mission_id)
        proposal = pending(mission)
        if not proposal or proposal["id"] != proposal_id:
            raise HTTPException(409, "This destination request is no longer pending.")
        time = timestamp()
        if payload.decision == "approve":
            hospital = proposal["proposed"]
            origin = route_origin(mission)
            routes = geography.road_legs([origin, hospital["point"]], mission["traffic"])
            if not routes:
                raise HTTPException(503, "Road routing is unavailable. The current destination is unchanged.")
            leg = routes[0]
            if mission["status"] == "En route to hospital":
                if leg["points"][0] != origin:
                    leg = {**leg, "points": [origin, *leg["points"]]}
                mission["leg"] = leg
            mission["hospital"] = {**hospital, "leg": leg}
            mission.setdefault("route_history", []).append(history.leg_record(
                leg, "Hospital", mission["traffic"], user["username"], time, "Approved destination change"))
        status = "Approved" if payload.decision == "approve" else "Rejected"
        proposal.update(status=status, decided_by=user["username"], decided_at=time)
        mission["events"].append({
            "message": f'Hospital change {status.lower()}: {proposal["proposed"]["name"]}',
            "time": time, "actor": user["username"], "action": f"hospital_change_{status.lower()}",
        })
        if store.write(revision, snapshot):
            return proposal
    raise HTTPException(409, "Dispatch kept changing during review. Refresh and try again.")
