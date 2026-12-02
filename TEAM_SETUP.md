# PulseRoute team setup

Use Python 3.12, Node.js 24, npm and Git. Start with an empty local database and create fictional demo users. Never commit environment files, database files, screenshots containing private data, or credentials.

## Windows local development

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m backend.setup_admin
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Run the administrator setup once. Use a password of at least 12 characters and enter it at the masked prompt. On macOS or Linux, the virtual-environment interpreter is `.venv/bin/python`.

In a second terminal run `cd web`, `npm ci`, and `npm run dev`. Vite proxies the API to port 8000. Use http://localhost:5173/ and http://localhost:5173/?view=login.

## Optional configuration

Copy `.env.example` to `.env` for supported provider settings. Store optional Gemini configuration there on your local machine. Keep it out of browser builds. The assistant has offline help when Gemini is unavailable. Use authorized map, search and routing providers for sustained use.

For PostgreSQL, set `DATABASE_URL` in the backend process environment before starting FastAPI and before bootstrapping the administrator. To run the local Compose example, set `POSTGRES_PASSWORD` privately to a strong URL-safe password (letters and digits), then run `docker compose up --build` and `docker compose exec dispatch python -m backend.setup_admin`. The local Compose application uses port 8000 and a PostgreSQL volume.

## Demo roles and checks

1. Register a fictional public account or report as a guest. Keep the private tracking code private.
2. Request staff access with fictional accounts. In Administrator → User Management, approve an Emergency Operator and Ambulance Personnel account. Assign the personnel account a simulated ambulance.
3. Submit a fictional incident. Have the operator review it and manually allocate an ambulance and mapped hospital.
4. Sign in as assigned personnel. Accept the mission, start both simulated journeys in sequence, confirm pickup and arrival, and complete the mission.
5. Check public tracking and incident history. Use the Help Center for in-app guidance.

Before opening a pull request, run `python -m unittest discover -s tests` from the root and `npm --prefix web run build`. Keep local configuration private and use synthetic reports throughout.
