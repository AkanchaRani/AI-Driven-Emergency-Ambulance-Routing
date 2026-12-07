# PulseRoute — AI-Driven Emergency Ambulance Routing System

**From first report to hospital arrival, in an accountable dispatch simulation.**

![Frontend](https://img.shields.io/badge/frontend-React%2019%20%2B%20Vite%208-087f8c) ![Backend](https://img.shields.io/badge/backend-FastAPI%20%2B%20Python%203.12-163449) ![Release verification](https://img.shields.io/badge/2059d78-71%20backend%20tests%20passed-238636) ![Build verification](https://img.shields.io/badge/2059d78-production%20build%20passed-238636)

![PulseRoute landing page](docs/screenshots/landing.jpg)

## Contents

- [Project Overview](#project-overview) · [Live Demonstration](#live-demonstration) · [Key Features](#key-features)
- [Role-Based Dashboards](#role-based-dashboards) · [Technology Stack](#technology-stack) · [System Architecture](#system-architecture) · [Complete Project Workflow](#complete-project-workflow)
- [Research Contribution](#research-contribution) · [AI/ML Model Evaluation](#aiml-model-evaluation) · [Experimental Results](#experimental-results) · [Project Screenshots](#project-screenshots)
- [Installation and Setup](#installation-and-setup) · [Project Folder Structure](#project-folder-structure) · [API and Database Overview](#api-and-database-overview) · [Security and Privacy](#security-and-privacy)
- [Testing and Verification](#testing-and-verification) · [Deployment Architecture](#deployment-architecture) · [Known Limitations and Future Scope](#known-limitations-and-future-scope) · [Project Team and Supervisor](#project-team-and-supervisor) · [Acknowledgements and License Information](#acknowledgements-and-license-information)

## Project Overview

Emergency reporting, vehicle allocation, routing and hospital selection involve decisions that can be difficult to coordinate when information sits in separate systems. PulseRoute brings those decisions into a shared academic simulator. The project aims to capture reviewable reports, compare simulated resources and routes, prevent double allocation and make mission progress visible to authorized users.

> **Academic simulation only.** Use fictional reports, contacts and images. Ambulance movement, capacity, traffic and model estimates are simulated. PulseRoute cannot contact emergency services. For a real emergency in India, call **112**.

## Live Demonstration

| Service | Link |
| --- | --- |
| Frontend | [PulseRoute on Vercel](https://pulseroute-alpha.vercel.app/) |
| Backend | [Render backend](https://pulseroute-api.onrender.com) · [Readiness endpoint](https://pulseroute-api.onrender.com/api/ready) |
| API documentation | [Hosted Swagger UI](https://pulseroute-api.onrender.com/docs) · [Repository API guide](docs/API.md) · [Local Swagger UI](http://127.0.0.1:8000/docs) |

Application release documented here: [2059d78](https://github.com/AkanchaRani/AI-Driven-Emergency-Ambulance-Routing/commit/2059d7869a8ee88d4a5a324e03f09c1e652f4fcd).

## Key Features

- **Location and intake** — India-wide mapped location lookup, manual pins, browser dictation and optional Gemini extraction with editable English summaries. Attach up to five JPEG, PNG or WebP images from gallery and camera. Originals up to 15 MB each are compressed before upload, validated and stripped of metadata.
- **Decision support** — Random Forest severity prediction from explicitly known and reviewed inputs, ML-based ETA estimation, weighted Dijkstra routing and OSRM road routing when configured and available. Simulated routes have a labeled fallback.
- **Allocation and hospital comparison** — Atomic resource reservation, stability-aware rerouting on the simulation graph and comparison of operator-selected service requirements against mapped department tags. The geographic rank reflects travel estimates. Missing services and current availability remain unknown or unverified.
- **Destination changes** — Assigned personnel submit a proposed mapped hospital and reason. The operator approves or rejects the request. Approval updates the affected simulated route and tracking.
- **Private tracking** — Short report IDs with a separate secure credential in the private link. Earlier tracking codes remain supported.
- **Account security** — Email-verified registration, username and password recovery, academic staff registry matching and mailbox checks, administrative approval, and Super Admin search, role changes, suspension, reactivation, reset requests and deletion-impact review.
- **Operations and support** — Current authorized mission answers in the multilingual AI Assistant, offline help, Help Center tickets, notifications, analytics and incident history.

## Role-Based Dashboards

| Role | Main responsibilities |
| --- | --- |
| Public User | Submit a simulated report, manage recovery email, revisit owned reports and privately track status. |
| Emergency Operator | Review reports and observations, compare resources and hospitals, allocate resources and decide destination changes. |
| Ambulance Personnel | Work with assigned missions, control simulated travel and confirmations, and request destination changes. |
| Administrator and Super Admin | Manage operational resources, staff approvals, analytics and support. Super Admin adds privileged account management, staff registry administration and permission auditing. |

## Technology Stack

| Layer | Repository versions and services |
| --- | --- |
| Frontend | React and React DOM ^19.3.1, Vite ^8.3.8, Leaflet ^1.9.4, Lucide React ^1.77.0, JavaScript and CSS |
| Backend | Python 3.12, FastAPI >=0.115 and <1, Uvicorn >=0.34 and <1, HTTPX >=0.28 and <1, Pillow 13.0.0 |
| Database | SQLite locally, PostgreSQL through psycopg 3.2–3.x, Neon for hosted persistence |
| AI and ML | Pandas >=2.2 and <4, scikit-learn >=1.6 and <2, Random Forest classifier and regressor, configurable Gemini API |
| Maps and routing | OpenStreetMap, Overpass, configurable geocoding, Leaflet, OSRM and the internal weighted graph |
| Email and hosting | Brevo with configurable Resend alternative, GitHub, Vercel, Render and Neon |

Frontend dependencies are resolved by [the npm lockfile](web/package-lock.json). Backend ranges are defined in [requirements.txt](requirements.txt).

## System Architecture

```mermaid
flowchart LR
    Browser["Public portal and role-based dashboards"] --> Vercel["React and Leaflet on Vercel"]
    Vercel -->|Same-origin API rewrite| API["FastAPI on Render"]
    Browser -->|Map tiles| OSM["OpenStreetMap tile service"]
    API --> DB["Neon PostgreSQL or local SQLite"]
    API --> Models["Severity, ETA and resource allocation"]
    API --> Maps["Geocoder, Overpass and OSRM"]
    API --> Gemini["Gemini text assistance"]
    API --> Mail["Brevo or configured Resend"]
    Mail --> Inbox["User mailbox verification"]
```

FastAPI enforces session and role checks. It persists accounts, report attachments, incident state and audit records. Map providers supply geographic information, while the application controls simulated decisions and movement. Gemini supports reviewable text assistance, and the Assistant reads authorized mission facts from current application records. See [Architecture](docs/ARCHITECTURE.md).

## Complete Project Workflow

1. A public user selects a location, describes a fictional incident and optionally adds attachments or reviews an AI-generated summary.
2. The operator reviews or corrects the report and confirms any supported observations. Severity is unavailable until the required inputs are known and reviewed.
3. The operator compares eligible resources, travel estimates and mapped tags, then manually confirms an ambulance and hospital. Allocation validates the reservation against current state.
4. Assigned personnel accept, start travel, confirm pickup and advance the hospital leg. The operator may approve or reject a requested destination change.
5. Private tracking reflects current simulated milestones. Personnel confirm hospital arrival and complete the mission. The system retains history and releases the reservation.

## Research Contribution

**Conflict-Free Emergency Resource Allocation with Stability-Aware Dynamic Ambulance Routing**

- **Allocation:** optimistic revision checks prevent stale requests from overwriting a winning reservation. Competing requests must succeed against the current revision or retry and re-evaluate.
- **Routing:** the internal graph policy can retain the current feasible path when switching offers limited improvement. Closures and meaningful plan improvements can trigger a route change.

These mechanisms were evaluated in controlled academic experiments. See the [algorithm and experiment report](docs/ALGORITHM-AND-EXPERIMENT.md) and [invention disclosure notes](docs/INVENTION-DISCLOSURE.md).

## AI/ML Model Evaluation

| Metric | Recorded result |
| --- | ---: |
| Synthetic dataset | 1,400 records |
| Training split | 1,120 records |
| Held-out test split | 280 records |
| Synthetic severity classification accuracy | 100% |
| ETA mean absolute error | 1.705 minutes |

Both Random Forest models use 64 trees and random state 42. The severity model uses alertness, breathing difficulty, bleeding and mobility. The synthetic examples and targets come from simulator rules, so holdout performance measures behavior on generated cases. Clinical accuracy and field ETA performance remain unmeasured. [Model implementation](backend/models.py)

## Experimental Results

| Controlled comparison | Baseline | Proposed method |
| --- | ---: | ---: |
| Duplicate allocation acknowledgments across 20 contention rounds | 20 | 0 |
| Route switches across 47 origin–destination pairs and 329 updates | 138 | 61 |
| Route-switch reduction | | 55.8% |

The allocation experiment compares a stale-write baseline with atomic allocation under competing requests. The route replay applies the same simulated traffic and closure updates to the baseline and stability policy. These test conditions do not establish real-world response improvements. [Recorded benchmark outputs](docs/benchmark-results.json)

## Project Screenshots

Screenshots are from the application. The authenticated examples use isolated fictional accounts.

| Screen | Preview |
| --- | --- |
| Public emergency reporting | ![Public emergency report form](docs/screenshots/reporting.jpg) |
| Private tracking | ![Private tracking entry screen](docs/screenshots/tracking.jpg) |
| Emergency Operator | ![Emergency Operator workspace](docs/screenshots/operator.jpg) |
| Ambulance Personnel | ![Ambulance Personnel workspace](docs/screenshots/personnel.jpg) |
| Super Admin | ![Super Admin User Management](docs/screenshots/super-admin.jpg) |
| AI Assistant | ![AI Assistant in the Help Center](docs/screenshots/assistant.jpg) |

## Installation and Setup

Use Git, Python 3.12 with pip and Node.js 24 with npm.

```powershell
git clone https://github.com/AkanchaRani/AI-Driven-Emergency-Ambulance-Routing.git
cd AI-Driven-Emergency-Ambulance-Routing
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m backend.setup_admin
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy the template with `cp .env.example .env`. Use SQLite for a fresh local setup and enter Super Admin credentials privately when prompted. Setup runs once per database. To use PostgreSQL, set `DATABASE_URL` in the shell before starting either backend command. Schema initialization runs at startup. Configure optional provider settings privately using the [environment template](.env.example) and [deployment guide](docs/DEPLOYMENT.md).

From the repository root in another terminal:

```sh
cd web
npm ci
npm run dev
```

Open [local PulseRoute](http://localhost:5173/). Vite proxies API requests to port 8000. See [team setup](TEAM_SETUP.md) for onboarding and provider details.

## Project Folder Structure

```text
backend/   FastAPI, authentication, models, routing and persistence
web/       React portal, role dashboards, maps and Vite configuration
tests/     Backend regression and integration tests
docs/      Research, deployment, API guides and screenshots
```

## API and Database Overview

The API groups authentication under `/api/auth`, recovery under `/api/recovery`, administration under `/api/admin`, and reports and tracking under `/api/public`. `/api/ready` probes database readiness. Persistent storage combines a revisioned dispatch snapshot with relational account, session, assignment, notification and audit records. New report images are stored separately from dispatch state. See the [API guide](docs/API.md).

## Security and Privacy

Passwords use salted scrypt hashes. Hosted sessions use secure cookies and server-side revocation. Sensitive account actions require current-password verification and are audited. The last Super Admin is protected, account deletion checks dependencies, and deleted usernames are reserved. Email challenges expire, are single-use and are stored as digests. Private tracking requires its separate credential. Keep credentials, private reports and real personal information out of Git and demo data.

## Testing and Verification

| Check | Release result |
| --- | --- |
| Local backend regression | 71 passed |
| Isolated PostgreSQL integration | 14 passed |
| Frontend production build | Passed |
| Hosted public responsiveness | Verified at 360, 390, 768, 1024, 1440 and 1920 px |
| Authenticated hosted end-to-end | Pending private verification across roles, including inbox receipt and physical-phone camera capture |

```sh
python -m unittest discover -s tests
npm --prefix web run build
python -m backend.benchmark
```

These results describe the tested release. The build and test badges are static release indicators.

## Deployment Architecture

GitHub hosts the source. Vercel serves the web build and rewrites API requests to Render. Render runs FastAPI and connects to Neon. Brevo handles verification and recovery mail when configured. Set production credentials in the appropriate host's private environment. See [Deployment](docs/DEPLOYMENT.md).

## Known Limitations and Future Scope

- Hospital service tags are unverified public map data. Verified hospital website enrichment and live capacity integration are future scope.
- Browser speech support varies. Advanced multilingual transcription and Android development are future scope.
- Live GPS, emergency-service integration and real-world clinical validation are outside the academic prototype. External map and AI services can be unavailable, and free hosting may have cold starts.

## Project Team and Supervisor

| | |
| --- | --- |
| Programme | Lovely Professional University — MCA |
| Team | Prabhjot Kaur, Akancha Rani, Aryan Guleria, Dilip Kumar |
| Supervisor | Mr. Shaunak Chakraborty |

## Acknowledgements and License Information

Thanks to the project supervisor and the open-source communities behind OpenStreetMap, Leaflet, OSRM, FastAPI and scikit-learn. Map data is credited to [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

The repository has no standalone project license file. The frontend package metadata contains an ISC field.
