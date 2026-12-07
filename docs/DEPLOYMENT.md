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

The hosted settings require PostgreSQL and secure cookies at startup. The browser sends API requests to its Vercel origin. The backend checks the configured origin for write requests, supports opt-in email-verified public registration and registry-matched staff applications, requires public sign-in for report submission and Gemini text extraction, and preserves existing role and private tracking-code checks. Public map and code-based tracking access remain available. Authorized staff registry entries must be provisioned by a Super Administrator. Use fictional incident information for the academic simulation.

Login is throttled in the database. Proxy traffic can share the same limit. Sensitive API responses use `Cache-Control: no-store`. The configured origin is protection for browser requests. The API still relies on its existing session and role checks for authorization.

After deployment, verify HTTPS, `/api/ready`, all four roles, logout, report submission, private tracking, optional Gemini, and persistence across a backend restart. Confirm the Vercel proxy forwards Origin and Set-Cookie and that a different origin cannot mutate state. Check that browser geolocation and third-party map providers work on the real host. Start with a small demo audience.

## Free-tier limits

- [Vercel Hobby](https://vercel.com/docs/plans/hobby) is for personal non-commercial use and has usage caps.
- [Render Free](https://render.com/docs/free) spins down after 15 minutes idle and provides 750 free instance hours per workspace per month. The service filesystem is ephemeral. A cold start can delay the first API request.
- [Neon Free](https://neon.com/pricing) currently lists 100 CU-hours per project monthly and 1 GB storage per project. Compute scales to zero after inactivity. Readiness polling may count as database activity; monitor compute usage.
- [Gemini free tier](https://ai.google.dev/gemini-api/docs/pricing) has model-specific eligibility and quotas. Check the active limits in AI Studio.

## Optional recovery email

Use the backend email provider settings below. The same trusted `PULSEROUTE_PUBLIC_ORIGIN` used for hosted API writes supplies the recovery link origin. Local testing can use `http://localhost:5173`. Recovery requires a configured email provider.

Users enroll through My Account or Profile and settings by entering their current password and confirming a link in the mailbox. Existing accounts have no recovery address until enrollment. For locked-out accounts without a verified address, contact the project owner for separate identity verification. The recovery pages cannot establish ownership from a newly supplied email.

The additive schema initializes automatically at backend startup. Back up the target database and verify actual delivery to an authorized test mailbox before enabling recovery on a deployment. Username and password recovery requests give a generic acknowledgment for all addresses. Provider acceptance and actual inbox delivery are separate.

## Academic staff registry

A Super Administrator can add fictional staff records and suspend or reactivate them in User Management. Administrators can review the registry and verification state and approve a pending account only after the official mailbox is verified for its registered role. Academic registry matching and mailbox ownership do not verify real-world employment.

Existing approved staff retain access and can enroll from Profile and settings using their current password. Their registry entry remains mailbox-unverified until they confirm the link. Suspension revokes access to linked staff accounts while preserving their accounts and ambulance assignments. Hosted staff applications are accepted only for eligible registry entries. The staff workflow uses the same sender configuration as recovery email.

### Owner-assisted account recovery

If a participant has a signed-in session and knows their current password, help them enroll their own mailbox in account settings. They must open the verification link themselves.

For a locked-out participant, the project owner should verify their identity privately against the original demo provisioning record through an already trusted contact channel. After verification, the owner can confirm the username privately. Ask the participant to check their password manager first. An account without a verified mailbox has no self-service password reset. Escalate unresolved cases to the authorized database owner through the project's private support process. Do not enroll a substitute address, share reset links, or disclose passwords. Keep existing records and permissions intact.

For an eligible existing account without a verified recovery address, the authorized database owner can run `python -m backend.owner_recovery` from the same release as the hosted backend. Verify the target using a read-only query first and set `DATABASE_URL`, the email provider settings, and the trusted public origin privately. Enter the exact existing username and the owner's privately confirmed address at the prompts. The owner opens the 15-minute, single-use link and sets their password. Successful redemption verifies the recovery address and revokes prior sessions.

In User Management, a Super Admin can view aggregate email delivery diagnostics and request a password reset for an active account with a verified recovery address. For a missing message, correlate the attempt with sanitized Render errors and the transactional log for the configured provider, typically Brevo. Provider acceptance and delivery to the recipient's mail server are separate events. Ask the recipient to confirm inbox receipt.

### Brevo transport and verified public registration

Set EMAIL_PROVIDER=brevo, BREVO_API_KEY, BREVO_SENDER_EMAIL and the existing PULSEROUTE_PUBLIC_ORIGIN in the backend environment. Use the verified Brevo sender address. Disable email link rewriting and click tracking for authentication messages. For Resend, set EMAIL_PROVIDER=resend with RESEND_API_KEY and RECOVERY_FROM_EMAIL.

Resend's `resend.dev` test sender is restricted to the provider account owner's mailbox. Use a verified sender domain for general Resend delivery.

Hosted public self-registration remains closed by default. Set PULSEROUTE_PUBLIC_SIGNUP=1 only when opening email-verified public signup is intended. Hosted staff signup requires an active registry match, verified official email and administrator approval. A public signup starts with username and email. The mailbox recipient chooses the password after following a single-use link valid for 15 minutes. Successful verification creates the account and its verified recovery address together. Existing accounts can enroll recovery addresses through account settings.
