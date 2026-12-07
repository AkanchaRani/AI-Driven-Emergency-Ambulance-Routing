"""Serialize email ownership checks across recovery and staff identity records."""
from . import store

RULES = {
    "recovery_emails": """EXISTS (
        SELECT 1 FROM staff_registry r LEFT JOIN staff_verifications v ON v.employee_id=r.employee_id
        WHERE (lower(r.email)=lower(NEW.email) AND (v.username IS NULL OR v.username<>NEW.username))
           OR (v.username=NEW.username AND lower(r.email)<>lower(NEW.email)))""",
    "staff_registry": """EXISTS (
        SELECT 1 FROM recovery_emails e LEFT JOIN staff_verifications v ON v.employee_id=NEW.employee_id
        WHERE (lower(e.email)=lower(NEW.email) AND (v.username IS NULL OR v.username<>e.username))
           OR (v.username=e.username AND lower(e.email)<>lower(NEW.email)))""",
    "staff_verifications": """EXISTS (
        SELECT 1 FROM staff_registry r JOIN recovery_emails e
          ON lower(e.email)=lower(r.email) OR e.username=NEW.username
        WHERE r.employee_id=NEW.employee_id
        AND (e.username<>NEW.username OR lower(e.email)<>lower(r.email)))""",
}


def initialize():
    with store.connection() as (db, p):
        db.execute("CREATE TABLE IF NOT EXISTS email_ownership_lock (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO email_ownership_lock VALUES (1) ON CONFLICT DO NOTHING")
        db.execute("UPDATE email_ownership_lock SET id=id WHERE id=1")
        conflicts = db.execute("""SELECT COUNT(*) FROM staff_registry r
            LEFT JOIN staff_verifications v ON v.employee_id=r.employee_id
            JOIN recovery_emails e ON lower(e.email)=lower(r.email) OR e.username=v.username
            WHERE v.username IS NULL OR e.username<>v.username OR lower(e.email)<>lower(r.email)""").fetchone()[0]
        duplicates = sum(db.execute(f"""SELECT COUNT(*) FROM (
            SELECT lower({column}) FROM {table} GROUP BY lower({column}) HAVING COUNT(*)>1
            ) AS duplicates""").fetchone()[0] for table, column in (
                ("recovery_emails", "email"), ("staff_registry", "email"), ("accounts", "username")
            ))
        if conflicts or duplicates:
            raise RuntimeError(f"Account validation migration needs review: {conflicts} cross-table conflicts, "
                               f"{duplicates} case-insensitive duplicate groups. Existing records were preserved.")
        for table, column in (("recovery_emails", "email"), ("staff_registry", "email"), ("accounts", "username")):
            db.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_normalized_identity ON {table}(lower({column}))")
        for table, condition in RULES.items():
            if p == "?":
                for event in ("INSERT", "UPDATE"):
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_ownership_{event.lower()}
                        BEFORE {event} ON {table} WHEN {condition}
                        BEGIN SELECT RAISE(ABORT, 'Email ownership conflict'); END""")
            else:
                db.execute(f"""CREATE OR REPLACE FUNCTION {table}_check_ownership()
                    RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN
                        UPDATE email_ownership_lock SET id=id WHERE id=1;
                        IF {condition} THEN
                            RAISE EXCEPTION USING ERRCODE='23505', MESSAGE='Email ownership conflict';
                        END IF;
                        RETURN NEW;
                    END;
                    $$""")
                db.execute(f"""CREATE OR REPLACE TRIGGER {table}_ownership BEFORE INSERT OR UPDATE
                    ON {table} FOR EACH ROW EXECUTE FUNCTION {table}_check_ownership()""")
