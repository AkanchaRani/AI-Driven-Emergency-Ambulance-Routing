"""Reports and durable notification read markers derived from mission activity."""
from collections import Counter
from datetime import datetime
from statistics import mean
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from . import auth, history, store

router = APIRouter(prefix="/api")


def initialize():
    with store.connection() as (conn, _):
        conn.execute("CREATE TABLE IF NOT EXISTS notification_reads "
                     "(username TEXT NOT NULL REFERENCES accounts(username), "
                     "event_id TEXT NOT NULL, PRIMARY KEY (username, event_id))")


def visible_missions(snapshot, user):
    missions = snapshot["missions"]
    if user["role"] != "crew":
        return missions
    return [{k: v for k, v in mission.items() if k not in ({"severity_history"} if mission.get("crew_controlled") else {"patient", "notes", "description", "severity_history"})}
            for mission in missions if mission["unit"]["id"] == user["unit_id"]]


def incident_events(user, *, progress=False):
    events = [
        {"id": f'{mission["id"]}:{index}', "mission_id": mission["id"],
         "location": mission["location"], "city": mission["city"],
         "message": event["message"], "time": event["time"]}
        for mission in visible_missions(store.read()[1], user)
        for index, event in enumerate(mission["events"])
        if progress or "position updated" not in event["message"].lower()
    ]
    events.sort(key=lambda event: event["time"], reverse=True)
    return events[:50]


@router.get("/activity")
def activity(user: Annotated[dict, Depends(auth.staff)]):
    return incident_events(user, progress=True)


@router.get("/notifications")
def inbox(user: Annotated[dict, Depends(auth.staff)]):
    events = incident_events(user)
    with store.connection() as (conn, p):
        read = {row[0] for row in conn.execute(
            f"SELECT event_id FROM notification_reads WHERE username = {p}", (user["username"],))}
    return [{**event, "read": event["id"] in read} for event in events]


class ReadNotifications(BaseModel):
    ids: list[str] = Field(max_length=50)


@router.post("/notifications/read", status_code=204)
def mark_read(payload: ReadNotifications, user: Annotated[dict, Depends(auth.staff)]):
    visible = {event["id"] for event in incident_events(user)}
    with store.connection() as (conn, p):
        for event_id in visible.intersection(payload.ids):
            conn.execute(f"INSERT INTO notification_reads VALUES ({p}, {p}) ON CONFLICT DO NOTHING",
                         (user["username"], event_id))


@router.get("/reports", dependencies=[Depends(auth.administrator)])
def report():
    _, snapshot = store.read()
    missions = snapshot["missions"]
    statuses = Counter(mission["status"] for mission in missions)
    severity = Counter(mission.get("severity") or "Unspecified" for mission in missions)
    assignments = Counter(mission["unit"]["id"] for mission in missions)
    busy = {mission["unit"]["id"] for mission in missions
            if mission["status"] not in ("Completed", "Cancelled")}
    pickup_intervals = []
    for mission in missions:
        events = mission["events"]
        arrival = next((event for event in events if event["message"].startswith("Scene reached")), None)
        if arrival:
            elapsed = datetime.fromisoformat(arrival["time"]) - datetime.fromisoformat(events[0]["time"])
            pickup_intervals.append(elapsed.total_seconds())
    recommendations = {}
    for mission in missions:
        for candidate in mission.get("hospital_history", []):
            item = recommendations.setdefault(candidate["id"], {"name": candidate["name"], "offered": 0, "selected": 0})
            item["offered"] += 1
            item["selected"] += candidate["selected"]
    return {"total": len(missions), "statuses": statuses, "severity": severity,
            "assignments": assignments, "busy_units": len(busy), "fleet_units": len(snapshot["units"]),
            "mean_demo_pickup_seconds": round(mean(pickup_intervals), 1) if pickup_intervals else None,
            "awaiting_dispatch": sum(r["status"] == "Awaiting dispatch" for r in snapshot.get("requests", {}).values()),
            "severity_overrides": sum(len(m.get("severity_history", [])) for m in missions),
            "recorded_hospital_plans": sum(bool(m.get("hospital_history")) for m in missions),
            "hospital_recommendations": sorted(recommendations.values(), key=lambda item: (-item["selected"], item["name"])),
            "routes_recorded": sum(len(m.get("route_history", [])) for m in missions),
            "performance": history.performance(snapshot)}
