"""Relational index of the dispatch snapshot. Written in the same transaction."""
import json


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS srs_requests (
       id TEXT PRIMARY KEY, created_by TEXT REFERENCES accounts(username) ON DELETE SET NULL,
       report_id TEXT UNIQUE, status TEXT NOT NULL, payload TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS srs_ambulances (id TEXT PRIMARY KEY)""",
    """CREATE TABLE IF NOT EXISTS srs_hospitals (id TEXT PRIMARY KEY)""",
    """CREATE TABLE IF NOT EXISTS srs_assignments (
       request_id TEXT PRIMARY KEY REFERENCES srs_requests(id),
       ambulance_id TEXT NOT NULL REFERENCES srs_ambulances(id),
       hospital_id TEXT NOT NULL REFERENCES srs_hospitals(id))""",
    """CREATE TABLE IF NOT EXISTS srs_routes (
       request_id TEXT NOT NULL REFERENCES srs_requests(id), ordinal INTEGER NOT NULL,
       payload TEXT NOT NULL, PRIMARY KEY(request_id, ordinal))""",
    """CREATE TABLE IF NOT EXISTS srs_notifications (
       request_id TEXT NOT NULL REFERENCES srs_requests(id), ordinal INTEGER NOT NULL,
       payload TEXT NOT NULL, PRIMARY KEY(request_id, ordinal))""",
)


def initialize(connection, p):
    if p == "?":
        connection.execute("BEGIN IMMEDIATE")
    payload = connection.execute(
        "SELECT payload FROM dispatch_state WHERE id=1" + ("" if p == "?" else " FOR UPDATE")).fetchone()[0]
    for sql in SCHEMA:
        connection.execute(sql)
    sync(connection, p, {}, json.loads(payload))


def incident_records(snapshot):
    if isinstance(snapshot, list):
        return {m["id"]: m for m in snapshot}
    records = dict(snapshot.get("requests", {}))
    records.update({m["id"]: m for m in snapshot.get("missions", [])})
    return records


def sync(connection, p, previous, snapshot):
    old = incident_records(previous)
    for key, record in incident_records(snapshot).items():
        before = old.get(key, {})
        if before == record:
            continue
        actor = record.get("created_by")
        payload = json.dumps({name: record.get(name) for name in
                              ("location", "scene_point", "category", "severity", "created_at")})
        connection.execute(
            f"""INSERT INTO srs_requests (id,created_by,report_id,status,payload)
            VALUES ({p},(SELECT username FROM accounts WHERE username={p}),{p},{p},{p})
            ON CONFLICT(id) DO UPDATE SET status=excluded.status,payload=excluded.payload,
            report_id=excluded.report_id""",
            (key, actor, record.get("report_id"), record["status"], payload))
        unit, hospital = record.get("unit"), record.get("hospital")
        if unit and hospital and hospital["id"] != (before.get("hospital") or {}).get("id"):
            connection.execute(f"INSERT INTO srs_ambulances VALUES ({p}) ON CONFLICT DO NOTHING", (unit["id"],))
            connection.execute(f"INSERT INTO srs_hospitals VALUES ({p}) ON CONFLICT DO NOTHING", (hospital["id"],))
            connection.execute(f"INSERT INTO srs_assignments VALUES ({p},{p},{p}) ON CONFLICT(request_id) DO UPDATE SET hospital_id=excluded.hospital_id",
                               (key, unit["id"], hospital["id"]))
        for table, field in (("srs_routes", "route_history"), ("srs_notifications", "events")):
            entries = record.get(field, [])
            start = len(before.get(field, []))
            for index, event in enumerate(entries[start:], start):
                if field == "events" and "position updated" in event["message"].lower():
                    continue
                connection.execute(f"INSERT INTO {table} VALUES ({p},{p},{p}) ON CONFLICT DO NOTHING",
                                   (key, index, json.dumps(event)))
