"""Structured mission audit and descriptive simulation analytics."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import mean, median

from .models import SEVERITY_FIELDS

LEVELS = ("Low", "Moderate", "High", "Critical")
CLOSED = {"Completed", "Cancelled"}


def assess(incident, prediction):
    # An unavailable prediction stays unavailable unless explicitly overridden.
    override = incident.severity_override
    if override is not None:
        return override.level
    return prediction


def severity_entry(before, after, reason, actor, timestamp):
    return {"before": before, "after": after, "reason": reason, "actor": actor, "time": timestamp}


def match_patterns(category, observations, missions):
    empty = {"sample": 0, "exact": 0, "severity": {}, "outcomes": {}}
    if not isinstance(observations, dict) or not all(
            type(observations.get(key)) is bool for key in SEVERITY_FIELDS):
        return empty
    matches = []
    for mission in missions:
        previous = mission.get("observations")
        if mission["category"] != category or mission.get("observations_reviewed") is False or not isinstance(previous, dict) or not all(
                type(previous.get(key)) is bool for key in SEVERITY_FIELDS):
            continue
        distance = sum(observations[key] != previous[key] for key in SEVERITY_FIELDS)
        if distance <= 1:
            matches.append((distance, mission["status"], mission.get("severity") or "Unspecified"))
    return {
        "sample": len(matches), "exact": sum(distance == 0 for distance, _, _ in matches),
        "severity": dict(Counter(severity for _, _, severity in matches)),
        "outcomes": dict(Counter(status for _, status, _ in matches)),
    }


def leg_record(leg, stage, traffic, actor, timestamp, decision):
    return {"stage": stage, "traffic": traffic, "actor": actor, "time": timestamp,
            "decision": decision, "source": leg["source"], "km": leg["km"], "eta": leg["eta"],
            "points": leg["points"]}


def hospital_choices(plan, selected):
    return [
        {"id": item["id"], "name": item["name"], "selected": item["id"] == selected,
         "rank": index, "km": item["leg"]["km"], "eta": item["leg"]["eta"],
         "road_eta": item["leg"].get("road_eta"),
         "source": item["leg"]["source"], "facilities": item.get("facilities", []),
         "simulated_beds": item.get("beds"),
         "reason": item.get("reason", "Meets simulated facility and capacity requirements. Ranked by ETA and distance.")}
        for index, item in enumerate(plan["hospitals"], 1)
    ]


def elapsed_seconds(start, end):
    try:
        return max(0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
    except (TypeError, ValueError):
        return None


def metric(values):
    if not values:
        return {"sample": 0, "mean": None, "median": None}
    return {"sample": len(values), "mean": round(mean(values), 2), "median": round(median(values), 2)}


def performance(snapshot):
    assignments = Counter()
    completed = Counter()
    busy_minutes = Counter()
    reserved_seconds = Counter()
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=7)
    pickup, transport, wall_pickup = [], [], []
    simulated = {"pickup": pickup, "transport": transport}
    for mission in snapshot["missions"]:
        unit_id = mission["unit"]["id"]
        assignments[unit_id] += 1
        completed[unit_id] += mission["status"] == "Completed"
        try:
            dispatch_time = datetime.fromisoformat(mission["events"][0]["time"])
            close = datetime.fromisoformat(mission["events"][-1]["time"]) if mission["status"] in CLOSED else end
            reserved_seconds[unit_id] += max(0, (min(close, end) - max(start, dispatch_time)).total_seconds())
        except (IndexError, TypeError, ValueError):
            pass
        totals = mission.get("simulated_minutes", {})
        if totals:
            busy_minutes[unit_id] += sum(totals.values())
        for stage, values in simulated.items():
            if stage in mission.get("simulation_milestones", []) and stage in totals:
                values.append(totals[stage])
        arrival = next((event for event in mission["events"] if event["message"].startswith("Scene reached")), None)
        if arrival:
            elapsed = elapsed_seconds(mission["events"][0]["time"], arrival["time"])
            if elapsed is not None:
                wall_pickup.append(elapsed)
    total = sum(assignments.values())
    return {"pickup": metric(pickup), "transport": metric(transport), "wall_pickup": metric(wall_pickup),
            "units": [{"id": uid, "assignments": assignments[uid], "completed": completed[uid],
                       "assignment_share": round(100 * assignments[uid] / total, 1) if total else 0,
                       "reservation_percent_7d": round(min(100, 100 * reserved_seconds[uid] / (7 * 86400)), 3),
                       "simulated_busy_minutes": round(busy_minutes[uid], 2) if uid in busy_minutes else None}
                      for uid in sorted(set(assignments) | {u["id"] for u in snapshot["units"]})]}
