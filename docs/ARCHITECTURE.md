# PulseRoute architecture and storage

```mermaid
flowchart LR
    U["Administrator · emergency operator · ambulance crew"]
    UI["React dashboard and Leaflet map"]
    API["FastAPI · cookie sessions and role checks"]
    ML["Synthetic severity and ETA models"]
    Route["Weighted Dijkstra and stability policy"]
    OSRM["Optional OSRM service"]
    DB[("SQLite or PostgreSQL")]
    U --> UI
    UI --> API
    API --> ML
    API --> Route
    Route -. optional .-> OSRM
    API --> DB
```

The server derives availability from inventory and active missions on each revision. Dispatch records contain the patient details, operator, assigned unit and hospital, current leg, status and append-only activity. Administrators manage resource records through the API. Crew accounts receive only incidents for their assigned unit, with patient and contact fields suppressed. The browser map uses the simulation graph by default.

## Database schema

The live DDL is in `backend/store.py`, `backend/auth.py` and `backend/operations.py`. It is compatible with SQLite and PostgreSQL.

| Table | Columns and constraints |
|---|---|
| `dispatch_state` | `id INTEGER PRIMARY KEY`, `revision INTEGER NOT NULL`, `payload TEXT NOT NULL`. The application uses row 1. |
| `accounts` | `username TEXT PRIMARY KEY`, `role TEXT NOT NULL`, `salt TEXT NOT NULL`, `password_hash TEXT NOT NULL`, nullable `unit_id TEXT`. |
| `login_sessions` | `token_hash TEXT PRIMARY KEY`, `username TEXT NOT NULL REFERENCES accounts(username)`, `expires BIGINT NOT NULL` in Unix seconds. |
| `notification_reads` | `username TEXT NOT NULL REFERENCES accounts(username)`, `event_id TEXT NOT NULL`, composite primary key over both fields. |

The dispatch payload is a JSON object with `missions`, `units`, `hospitals` and optional `retired_ids`. Mission assignments refer to inventory IDs and retain historical copies of the assigned resources. The API validates these relationships against the same revision it commits. A notification ID combines incident ID and the event's append-only index. Notifications are generated from durable activity records and read markers are stored per account. The newest 50 visible events are returned.

## Upgrade an existing deployment

1. Stop writes and back up the existing database. Copy the SQLite file with the app stopped, or back up the PostgreSQL database with your current database tooling.
2. Point this version at the same `AMBULANCE_DB` file or `DATABASE_URL` and start FastAPI. Startup creates the additive tables. For a previous authentication development build, it also adds a nullable unit_id column, keeping existing account roles and sessions.
3. A legacy payload containing a bare mission list is read alongside the seeded fleet and hospital inventory. The first successful dispatch, patient or inventory write stores the new object structure while retaining the old missions and event history. Previous severity values remain on historical records.
4. Provision an administrator and the required roles using the README. Confirm that prior incidents appear in history. Restore the database backup if you need to roll back to the previous release.

A single revision keeps the academic implementation small and makes the assignment invariant easy to verify. It serializes competing writes across the fleet. Independent cities or busy fleets would benefit from indexing, normalized allocation tables and a narrower transaction scope.



The city registry in backend/routing.py defines independent simulation graphs and resources. The dispatch snapshot migrates older resources and missions to the legacy city and seeds the two additional cities once. The admin_setup table holds one completion flag and provides the transaction lock for role changes. The permission_audit table records timestamps, actors, target accounts, actions, role changes and optional unit assignments. No credentials are stored in the audit. Local filesystem and database administration remain trusted boundaries.

The support_tickets table stores an owner, category, subject, description, status, latest administrator reply, responder and update time. Startup creates it without changing the dispatch snapshot. The Help Center gateways keep chat prompts and tickets outside the route and model pipelines. Dashboard subscriptions use authenticated polling and the dispatch revision.

Public report records live in the versioned dispatch snapshot so report linkage and mission creation commit atomically. The public_limits table enforces shared rate windows across processes, and public_secret stores an installation salt for network-address buckets. Public tracking tokens are stored as hashes. Public responses are projected from the report and linked mission status without exposing either record.
