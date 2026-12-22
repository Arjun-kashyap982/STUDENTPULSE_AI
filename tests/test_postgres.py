import os
import sys
import types
import unittest
import uuid
from datetime import date, timedelta
from unittest.mock import MagicMock, patch
from werkzeug.security import generate_password_hash

from studentpulse import create_app
from test_helpers import capture_test_email, register_and_login


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip()


class PostgreSQLQueryTranslationTestCase(unittest.TestCase):
    def test_postgresql_cursor_exposes_affected_row_count(self):
        from studentpulse.database import PostgreSQLCursor

        cursor = MagicMock()
        cursor.rowcount = 1
        self.assertEqual(PostgreSQLCursor(cursor).rowcount, 1)

    def test_postgresql_schema_adds_assignment_relationship_without_backfill(self):
        from studentpulse.db import _init_postgres_db

        db = MagicMock()
        _init_postgres_db(db)
        statements = "\n".join(call.args[0] for call in db.execute.call_args_list)

        self.assertIn("CREATE TABLE IF NOT EXISTS faculty_student_assignments", statements)
        self.assertIn("faculty_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE", statements)
        self.assertIn("student_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE", statements)
        self.assertIn("PRIMARY KEY (faculty_id, student_id)", statements)
        self.assertIn("CHECK (faculty_id <> student_id)", statements)
        self.assertIn("idx_faculty_student_assignments_student", statements)
        self.assertNotIn("INSERT INTO faculty_student_assignments", statements)
        db.commit.assert_called_once()

    def test_postgresql_schema_includes_account_lifecycle_storage(self):
        from studentpulse.db import _init_postgres_db

        db = MagicMock()
        _init_postgres_db(db)
        statements = "\n".join(call.args[0] for call in db.execute.call_args_list)

        self.assertIn("email_verified INTEGER NOT NULL DEFAULT 1", statements)
        self.assertIn("session_version BIGINT NOT NULL DEFAULT 1", statements)
        self.assertIn("CREATE TABLE IF NOT EXISTS account_tokens", statements)
        self.assertIn("token_hash TEXT NOT NULL UNIQUE", statements)
        self.assertIn("REFERENCES users(id) ON DELETE CASCADE", statements)

    def test_sqlite_query_syntax_is_translated_for_postgresql(self):
        from studentpulse.database import PostgreSQLConnection

        connection = PostgreSQLConnection.__new__(PostgreSQLConnection)
        translated = connection._rewrite(
            "SELECT id FROM skills WHERE user_id=? AND name=? COLLATE NOCASE"
        )
        self.assertEqual(
            translated,
            "SELECT id FROM skills WHERE user_id=%s AND name=%s",
        )
        translated = connection._rewrite(
            "INSERT OR IGNORE INTO role_skills(role, skill_name) VALUES (?, ?)"
        )
        self.assertEqual(
            translated,
            "INSERT INTO role_skills(role, skill_name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        )
        translated = connection._rewrite(
            "SELECT date(created_at) FROM activities WHERE date(created_at)>=?"
        )
        self.assertEqual(
            translated,
            "SELECT CAST(created_at AS DATE) FROM activities WHERE CAST(created_at AS DATE) >= %s::date",
        )
        translated = connection._rewrite(
            "SELECT SUBSTR(taken_on, 1, 7) AS month FROM assessments "
            "WHERE user_id=? GROUP BY SUBSTR(taken_on, 1, 7) ORDER BY month"
        )
        self.assertEqual(
            translated,
            "SELECT SUBSTR(taken_on, 1, 7) AS month FROM assessments "
            "WHERE user_id=%s GROUP BY SUBSTR(taken_on, 1, 7) ORDER BY month",
        )
        self.assertEqual(
            connection._rewrite(
                "UPDATE skills SET updated_at=CURRENT_TIMESTAMP WHERE id=?"
            ),
            "UPDATE skills SET updated_at=CURRENT_TIMESTAMP::text WHERE id=%s",
        )

    def test_connection_adapter_uses_ssl_translates_queries_and_returns_insert_id(self):
        from studentpulse.database import PostgreSQLConnection

        fake_cursor = MagicMock()
        fake_cursor.fetchone.return_value = {"id": 73}
        fake_connection = MagicMock()
        fake_connection.cursor.return_value = fake_cursor
        connect = MagicMock(return_value=fake_connection)

        psycopg_module = types.ModuleType("psycopg")
        psycopg_module.connect = connect
        rows_module = types.ModuleType("psycopg.rows")
        rows_module.dict_row = object()

        with patch.dict(
            sys.modules,
            {"psycopg": psycopg_module, "psycopg.rows": rows_module},
        ):
            connection = PostgreSQLConnection(
                "postgresql://user:password@host/database"
            )
            result = connection.execute(
                "INSERT INTO users(name, email) VALUES (?, ?)",
                ("Example", "example@test.invalid"),
            )
            connection.commit()
            connection.rollback()
            connection.close()

        self.assertEqual(result.lastrowid, 73)
        connect.assert_called_once()
        self.assertEqual(connect.call_args.kwargs["sslmode"], "require")
        fake_cursor.execute.assert_called_once_with(
            "INSERT INTO users(name, email) VALUES (%s, %s) RETURNING id",
            ("Example", "example@test.invalid"),
        )
        fake_connection.commit.assert_called_once()
        fake_connection.rollback.assert_called_once()
        fake_connection.close.assert_called_once()

    def test_existing_ssl_mode_is_preserved_and_executemany_is_translated(self):
        from studentpulse.database import PostgreSQLConnection

        fake_cursor = MagicMock()
        fake_connection = MagicMock()
        fake_connection.cursor.return_value = fake_cursor
        connect = MagicMock(return_value=fake_connection)
        psycopg_module = types.ModuleType("psycopg")
        psycopg_module.connect = connect
        rows_module = types.ModuleType("psycopg.rows")
        rows_module.dict_row = object()

        with patch.dict(
            sys.modules,
            {"psycopg": psycopg_module, "psycopg.rows": rows_module},
        ):
            connection = PostgreSQLConnection(
                "postgresql://user:password@host/database?sslmode=verify-full"
            )
            connection.executemany(
                "INSERT OR IGNORE INTO role_skills(role, skill_name) VALUES (?, ?)",
                [("Role", "SQL")],
            )

        self.assertNotIn("sslmode", connect.call_args.kwargs)
        fake_cursor.executemany.assert_called_once_with(
            "INSERT INTO role_skills(role, skill_name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            [("Role", "SQL")],
        )


@unittest.skipUnless(TEST_DATABASE_URL, "TEST_DATABASE_URL is not configured")
class PostgreSQLWorkflowTestCase(unittest.TestCase):
    def setUp(self):
        self.email = f"pg-{uuid.uuid4().hex}@example.test"
        self.faculty_email = None
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "postgresql-test-secret-at-least-32-characters",
                "DATABASE_URL": TEST_DATABASE_URL,
                "DATABASE": TEST_DATABASE_URL,
                "AI_API_KEY": "",
                "SEED_DEMO_DATA": False,
                "WTF_CSRF_ENABLED": False,
                "EMAIL_SENDER": capture_test_email,
                "PUBLIC_BASE_URL": "https://studentpulse.test",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            from studentpulse.db import get_db

            db = get_db()
            if self.faculty_email:
                db.execute("DELETE FROM users WHERE email=%s", (self.faculty_email,))
            db.execute("DELETE FROM users WHERE email=%s", (self.email,))
            db.commit()

    def test_registration_profile_skill_project_and_growth_workflows(self):
        registered = register_and_login(
            self.client,
            self.app,
            {
                "name": "PostgreSQL Test Student",
                "email": self.email,
                "password": "Strong-pass-123",
                "role": "student",
            },
        )
        self.assertEqual(registered.status_code, 200)

        self.assertEqual(
            self.client.post(
                "/profile",
                data={
                    "name": "PostgreSQL Test Student",
                    "college": "Neon Test College",
                    "degree": "MCA",
                    "weekly_task_goal": "4",
                },
                follow_redirects=True,
            ).status_code,
            200,
        )

        self.assertEqual(
            self.client.post(
                "/skills",
                data={
                    "action": "add",
                    "name": "PostgreSQL",
                    "level": "2",
                    "evidence": "Migrated integration test.",
                },
                follow_redirects=True,
            ).status_code,
            200,
        )

        self.assertEqual(
            self.client.post(
                "/projects",
                data={
                    "action": "add",
                    "name": "Neon Persistence Project",
                    "description": "A PostgreSQL persistence test.",
                    "technologies": "Python, Flask, Neon",
                    "status": "Completed",
                },
                follow_redirects=True,
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/certifications",
                data={
                    "action": "add",
                    "name": "PostgreSQL Test Certificate",
                    "issuer": "Integration Tests",
                    "issue_date": date.today().isoformat(),
                    "link": "",
                },
                follow_redirects=True,
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/assessments",
                data={
                    "action": "add",
                    "title": "PostgreSQL Test Assessment",
                    "category": "Technical",
                    "skill_name": "",
                    "score": "87",
                    "confidence": "75",
                    "taken_on": date.today().isoformat(),
                },
                follow_redirects=True,
            ).status_code,
            200,
        )

        restarted = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "postgresql-test-secret-at-least-32-characters",
                "DATABASE_URL": TEST_DATABASE_URL,
                "DATABASE": TEST_DATABASE_URL,
                "AI_API_KEY": "",
                "SEED_DEMO_DATA": False,
                "WTF_CSRF_ENABLED": False,
            }
        )
        restarted_client = restarted.test_client()
        login = restarted_client.post(
            "/login",
            data={"email": self.email, "password": "Strong-pass-123"},
            follow_redirects=True,
        )
        self.assertEqual(login.status_code, 200)
        self.assertIn(b"PostgreSQL Test Student", login.data)
        self.assertEqual(restarted_client.get("/skills").status_code, 200)
        self.assertIn(b"PostgreSQL", restarted_client.get("/skills").data)
        self.assertEqual(restarted_client.get("/projects").status_code, 200)
        self.assertIn(b"Neon Persistence Project", restarted_client.get("/projects").data)
        self.assertIn(b"PostgreSQL Test Certificate", restarted_client.get("/certifications").data)
        self.assertIn(b"PostgreSQL Test Assessment", restarted_client.get("/assessments").data)

    def test_growth_completion_and_faculty_operations(self):
        registered = register_and_login(
            self.client,
            self.app,
            {
                "name": "Growth Test Student",
                "email": self.email,
                "password": "Strong-pass-123",
                "role": "student",
            },
        )
        self.assertEqual(registered.status_code, 200)
        self.assertEqual(
            self.client.post(
                "/career",
                data={"career_goal": "Software Developer"},
                follow_redirects=True,
            ).status_code,
            200,
        )

        today = date.today()
        previous_month_end = today.replace(day=1) - timedelta(days=1)
        with self.app.app_context():
            from studentpulse.db import get_db

            db = get_db()
            student_id = db.execute(
                "SELECT id FROM users WHERE email=?", (self.email,)
            ).fetchone()["id"]
            task = db.execute(
                "SELECT id FROM tasks WHERE user_id=(SELECT id FROM users WHERE email=? ) "
                "AND completed=0 LIMIT 1",
                (self.email,),
            ).fetchone()
            db.executemany(
                "INSERT INTO assessments(user_id, title, category, skill_name, score, confidence, taken_on) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        student_id,
                        "Previous month PostgreSQL assessment",
                        "Technical",
                        "SQL",
                        60,
                        70,
                        previous_month_end.isoformat(),
                    ),
                    (
                        student_id,
                        "Current month PostgreSQL assessment",
                        "Technical",
                        "SQL",
                        90,
                        80,
                        today.isoformat(),
                    ),
                ],
            )
            faculty_email = f"faculty-{uuid.uuid4().hex}@example.test"
            self.faculty_email = faculty_email
            cursor = db.execute(
                "INSERT INTO users(name, email, password_hash, role) "
                "VALUES (?, ?, ?, 'faculty')",
                ("PostgreSQL Faculty", faculty_email, generate_password_hash("Faculty-pass-123")),
            )
            faculty_id = cursor.lastrowid
            db.execute("INSERT INTO profiles(user_id) VALUES (?)", (faculty_id,))
            db.execute(
                "INSERT INTO faculty_student_assignments(faculty_id, student_id) VALUES (?, ?)",
                (faculty_id, student_id),
            )
            db.commit()

        if task:
            self.assertEqual(
                self.client.post(
                    "/growth-plan",
                    data={"action": "toggle", "task_id": str(task["id"])},
                    follow_redirects=True,
                ).status_code,
                200,
            )

        faculty_client = self.app.test_client()
        login = faculty_client.post(
            "/login",
            data={"email": faculty_email, "password": "Faculty-pass-123"},
            follow_redirects=True,
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(faculty_client.get("/faculty").status_code, 200)
        analytics_response = self.client.get("/api/v1/analytics")
        self.assertEqual(analytics_response.status_code, 200)
        monthly_assessments = [
            item for item in analytics_response.json["monthly_assessments"]
            if item["count"]
        ]
        expected_months = sorted(
            {previous_month_end.strftime("%Y-%m"), today.strftime("%Y-%m")}
        )
        self.assertEqual(
            [item["month"] for item in monthly_assessments],
            expected_months,
        )
        self.assertEqual(
            [item["average"] for item in monthly_assessments],
            [60, 90],
        )
        technical_series = next(
            item for item in analytics_response.json["monthly_category_series"]
            if item["category"] == "Technical"
        )
        self.assertEqual(
            [score for score in technical_series["scores"] if score is not None],
            [60, 90],
        )
        self.assertEqual(self.client.get("/analytics").status_code, 200)

        with self.app.app_context():
            from studentpulse.services import faculty_dashboard_data

            cohort_trends = faculty_dashboard_data(faculty_id)["assessment_trends"]
        matching_trends = [
            item for item in cohort_trends if item["month"] in expected_months
        ]
        self.assertEqual(
            [item["month"] for item in matching_trends],
            expected_months,
        )
        self.assertTrue(all(item["count"] >= 1 for item in matching_trends))
        self.assertEqual(
            faculty_client.get(f"/faculty/students/{student_id}").status_code,
            200,
        )
        self.assertEqual(
            faculty_client.get("/faculty/export/cohort.csv").status_code,
            200,
        )
        self.assertEqual(
            faculty_client.get(f"/faculty/students/{student_id}/export.csv").status_code,
            200,
        )
        self.assertEqual(
            faculty_client.post(
                f"/faculty/students/{student_id}/feedback",
                data={"feedback_type": "General", "message": "PostgreSQL faculty feedback."},
                follow_redirects=True,
            ).status_code,
            200,
        )
        self.assertEqual(
            faculty_client.post(
                f"/faculty/students/{student_id}/assign-task",
                data={
                    "title": "PostgreSQL faculty task",
                    "description": "Complete the integration workflow.",
                    "skill_name": "SQL",
                    "priority": "Medium",
                    "estimated_minutes": "30",
                },
                follow_redirects=True,
            ).status_code,
            200,
        )
        student_tasks = self.client.get("/growth-plan")
        self.assertIn(b"PostgreSQL faculty task", student_tasks.data)
        with self.app.app_context():
            from studentpulse.db import get_db

            assigned_task = get_db().execute(
                "SELECT id FROM tasks WHERE user_id=? AND title=?",
                (student_id, "PostgreSQL faculty task"),
            ).fetchone()
        self.assertIsNotNone(assigned_task)
        self.assertEqual(
            self.client.post(
                "/growth-plan",
                data={"action": "toggle", "task_id": str(assigned_task["id"])},
                follow_redirects=True,
            ).status_code,
            200,
        )
        with self.app.app_context():
            from studentpulse.db import get_db

            completed = get_db().execute(
                "SELECT completed FROM tasks WHERE id=? AND user_id=?",
                (assigned_task["id"], student_id),
            ).fetchone()
        self.assertEqual(completed["completed"], 1)
