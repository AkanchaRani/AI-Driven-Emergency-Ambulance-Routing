import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from fastapi.testclient import TestClient

from backend import auth, store
from backend.main import app


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        postgres = os.getenv("RECOVERY_TEST_POSTGRES")
        if postgres:
            if conninfo_to_dict(postgres).get("host") not in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("Recovery test PostgreSQL must be local.")
            schema = "recovery_test_" + uuid4().hex
            conn = self.enterContext(psycopg.connect(postgres, autocommit=True))
            conn.execute(psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(schema)))
            self.addCleanup(conn.execute, psycopg.sql.SQL("DROP SCHEMA {} CASCADE").format(psycopg.sql.Identifier(schema)))
            postgres = make_conninfo(postgres, options="-c search_path=" + schema)
        self.enterContext(patch.object(store, "DATABASE_URL", postgres))
        self.enterContext(patch.object(store, "DB_PATH", Path(root) / "recovery.sqlite3"))
        self.enterContext(patch.dict(os.environ, {
            "EMAIL_PROVIDER": "resend", "RESEND_API_KEY": "test-intercepted", "RECOVERY_FROM_EMAIL": "preview@example.test",
            "PULSEROUTE_PUBLIC_ORIGIN": "http://localhost:5173",
            "PULSEROUTE_HOSTED_DEMO": "0", "PULSEROUTE_SECURE_COOKIE": "0",
        }))
        self.client = self.enterContext(TestClient(app))
        from backend.email_verification import send
        self.real_send = send
        self.mail = self.enterContext(patch("backend.email_verification.send", return_value=True))
        self.password = "fictional-start-password"

    def login(self, name, password=None):
        return self.client.post("/api/auth/login", json={"username": name, "password": password or self.password})

    def enroll(self, email):
        result = self.client.post("/api/recovery/email", json={"email": email, "current_password": self.password})
        self.assertEqual(result.status_code, 200, result.text)
        return self.mail.call_args.args[2].split("#", 1)[1].splitlines()[0]

    def test_all_four_roles_and_single_use_reset(self):
        for role in ("public", "dispatcher", "crew", "super_admin"):
            name = "fixture-" + role
            email = name + "@example.test"
            unit = "AMB-01" if role == "crew" else None
            if role == "super_admin":
                from backend import admin
                admin.bootstrap(name, self.password)
            else:
                auth.create_account(name, self.password, role, unit)
            self.assertEqual(self.login(name).status_code, 200)
            token = self.enroll(email)
            self.assertEqual(self.client.post("/api/recovery/email/verify", json={"token": token}).status_code, 200)
            self.assertEqual(self.client.post("/api/recovery/email/verify", json={"token": token}).status_code, 400)
            response = self.client.post("/api/recovery/request/username", json={"email": email})
            self.assertEqual(response.status_code, 202)
            self.assertIn(name, self.mail.call_args.args[2])
            response = self.client.post("/api/recovery/request/password", json={"email": email})
            self.assertEqual(response.status_code, 202)
            reset = self.mail.call_args.args[2].split("#", 1)[1].splitlines()[0]
            fields = {"token": reset, "password": "fictional-new-password", "confirmation": "fictional-new-password"}
            self.assertEqual(self.client.post("/api/recovery/password/reset", json={**fields, "confirmation": self.password}).status_code, 400)
            self.assertEqual(self.client.post("/api/recovery/password/reset", json=fields).status_code, 200)
            # The caller's existing session is still in its cookie jar.
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
            self.assertEqual(self.client.post("/api/recovery/password/reset", json=fields).status_code, 400)
            self.assertEqual(self.login(name).status_code, 401)
            logged = self.login(name, fields["password"])
            self.assertEqual(logged.status_code, 200)
            self.assertEqual((logged.json()["role"], logged.json()["unit_id"]), (role, unit))

    def test_disabled_and_uniform_responses(self):
        with patch.dict(os.environ, {"RESEND_API_KEY": ""}):
            self.assertFalse(self.client.get("/api/recovery/status").json()["enabled"])
            response = self.client.post("/api/recovery/request/password", json={"email": "unknown@example.test"})
            self.assertEqual(response.status_code, 503)
        auth.create_account("fixture-existing", self.password, "public")
        self.assertEqual(self.login("fixture-existing").status_code, 200)
        token = self.enroll("existing@example.test")
        self.assertEqual(self.client.post("/api/recovery/email/verify", json={"token": token}).status_code, 200)
        known = self.client.post("/api/recovery/request/password", json={"email": "existing@example.test"})
        self.assertEqual(known.status_code, 202)
        self.mail.reset_mock()
        unknown = self.client.post("/api/recovery/request/password", json={"email": "unknown@example.test"})
        self.assertEqual((known.status_code, known.json()), (unknown.status_code, unknown.json()))
        self.mail.assert_not_called()
        for _ in range(3):
            self.client.post("/api/recovery/request/password", json={"email": "existing@example.test"})
        self.assertEqual(self.mail.call_count, 2)

    def test_initialization_preserves_existing_roles_credentials_and_sessions(self):
        from backend import admin, email_verification, staff_identity

        roles = ("public", "dispatcher", "crew", "super_admin")
        for role in roles:
            name = "legacy-" + role
            if role == "super_admin":
                admin.bootstrap(name, self.password)
            else:
                auth.create_account(name, self.password, role, "AMB-01" if role == "crew" else None)
        self.assertEqual(self.login("legacy-crew").status_code, 200)
        with store.connection() as (conn, _):
            existing = conn.execute("SELECT * FROM accounts ORDER BY username").fetchall()
            for table in ("staff_verifications", "staff_registry", "email_challenges",
                          "recovery_emails", "recovery_limits"):
                conn.execute(f"DROP TABLE {table}")

        for _ in range(2):
            auth.initialize()
            email_verification.initialize()
            staff_identity.initialize()
            admin.initialize()
        with store.connection() as (conn, _):
            self.assertEqual(conn.execute("SELECT * FROM accounts ORDER BY username").fetchall(), existing)
            self.assertEqual(conn.execute("SELECT completed FROM admin_setup").fetchone(), (1,))
        self.assertEqual(self.client.get("/api/auth/me").json()["unit_id"], "AMB-01")
        for role in roles:
            self.assertEqual(self.login("legacy-" + role).json()["role"], role)

    def test_validation_does_not_echo_sensitive_fields(self):
        result = self.client.post("/api/recovery/password/reset", json={
            "token": "invalid-token-value", "password": "too-short", "confirmation": "too-short",
        })
        self.assertEqual(result.status_code, 422)
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.assertNotIn("invalid-token-value", result.text)
        self.assertNotIn("too-short", result.text)

    def test_brevo_signup_username_and_reset_over_intercepted_https(self):
        import httpx
        from backend import email_verification as mail

        email = "new-public@example.test"
        username = "new-public"
        env = {"EMAIL_PROVIDER": "brevo", "BREVO_API_KEY": "intercepted",
               "BREVO_SENDER_EMAIL": "sender@example.test"}
        provider = httpx.Response(201, request=httpx.Request("POST", "https://api.brevo.com/v3/smtp/email"),
                                  json={"messageId": "intercepted"})
        with patch.dict(os.environ, env), patch.object(mail.httpx, "post", return_value=provider) as send:
            with patch.object(mail, "send", wraps=self.real_send):
                result = self.client.post("/api/public/register", json={"email": email, "username": username})
                self.assertEqual(result.status_code, 201)
                self.assertEqual(self.login(username).status_code, 401)
                payload = send.call_args.kwargs["json"]
                self.assertEqual(send.call_args.args[0], "https://api.brevo.com/v3/smtp/email")
                self.assertEqual(payload["to"], [{"email": email}])
                self.assertEqual(payload["sender"]["email"], env["BREVO_SENDER_EMAIL"])
                token = payload["textContent"].split("#", 1)[1].splitlines()[0]
                verify = {"token": token, "password": self.password, "confirmation": self.password}
                self.assertEqual(self.client.post("/api/public/register/verify", json=verify).status_code, 200)
                self.assertEqual(self.client.post("/api/public/register/verify", json=verify).status_code, 400)
                self.assertEqual(self.login(username).status_code, 200)
                self.assertEqual(self.client.get("/api/recovery/email").json(), {"verified": True})
                self.assertEqual(self.client.post("/api/recovery/request/username", json={"email": email}).status_code, 202)
                self.assertIn(username, send.call_args.kwargs["json"]["textContent"])
                self.assertEqual(self.client.post("/api/recovery/request/password", json={"email": email}).status_code, 202)
                token = send.call_args.kwargs["json"]["textContent"].split("#", 1)[1].splitlines()[0]
                reset = {"token": token, "password": "new-fictional-password", "confirmation": "new-fictional-password"}
                self.assertEqual(self.client.post("/api/recovery/password/reset", json=reset).status_code, 200)
                self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
                self.assertEqual(self.login(username, reset["password"]).status_code, 200)
                from backend import admin
                admin.bootstrap("audit-admin", self.password)
                self.assertEqual(self.login("audit-admin").status_code, 200)
                refusal = httpx.Response(400, request=provider.request)
                send.return_value = refusal
                result = self.client.post("/api/public/register", json={
                    "email": "new-recipient@example.test", "username": "new-recipient"})
                self.assertEqual(result.status_code, 201)
                diagnostics = self.client.get("/api/recovery/delivery-diagnostics")
                self.assertEqual(diagnostics.status_code, 200)
                self.assertEqual({row["outcome"] for row in diagnostics.json()["days"]},
                                 {"provider_accepted", "provider_http_400"})
                self.assertNotIn("example.test", diagnostics.text)

    def test_migration_refuses_legacy_conflicts_without_changing_accounts(self):
        from backend import email_ownership
        with store.connection() as (db, p):
            db.execute("DROP INDEX accounts_normalized_identity")
            auth.insert_account(db, p, "legacy", self.password, "public", None)
            auth.insert_account(db, p, "LEGACY", self.password, "dispatcher", None)
        with self.assertRaisesRegex(RuntimeError, "1 case-insensitive duplicate groups"):
            email_ownership.initialize()
        with store.connection() as (db, _):
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts WHERE lower(username)='legacy'").fetchone()[0], 2)

    def test_email_ownership_constraints_and_legacy_login(self):
        from psycopg import IntegrityError as PostgreSQLIntegrityError
        with store.connection() as (db, p):
            auth.insert_account(db, p, "x", self.password, "public", None)
            auth.insert_account(db, p, "staff-fixture", self.password, "dispatcher", None)
            db.execute(f"INSERT INTO staff_registry VALUES ({p},{p},{p},{p},{p},{p})",
                       ("STAFF-FIXTURE","Fictional Staff","Fictional Lab","staff@example.test","dispatcher","active"))
            db.execute(f"INSERT INTO staff_verifications VALUES ({p},{p},1,0)", ("staff-fixture","STAFF-FIXTURE"))
            db.execute(f"INSERT INTO recovery_emails VALUES ({p},{p},1)", ("staff-fixture","STAFF@example.test"))
        self.assertEqual(self.login("x").status_code, 200)
        with self.assertRaises((store.sqlite3.IntegrityError, PostgreSQLIntegrityError)):
            with store.connection() as (db, p):
                db.execute(f"INSERT INTO recovery_emails VALUES ({p},{p},1)", ("x","staff@example.test"))
        with self.assertRaises((store.sqlite3.IntegrityError, PostgreSQLIntegrityError)):
            with store.connection() as (db, p):
                db.execute(f"INSERT INTO staff_registry VALUES ({p},{p},{p},{p},{p},{p})",
                           ("OTHER","Other Staff","Fictional Lab","STAFF@example.test","crew","active"))
        for data in (
            {"email":"valid@example.test","username":"ab"},
            {"email":"valid@example.test","username":"bad name"},
            {"email":"bad..email@example.test","username":"valid-user"},
            {"email":"bad@-example.test","username":"valid-user"},
            {"email":"bad@"+"a"*64+".test","username":"valid-user"},
        ):
            self.assertIn(self.client.post("/api/public/register", json=data).status_code, (400,422))
        self.assertEqual(self.client.get("/api/recovery/delivery-diagnostics").status_code, 403)

    def test_resend_cooldown_and_simultaneous_signup(self):
        from backend import public_portal
        def start(_=None):
            return self.client.post("/api/public/register", json={
                "username":"audit-resend", "email":"audit-resend@example.test"
            }).status_code
        with ThreadPoolExecutor(2) as workers:
            self.assertEqual(list(workers.map(start,range(2))), [201,201])
        self.assertEqual(self.mail.call_count,1)
        link = lambda: self.mail.call_args.args[2].split("#",1)[1].splitlines()[0]
        old = link()
        with patch.object(public_portal, "time", return_value=public_portal.time()+61):
            self.assertEqual(start(),201)
        self.assertEqual(self.mail.call_count,2)
        new = link()
        def verify(token):
            return self.client.post("/api/public/register/verify", json={
                "token":token,"password":self.password,"confirmation":self.password
            }).status_code
        self.assertEqual(verify(old),400)
        self.assertEqual(verify(new),200)
        self.assertEqual(verify(new),400)

    def test_sender_mode(self):
        self.assertEqual(self.client.get("/api/recovery/status").json(),
                         {"enabled": True, "test_sender": False})
        with patch.dict(os.environ, {"RECOVERY_FROM_EMAIL": "PulseRoute <onboarding@resend.dev>"}):
            self.assertEqual(self.client.get("/api/recovery/status").json(),
                             {"enabled": True, "test_sender": True})

    def test_super_admin_lifecycle_and_deletion_protections(self):
        from backend import admin
        admin.bootstrap("management-owner", self.password)
        auth.create_account("management-test", self.password, "public")
        auth.create_account("management-history", self.password, "public")
        revision, snapshot = store.read()
        snapshot.setdefault("public_reports", {})["fixture-report"] = {"owner": "management-history"}
        self.assertTrue(store.write(revision, snapshot))
        path = "/api/admin/accounts/management-test"
        proof = {"current_password": self.password}
        self.assertEqual(self.login("management-test").status_code, 200)
        self.assertEqual(self.client.get(path + "/deletion-impact").status_code, 403)
        token = self.enroll("management@example.test")
        self.assertEqual(self.client.post("/api/recovery/email/verify", json={"token": token}).status_code, 200)
        self.assertEqual(self.login("management-owner").status_code, 200)
        def account(name):
            return next(row for row in self.client.get("/api/admin/accounts").json() if row["username"] == name)

        self.assertTrue(account("management-owner")["last_super_admin"])
        self.assertFalse(account("management-owner")["can_suspend"])
        self.assertTrue(account("management-test")["can_request_reset"])
        self.assertFalse(account("management-history")["can_request_reset"])
        self.assertEqual(self.client.post(path + "/password-reset", json=proof).status_code, 200)
        self.assertEqual(self.mail.call_args.args[0], "management@example.test")
        self.assertEqual(self.client.patch(path, json={**proof, "role": "disabled"}).status_code, 204)
        self.assertTrue(account("management-test")["can_reactivate"])
        self.assertFalse(account("management-test")["can_request_reset"])
        with TestClient(app) as guest:
            self.assertEqual(guest.post("/api/auth/login", json={
                "username": "management-test", "password": self.password}).status_code, 401)
        self.assertEqual(self.client.post(path + "/reactivate", json=proof).status_code, 204)
        self.assertEqual(self.client.post(path + "/delete", json={
            **proof, "confirmation": "wrong"}).status_code, 400)
        self.assertEqual(self.client.get(path + "/deletion-impact").json()["blocking"], [])
        historical = "/api/admin/accounts/management-history"
        self.assertIn("public reports", self.client.get(historical + "/deletion-impact").json()["blocking"])
        self.assertEqual(self.client.post(historical + "/delete", json={
            **proof, "confirmation": "management-history"}).status_code, 409)
        self.assertEqual(self.client.post(path + "/delete", json={
            **proof, "confirmation": "management-test"}).status_code, 204)
        with self.assertRaises(ValueError):
            auth.create_account("MANAGEMENT-TEST", self.password, "public")
        self.assertIn("deleted", {row["action"] for row in self.client.get("/api/admin/audit").json()})

    def test_owner_assisted_recovery_requires_mailbox_link(self):
        from backend import owner_recovery
        name = "owner-recovery-fixture"
        auth.create_account(name, self.password, "crew", "AMB-01")
        self.assertEqual(self.login(name).status_code, 200)
        self.assertTrue(owner_recovery.issue(name, "fixture@example.test"))
        self.assertFalse(self.client.get("/api/recovery/email").json()["verified"])
        token = self.mail.call_args.args[2].split("#", 1)[1].splitlines()[0]
        password = "fictional-replacement-password"
        payload = {"token": token, "password": password, "confirmation": password}
        with TestClient(app) as other:
            self.assertEqual(other.post("/api/recovery/password/reset", json=payload).status_code, 200)
            self.assertEqual(other.post("/api/recovery/password/reset", json=payload).status_code, 400)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.login(name, password).json()["role"], "crew")
        self.assertTrue(self.client.get("/api/recovery/email").json()["verified"])
        with self.assertRaises(ValueError):
            owner_recovery.issue(name, "different@example.test")

    def test_expiry_and_provider_failure(self):
        auth.create_account("fixture-expiry", self.password, "crew", "AMB-01")
        self.assertEqual(self.login("fixture-expiry").status_code, 200)
        email = "expiry@example.test"
        self.mail.return_value = False
        self.assertEqual(self.client.post("/api/recovery/email", json={"email": email, "current_password": self.password}).status_code, 503)
        self.assertFalse(self.client.get("/api/recovery/email").json()["verified"])
        self.mail.return_value = True
        token = self.enroll(email)
        with store.connection() as (conn, _):
            conn.execute("UPDATE email_challenges SET expires=0")
        self.assertEqual(self.client.post("/api/recovery/email/verify", json={"token": token}).status_code, 400)

    def test_concurrent_redemption_only_commits_once(self):
        name = "fixture-concurrent"
        email = "concurrent@example.test"
        auth.create_account(name, self.password, "public")
        self.assertEqual(self.login(name).status_code, 200)
        token = self.enroll(email)
        self.assertEqual(self.client.post("/api/recovery/email/verify", json={"token": token}).status_code, 200)
        self.assertEqual(self.client.post("/api/recovery/request/password", json={"email": email}).status_code, 202)
        reset = self.mail.call_args.args[2].split("#", 1)[1].splitlines()[0]

        # Reuse the initialized app without simultaneous lifespan DDL.
        def submit(password):
            return self.client.post("/api/recovery/password/reset", json={
                "token": reset, "password": password, "confirmation": password
            }).status_code

        with ThreadPoolExecutor(2) as workers:
            results = list(workers.map(submit, ("fictional-new-alpha", "fictional-new-beta")))
        self.assertEqual(sorted(results), [200, 400])
