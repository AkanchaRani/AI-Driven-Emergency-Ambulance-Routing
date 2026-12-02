# API reference

FastAPI serves interactive request schemas at `/docs` and the OpenAPI contract at `/openapi.json`. Sign in through the application on the same host, or call `POST /api/auth/login` and preserve the session cookie. The cookie expires after eight hours. Requests with a body use JSON. The service returns `401` for missing or expired sessions, `403` for forbidden actions, `409` for dispatch or resource conflicts, and `422` for schema validation errors.

| Endpoints | Access and function |
|---|---|
| `POST /api/auth/register`, `POST /api/auth/login` | Public. Submit `username` and `password`. Registration creates a pending account. |
| `GET /api/auth/me`, `POST /api/auth/logout`, `POST /api/auth/password` | Session identity, revocation and password change. Password changes take `current_password` and `new_password` and revoke existing sessions. |
| `GET /api/auth/accounts`, `PATCH /api/auth/accounts/{username}` | Administrator. List pending usernames and approve a `dispatcher` or `crew` role. Supply `unit_id` for a crew account. Only operator and crew roles are accepted by the approval endpoint. POST /api/auth/accounts/{username}/reject rejects a pending registration. Each decision is audited. |
| `GET /api/state` | Signed-in roles. Returns the map, resources and mission history visible to the account. Model metrics and full inventory are available to operators and administrators. |
| `POST /api/recommend` | Emergency operator. Submit city, location, category, traffic and four symptom flags. Returns severity, requirements and ranked options with route legs. |
| `POST /api/missions` | Emergency operator. Submit the same incident fields plus selected `unit_id` and `hospital_id`. Can include simulated patient name, contact and notes. Returns a reserved incident and first route. |
| `PATCH /api/missions/{mission_id}` | Emergency operator. Action is `advance`, `reroute` or `cancel`, with optional traffic profile for rerouting. |
| `PUT /api/missions/{mission_id}/patient` | Emergency operator. Replace the open incident's `patient_name`, `patient_contact` and `notes`. |
| `POST /api/units`, `PUT /api/units/{id}`, `DELETE /api/units/{id}` | Administrator. Create, edit or remove units; read via state. Set `advanced`, `node` and `in_service`. |
| `POST /api/hospitals`, `PUT /api/hospitals/{id}`, `DELETE /api/hospitals/{id}` | Administrator. Create, edit or remove hospitals; read via state. Set name, node, total beds and facilities. |
| `GET /api/notifications`, `POST /api/notifications/read` | Signed-in roles. List recent visible events and mark supplied visible `ids` as read. |
| `GET /api/reports` | Administrator. Incident status, severity distribution, active fleet utilization, unit assignments and mean measured demo time to scene. |

Example recommendation body:

```json
{"location":"LPU Main Gate","category":"Road accident","traffic":"Clear","alert":false,"breathing_issue":false,"bleeding":true,"mobility":false}
```

A `409` at confirmation means the client must fetch fresh recommendations or re-check its selection. Neither the unit nor the bed is committed for the failed request. Inventory writes use the same revision check.



The one-time Super Admin setup command is python -m backend.setup_admin. It has no HTTP route. GET /api/admin/accounts and GET /api/admin/audit require Super Admin. POST /api/admin/accounts creates a privileged account and PATCH /api/admin/accounts/{username} changes a role or disables an account. Both require current_password, verify the active session and perform the change and audit write in one transaction. A 409 protects the final Super Admin.

State includes city graphs under cities. Recommendations and new missions accept city IDs phagwara, delhi and mumbai. Existing requests that omit city use Phagwara for compatibility. Inventory writes accept city and validate the node against that city's graph. Rerouting uses the persisted incident city.



## Support, assistant and dashboard updates

These endpoints require a signed-in session. Ticket replies require Administrator or Super Admin.

| Endpoint | Behavior |
|---|---|
| GET /api/help/articles?q=term | Searches role-filtered help articles. |
| POST /api/help/chat | Accepts question, optional incident_id or topic, and optional language (auto, en, hi). Retrieves role-filtered project guidance or runs a local read-only lookup. Staff can inspect permitted incidents and public users can check their own account-linked reports. Missing and unauthorized records both return 404. The response includes source, source_label when available, and fallback_reason for provider failures. |
| GET /api/help/tickets | Lists tickets belonging to the signed-in user. Administrators receive the support queue. |
| POST /api/help/tickets | Creates an Open ticket from category, subject and description. |
| PATCH /api/help/tickets/{ticket_id} | Sets administrator reply and status (Open, In progress, Resolved). |
| GET /api/activity | Returns up to 50 authorized simulation events including progress. |
| GET /api/notifications | Returns authorized assignment and status events with read markers. Existing mark-read endpoint remains available. |
| POST /api/maps/search | Accepts query and returns local matches or optional external address results with source and warning. Coordinates are previews and are never written into a mission. |

GET /api/state includes the dispatch revision. The dashboard polls state, inbox and activity while visible. The assistant has no mutation tools and sends only static application help to Gemini.


## Public portal

| Method and endpoint | Access and behavior |
|---|---|
| GET /api/public/cities | Guest. Public simulation geography without staff inventory. |
| POST /api/public/register | Guest. Username and password create a public-only account. |
| POST /api/public/reports | Guest or public account. Submit city, latitude, longitude, assistance, description, optional contact, and a randomly generated 64-character lowercase hex tracking_token. Returns a minimal receipt. |
| POST /api/public/track | Guest with report_id and tracking_token. Returns only reference, city, time and status. |
| GET /api/public/my-reports | Public account. Lists minimal statuses for reports submitted by that account. |
| GET /api/public/queue | Dispatcher. Lists pending and verified reports for review. |
| PATCH /api/public/queue/{report_id} | Dispatcher. Accepts decision verify or reject. |

For a verified report pass report_id and its city to the existing recommendation and dispatch endpoints. The server resolves the scene from the stored report and commits the report link and resource reservation together. A repeated dispatch or unverified report returns 409. Public account sessions receive 403 on staff APIs. Throttled public endpoints return 429 with Retry-After.

Assistant chat accepts turn, previous_language and context_incident_id or context_report_id as optional, validated context. Use the returned topic, turn and language for a follow-up. Record context is reauthorized on every turn and never sent to Gemini. Only the reviewed topic, selected step, previous reviewed steps, role and output language leave the backend. User questions and raw conversation history stay local. GET /api/help/status reports whether a server key is configured. The assistant confirms a provider connection only after a successful reply. Gemini usage is limited per signed-in account and backend worker.

Recommendations and dispatch accept pin_node, an optional node ID from the selected city's simulation graph. The server validates it and resolves the scene. A public report keeps its verified scene when linked. GET /api/state supplies the public street tile configuration for the browser.


The public map reads GET /api/public/map/config for tile and place service configuration. Nationwide requests to POST /api/public/map/search send only query, and POST /api/public/map/reverse uses latitude and longitude. Optional city-scoped searches remain available to old clients. Reports submitted without a demo shortcut preserve their coordinates with no graph node. A linked report's coordinates are authoritative after operator verification. Both lookup endpoints retain the public rate limit.

## Geographic workflows

| Endpoint | Behavior |
|---|---|
| POST /api/geography/search | Staff query returning points in latitude, longitude order. |
| POST /api/geography/hospitals | Staff point lookup for mapped hospitals inside the configured radius, with provider warnings and fleet coverage flags. |
| POST /api/units | Admin can save a simulated base by point and optional label, or use a legacy simulation graph node. |
| POST /api/geography/temporary-areas | Admin explicitly authorizes temporary simulation near a point for eight hours. Writes the authorization to existing dispatch state and creates no inventory records. |
| POST /api/recommend | Operator point or verified report resolves coordinate-based fleet coverage. Temporary units require an active Admin authorization and explicit operator use. Mapped hospital records returned by discovery get batched road estimates or labeled schematic estimates. |
| POST /api/missions/preview | Operator read-only preview of ambulance-to-accident and accident-to-hospital legs for the selected unit and hospital. |
| POST /api/missions | Operator confirmation recomputes eligibility, obtains both geometry legs or labeled schematic fallbacks and uses atomic allocation. Invalid destinations and unavailable units return 409. |
| PATCH /api/missions/{mission_id} | Advances across stored legs. Traffic recalculation checks an alternative from current position and retains stable geometry when appropriate. |
