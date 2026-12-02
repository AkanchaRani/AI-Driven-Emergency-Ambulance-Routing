# PulseRoute

PulseRoute is an MCA academic prototype for AI-assisted emergency reporting, ambulance routing and dispatch simulation at Lovely Professional University.

**Academic simulation only. PulseRoute cannot contact emergency services. For a real emergency in India, call 112.** Use fictional scenarios, contacts and images. Locations can come from public map data. Ambulance assignments, movement, traffic and severity estimates are simulated. Mapped hospitals do not imply verified availability or treatment suitability.

## What works

- Public users and guests can submit reports and check their status using a private tracking code. Registered users can revisit their reports.
- Administrators approve staff registrations and manage the simulated fleet. Staff approval refers to application access.
- Emergency operators review reports, compare routes and mapped hospitals, and manually allocate an ambulance and hospital.
- Assigned ambulance personnel accept their assignment, start each simulated journey, confirm pickup and hospital arrival, and complete the mission.
- Leaflet displays OpenStreetMap tiles and simulated tracking. OSRM supplies road routes when available, with a labeled simulation fallback.
- Academic scikit-learn models estimate severity from explicitly reviewed observations and estimate travel times. Optional Gemini assistance supports project help and reviewable text summaries, with manual reporting and offline help available.
- Browser dictation is available in supported browsers. The application provides a Help Center, support tickets, notifications and incident history.

## Stack and structure

| Layer | Implementation |
| --- | --- |
| Web | React, Vite, JavaScript, CSS, Leaflet, Lucide |
| API | Python 3.12, FastAPI, Uvicorn |
| Storage | SQLite by default, optional PostgreSQL via psycopg |
| Simulation | scikit-learn, Pandas, OSRM and a weighted road-graph fallback |
| Geographic data | OpenStreetMap, Overpass and configurable geocoding |

- `web/` contains the landing page, portal and dashboards.
- `backend/` contains API routes, authentication, storage, ML and routing.
- `tests/` contains backend regression tests.
- `docs/` contains architecture, API and academic experiment notes.

## Run locally

Use Python 3.12 and Node.js 24. From the repository root, create and activate a virtual environment. Windows activation is `.\.venv\Scripts\Activate.ps1`. On macOS or Linux use `source .venv/bin/activate`.

```sh
python -m venv .venv
# Activate the environment here.
python -m pip install -r requirements.txt
python -m backend.setup_admin
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Run the administrator setup once per new database. Enter the password in the masked prompt. SQLite initializes locally. The API documentation is at http://127.0.0.1:8000/docs.

In a second terminal:

```sh
cd web
npm ci
npm run dev
```

Open http://localhost:5173/ for the landing page and http://localhost:5173/?view=login for sign-in. For team onboarding, PostgreSQL, optional providers and verification, see [TEAM_SETUP.md](TEAM_SETUP.md).

## Validate

```sh
python -m unittest discover -s tests
npm --prefix web run build
```

The production build is written to `web/dist`. FastAPI can serve this build after restart. The backend regression tests use isolated data.

## Team responsibilities

The four MCA workstreams cover maps and routing, backend and database, frontend, and AI/ML. The team shares integration, testing, documentation and demonstration responsibilities. See [architecture](docs/ARCHITECTURE.md), [API](docs/API.md) and [academic experiments](docs/ALGORITHM-AND-EXPERIMENT.md).

For cloud setup and account provisioning, see [Deployment](docs/DEPLOYMENT.md).
