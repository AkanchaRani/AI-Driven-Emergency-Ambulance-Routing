# PulseRoute hosted academic demo

This configuration uses a Vercel static frontend, Render FastAPI service, and a fresh Neon PostgreSQL database. Use fictional scenarios, usernames, contacts and images. PulseRoute cannot contact emergency services. In a real emergency in India, call 112.

## Account setup

1. Create a free Neon project and a dedicated database. Copy its PostgreSQL connection URL with TLS enabled. Use a direct URL for initial setup and either Neon URL option for the application. Keep the URL private. Startup creates the schema. Existing SQLite data is neither needed nor suitable for this demo.
2. Before opening the hosted demo, bootstrap the Super Admin from a trusted terminal. Set the Neon URL as the process environment variable `DATABASE_URL`, then run `python -m backend.setup_admin` and enter a private password at the prompt.
3. With the same environment, use a local interactive Python session to provision fictional accounts for invited participants. `backend.auth.create_account(username, password, role, unit_id=None)` accepts `public`, `dispatcher`, and `crew`; assign crew a configured simulated unit such as `AMB-01`. Enter passwords through `getpass.getpass()`, share them privately, and clear the database URL from the terminal environment when finished.
4. When ready to deploy, connect this GitHub repository in Render and use `render.yaml` as the Blueprint. Select the free web-service plan. Set `DATABASE_URL` and `PULSEROUTE_PUBLIC_ORIGIN` (the exact HTTPS Vercel origin without a trailing slash). The readiness endpoint is `/api/ready`. If Render assigns a different hostname, change the public destination in `web/vercel.json` before deploying Vercel.
5. Connect the same repository in Vercel. Set the Root Directory to `web` and select Node.js 24. The committed configuration builds into `dist` and proxies `/api/*` to Render over HTTPS. The frontend requires no credentials or environment variables. Prefer an academic project on a personal Hobby account if your usage fits its terms.
6. Optionally set `GEMINI_API_KEY` and `GEMINI_MODEL` on Render only. Pick a model with free quota in AI Studio. Leave Gemini off until participants understand the synthetic-data rule. Free-tier inputs may be used to improve Google's products. The existing offline assistant remains available.

## Hosted access and verification

The hosted settings require PostgreSQL and secure cookies at startup. The browser sends API requests to its Vercel origin. The backend checks the configured origin for write requests, prohibits self-registration, requires issued public demo accounts for report submission and Gemini text extraction, and preserves existing role and private tracking-code checks. Public map and code-based tracking access remain available. Demo account provisioning is the owner's responsibility. Free-text fields cannot reliably determine whether a report is fictional, so share account access only with briefed participants.

Login is throttled in the database. Proxy traffic can share the same limit. Sensitive API responses use `Cache-Control: no-store`. The configured origin is protection for browser requests. The API still relies on its existing session and role checks for authorization.

After deployment, verify HTTPS, `/api/ready`, all four roles, logout, report submission, private tracking, optional Gemini, and persistence across a backend restart. Confirm the Vercel proxy forwards Origin and Set-Cookie and that a different origin cannot mutate state. Check that browser geolocation and third-party map providers work on the real host. Start with a small demo audience.

## Free-tier limits

- [Vercel Hobby](https://vercel.com/docs/plans/hobby) is for personal non-commercial use and has usage caps.
- [Render Free](https://render.com/docs/free) spins down after 15 minutes idle and provides 750 free instance hours per workspace per month. The service filesystem is ephemeral. A cold start can delay the first API request.
- [Neon Free](https://neon.com/pricing) currently lists 100 CU-hours per project monthly and 1 GB storage per project. Compute scales to zero after inactivity. Readiness polling may count as database activity; monitor compute usage.
- [Gemini free tier](https://ai.google.dev/gemini-api/docs/pricing) has model-specific eligibility and quotas. Check the active limits in AI Studio.
