# Synopsis audit and verification

## Project audit

The supplied ZIP already provided a React and Leaflet simulator, FastAPI, SQLite and PostgreSQL adapters, synthetic severity and ETA models, graph-based routing, optional OSRM, resource recommendations, incident history and a workflow test. It was the baseline for the Desktop `ambulance-routing` working folder. The synopsis and feature comparison identified gaps in login, roles, patient details, inventory editing, reports and notifications. The implementation extended that baseline, using the existing routing, model evaluation, mission transitions and persistence entry points.

| Synopsis area | Baseline | Current academic prototype |
|---|---|---|
| Login and role control | Missing | Login, registration and approval, logout, password change and API enforcement for operator, administrator and unit-scoped crew |
| Emergency request | Partial | Location, category, traffic, symptoms, optional simulated patient name/contact/notes, assignment, active details edit and incident history |
| Severity assessment | Partial, three labels | Four synthetic classes. Historical labels remain on earlier incidents. No manual override. |
| Ambulance and hospital management | Read-only inventory | Administrator CRUD, unit in-service status, hospital capacity and facilities, validation against active reservations |
| Route and ETA | Implemented in simulation | Preserved Dijkstra and optional OSRM; added stability rule and recorded route decision |
| Dynamic traffic and GPS | Scenario and position simulation | Operator-controlled traffic scenarios and position advancement. No automatic live input. |
| Notifications and activity | Activity log | Persistent incident events, per-account inbox read state and role-scoped notifications. In-app only. |
| Analytics | Held-out model metrics | Model evaluation plus administrative incident status, severity and fleet-use charts and simulated time to scene |
| ER design | Dispatch state stored as JSON | Relational account/session/read records plus an atomic JSON state for resource and mission relationships. The complete proposed relational schema is outside this implementation. |

## Test results

- Python unittest suite, 24 tests on SQLite. Covers authentication, session expiry and revocation, role checks, approval, crew isolation, resource CRUD and persistence, legacy migration, same-unit and last-bed races, four severity labels, closure avoidance, stability retention, OSRM response conversion and fallback, and dispatch through hospital arrival.
- Vite production build passed. Vite reported a third-party Lucide module-level directive warning. The built dashboard is included.
- Headless Microsoft Edge at desktop, tablet and mobile widths. Verified registration and approval, hospital creation, report navigation, operator recommendation and dispatch, patient edit, closure reroute, simulated advance, notification read state, crew dispatch visibility, mobile layout and session persistence after refresh.
- Additional tests cover one-time setup, approval and rejection, privileged request verification, session revocation, last-Super-Admin protection under concurrent updates and local routing for Delhi and Mumbai. PostgreSQL and Docker configuration are included. The local Docker engine was unavailable, so the PostgreSQL deployment was not exercised. The healthy OSRM response was mocked in tests.
- Reproducible synthetic metrics and controlled baseline comparisons are in [Algorithm and experiment](ALGORITHM-AND-EXPERIMENT.md).

## Known limits and future work

The dataset, unit locations, bed capacity and traffic scenarios are synthetic. The demo reports actual click-to-event elapsed time, which includes operator interaction. The route stability policy only applies to the internal simulation graph. Position projection near a closure is represented by a short connector to a graph node. External map tiles require internet access.

Future work can benchmark a normalized and indexed PostgreSQL allocation schema, add a managed account lifecycle and rate limits for public hosting, replay moving-vehicle traces, measure handoff delays and tail latencies, and validate on independently collected operational data under an appropriate research protocol.





The Help Center release passed mocked Gemini success, timeout, rate-limit and HTTP failure checks, plus provider payload privacy, role-scoped incident summaries, ticket access and replies, activity and notification scope, and geocoder caching and limits. Edge verified FAQ search, Hindi/Hinglish fallback, map preview, administrator ticket response, cross-session notifications and progress, and the mobile assistant. Live Gemini, external geocoding and OSRM credentials and endpoints were not exercised.


Public portal checks covered guest tracking through completion, verification before allocation, duplicate submissions and retry handling, input validation, refusal of staff access, account ownership, and intake throttling. Edge verified manual pin selection on mobile, operator review and dispatch, guest tracking, public registration, and GPS with a simulated browser location. PostgreSQL was not re-tested for this release.



Edge verified decoded OpenStreetMap tiles, city changes, city-specific recommendations, location pins, route distance, ETA and simulated movement. Three screenshots capture the actual rendered tiles. The OSRM adapter returned a live street route in a separate Delhi smoke check. The screenshots use simulated routes because no persistent OSRM service is configured. The browser verified live Gemini English and Hindi/Hinglish follow-ups plus offline mode, distinct fallback answers and map recovery with tiles blocked.


Public street map verification used Edge on all three simulation cities with live OpenStreetMap DE tiles. It checked city-specific tile requests, attribution, pin placement and dragging, browser GPS and the live device dot, public report submission and tracking, and simulated fallback with retry. Address and reverse lookup were verified against a local Nominatim-compatible fixture. No production geocoder is configured locally.
