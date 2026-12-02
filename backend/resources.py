"""Validate inventory changes against the current dispatch snapshot."""
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated

from . import geography
from .routing import CITIES, DEFAULT_CITY

ResourceId = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9-]{1,19}$")]
Facility = Literal["Emergency", "ICU", "Trauma"]


class UnitInput(BaseModel):
    id: ResourceId
    city: str | None = None
    node: int | None = None
    point: tuple[float, float] | None = None
    label: str = Field(default="", max_length=140)
    advanced: bool
    in_service: bool = True


class HospitalInput(BaseModel):
    id: ResourceId
    city: str | None = None
    name: str = Field(min_length=2, max_length=100)
    node: int
    beds: int = Field(ge=0, le=5000)
    facilities: list[Facility] = Field(min_length=1, max_length=3)


def edit(snapshot, kind, resource_id, payload, active):
    records = snapshot[kind]
    existing = next((record for record in records if record["id"] == resource_id), None)
    if resource_id is not None and existing is None:
        raise HTTPException(404, "Resource not found.")
    key = "unit" if kind == "units" else "hospital"
    reservations = sum(m[key]["id"] == resource_id for m in active)
    if payload is None:
        if reservations:
            raise HTTPException(409, "This resource has an active dispatch.")
        records.remove(existing)
        snapshot.setdefault('retired_ids', {}).setdefault(kind, []).append(resource_id)
        return
    if kind == "units" and payload.point is not None:
        geography.check_point(payload.point)
        record = {**payload.model_dump(exclude={"node"}), "city": geography.GEOGRAPHIC,
                  "label": payload.label.strip() or "Selected map location"}
    else:
        city = payload.city or (existing["city"] if existing else DEFAULT_CITY)
        if city not in CITIES or payload.node not in CITIES[city]["nodes"]:
            raise HTTPException(422, "Select a coordinate or a legacy simulation map node.")
        record = {**payload.model_dump(exclude_none=True), "city": city}
    if existing and record["city"] != existing["city"]:
        raise HTTPException(422, "The resource location type cannot change.")
    if existing and record["id"] != resource_id:
        raise HTTPException(422, "The resource ID cannot change.")
    if kind == "units" and not existing and record["id"].startswith("TMP-"):
        raise HTTPException(422, "This prefix belongs to temporary simulated ambulances.")
    if not existing and any(item["id"] == record["id"] for item in records):
        raise HTTPException(409, "That resource ID is already in use.")
    if not existing and record["id"] in snapshot.get("retired_ids", {}).get(kind, []):
        raise HTTPException(409, "A retired resource ID cannot be reused.")
    if kind == "units":
        record["type"] = "Advanced life support" if record["advanced"] else "Basic life support"
        if reservations:
            raise HTTPException(409, "Finish the active dispatch before editing this unit.")
    else:
        record["name"] = record["name"].strip()
        if len(record["name"]) < 2:
            raise HTTPException(422, "Enter a hospital name.")
        record["facilities"] = list(dict.fromkeys(record["facilities"]))
        if reservations and (record["beds"] < reservations or
                             set(record["facilities"]) != set(existing["facilities"]) or
                             record["node"] != existing["node"]):
            raise HTTPException(409, "Keep the facilities, node and reserved capacity for active dispatches.")
    if existing:
        records[records.index(existing)] = record
    else:
        records.append(record)
    return record
