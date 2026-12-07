"""Single-row dispatch state with atomic revisions in SQLite or PostgreSQL."""
from contextlib import contextmanager
import json
import os
import sqlite3

from psycopg import Error as PostgresError, connect

from . import relationships
from .routing import DEFAULT_CITY, HOSPITALS, UNITS, extra_inventory

DATABASE_URL = os.environ.get("DATABASE_URL")
DB_PATH = os.environ.get("AMBULANCE_DB", "ambulance-demo.sqlite3")


@contextmanager
def connection():
    if DATABASE_URL:
        with connect(DATABASE_URL, connect_timeout=5) as conn:
            yield conn, "%s"
    else:
        conn = sqlite3.connect(DB_PATH)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            with conn:
                yield conn, "?"
        finally:
            conn.close()


def initialize():
    with connection() as (conn, p):
        conn.execute("CREATE TABLE IF NOT EXISTS dispatch_state "
                     "(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)")
        conn.execute(f"INSERT INTO dispatch_state VALUES (1, 0, {p}) "
                     "ON CONFLICT (id) DO NOTHING", ("[]",))


def read():
    with connection() as (conn, _):
        revision, payload = conn.execute(
            "SELECT revision, payload FROM dispatch_state WHERE id=1").fetchone()
    snapshot = json.loads(payload)
    if isinstance(snapshot, list):
        snapshot = {"missions": snapshot, "units": UNITS, "hospitals": HOSPITALS}
        # Each request owns its copy, including seeded resources on a legacy database.
        snapshot = json.loads(json.dumps(snapshot))
    if not snapshot.get("multi_city"):
        units, hospitals = extra_inventory()
        # An existing custom ID takes precedence over a new demo seed.
        for kind, seeds in (("units", units), ("hospitals", hospitals)):
            ids = {item["id"] for item in snapshot[kind]} | set(snapshot.get("retired_ids", {}).get(kind, []))
            snapshot[kind].extend(item for item in seeds if item["id"] not in ids)
        snapshot["multi_city"] = True
    for kind in ("units", "hospitals", "missions"):
        for item in snapshot[kind]:
            item.setdefault("city", DEFAULT_CITY)
    return revision, snapshot


def initialize_relationships():
    with connection() as (conn, p):
        relationships.initialize(conn, p)


def write(revision, snapshot, *, report_photos=None):
    with connection() as (conn, p):
        previous = conn.execute(f"SELECT payload FROM dispatch_state WHERE id=1 AND revision={p}",
                                (revision,)).fetchone()
        if previous is None:
            return False
        result = conn.execute(
            f"UPDATE dispatch_state SET revision = revision + 1, payload = {p} "
            f"WHERE id=1 AND revision={p}", (json.dumps(snapshot), revision))
        if result.rowcount != 1:
            return False
        relationships.sync(conn, p, json.loads(previous[0]), snapshot)
        if report_photos:
            report_id, photos = report_photos
            for ordinal, content in enumerate(photos):
                conn.execute(f"INSERT INTO public_report_photos VALUES ({p},{p},{p})",
                             (report_id, ordinal, content))
        return True
