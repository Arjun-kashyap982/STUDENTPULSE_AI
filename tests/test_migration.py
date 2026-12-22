import os
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import unquote, urlsplit

from scripts import migrate_sqlite_to_postgres as migration


TEST_MIGRATION_DATABASE_URL = os.environ.get("TEST_MIGRATION_DATABASE_URL", "").strip()


class SQLiteToPostgreSQLMigrationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.source_path = Path(self.temp_dir.name) / "source.sqlite3"
        self.open_connections = []

    def tearDown(self):
        for connection in self.open_connections:
            connection.close()
        self.temp_dir.cleanup()

    def create_source(self, include_assignments=True):
        connection = sqlite3.connect(str(self.source_path))
        connection.execute("PRAGMA foreign_keys = ON")
        for table in migration.TABLES:
            if table == "users":
                connection.execute(
                    'CREATE TABLE "users" (id INTEGER PRIMARY KEY)'
                )
            elif table == "faculty_student_assignments":
                if include_assignments:
                    connection.execute(
                        """
                        CREATE TABLE faculty_student_assignments (
                            faculty_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                            student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                            assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                            PRIMARY KEY (faculty_id, student_id),
                            CHECK (faculty_id <> student_id)
                        )
                        """
                    )
            else:
                connection.execute(
                    f'CREATE TABLE "{table}" (id INTEGER PRIMARY KEY)'
                )

        connection.executemany(
            "INSERT INTO users(id) VALUES (?)",
            [(101,), (202,)],
        )
        if include_assignments:
            connection.execute(
                "INSERT INTO faculty_student_assignments "
                "(faculty_id, student_id, assigned_at) VALUES (?, ?, ?)",
                (101, 202, "2026-01-02 03:04:05"),
            )
        connection.commit()
        connection.close()

    def inspect_source(self):
        source, counts, columns = migration.inspect_sqlite(self.source_path)
        self.open_connections.append(source)
        return source, counts, columns

    def test_source_inspection_includes_assignment_pair_and_timestamp(self):
        self.create_source()
        source, counts, columns = self.inspect_source()

        self.assertEqual(counts["faculty_student_assignments"], 1)
        self.assertEqual(
            columns["faculty_student_assignments"],
            ["faculty_id", "student_id", "assigned_at"],
        )

    def test_older_source_without_assignment_table_is_treated_as_empty(self):
        self.create_source(include_assignments=False)
        source, counts, columns = self.inspect_source()

        self.assertEqual(counts["faculty_student_assignments"], 0)
        self.assertEqual(columns["faculty_student_assignments"], [])

        cursor = MagicMock()
        cursor.execute.return_value.fetchone.return_value = {"count": 0}
        count = migration.copy_table_rows(
            source,
            cursor,
            "faculty_student_assignments",
            columns["faculty_student_assignments"],
        )
        self.assertEqual(count, 0)
        cursor.executemany.assert_not_called()

    def test_assignment_copy_preserves_relationship_and_timestamp(self):
        self.create_source()
        source, _counts, columns = self.inspect_source()
        cursor = MagicMock()
        cursor.execute.return_value.fetchone.return_value = {"count": 1}

        count = migration.copy_table_rows(
            source,
            cursor,
            "faculty_student_assignments",
            columns["faculty_student_assignments"],
        )

        self.assertEqual(count, 1)
        insert_sql, values = cursor.executemany.call_args.args
        self.assertIn('"faculty_id", "student_id", "assigned_at"', insert_sql)
        self.assertEqual(values, [(101, 202, "2026-01-02 03:04:05")])

    def test_assignment_verification_rejects_different_pairs_or_timestamps(self):
        self.create_source()
        source, _counts, columns = self.inspect_source()
        matching = MagicMock()
        matching.execute.return_value.fetchall.return_value = [
            {
                "faculty_id": 101,
                "student_id": 202,
                "assigned_at": "2026-01-02 03:04:05",
            }
        ]
        migration.verify_assignment_rows(matching, source, columns)

        mismatched = MagicMock()
        mismatched.execute.return_value.fetchall.return_value = [
            {
                "faculty_id": 101,
                "student_id": 303,
                "assigned_at": "2026-01-02 03:04:05",
            }
        ]
        with self.assertRaisesRegex(RuntimeError, "faculty_student_assignments differs"):
            migration.verify_assignment_rows(mismatched, source, columns)

        wrong_timestamp = MagicMock()
        wrong_timestamp.execute.return_value.fetchall.return_value = [
            {
                "faculty_id": 101,
                "student_id": 202,
                "assigned_at": "2026-01-03 03:04:05",
            }
        ]
        with self.assertRaisesRegex(RuntimeError, "faculty_student_assignments differs"):
            migration.verify_assignment_rows(wrong_timestamp, source, columns)

    def test_assignment_schema_verification_requires_constraints_and_index(self):
        constraints = [
            {"contype": "p", "definition": "PRIMARY KEY (faculty_id, student_id)"},
            {"contype": "c", "definition": "CHECK ((faculty_id <> student_id))"},
            {
                "contype": "f",
                "definition": (
                    "FOREIGN KEY (faculty_id) REFERENCES users(id) ON DELETE CASCADE"
                ),
            },
            {
                "contype": "f",
                "definition": (
                    "FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE"
                ),
            },
        ]
        index = {
            "indexname": "idx_faculty_student_assignments_student",
            "indexdef": (
                "CREATE INDEX idx_faculty_student_assignments_student "
                "ON public.faculty_student_assignments USING btree "
                "(student_id, faculty_id)"
            ),
        }
        pg_connection = MagicMock()
        pg_connection.execute.side_effect = [
            MagicMock(fetchall=MagicMock(return_value=constraints)),
            MagicMock(fetchall=MagicMock(return_value=[index])),
        ]
        migration.verify_assignment_schema(pg_connection)

        missing_index = MagicMock()
        missing_index.execute.side_effect = [
            MagicMock(fetchall=MagicMock(return_value=constraints)),
            MagicMock(fetchall=MagicMock(return_value=[])),
        ]
        with self.assertRaisesRegex(RuntimeError, "missing idx_faculty_student_assignments_student"):
            migration.verify_assignment_schema(missing_index)

        missing_check = MagicMock()
        missing_check.execute.side_effect = [
            MagicMock(
                fetchall=MagicMock(
                    return_value=[
                        constraint
                        for constraint in constraints
                        if constraint["contype"] != "c"
                    ]
                )
            ),
            MagicMock(fetchall=MagicMock(return_value=[index])),
        ]
        with self.assertRaisesRegex(RuntimeError, "faculty_id <> student_id"):
            migration.verify_assignment_schema(missing_check)


@unittest.skipUnless(
    TEST_MIGRATION_DATABASE_URL,
    "TEST_MIGRATION_DATABASE_URL is not configured",
)
class PostgreSQLAssignmentMigrationTestCase(unittest.TestCase):
    def test_assignment_migration_on_dedicated_disposable_database(self):
        database_name = unquote(
            urlsplit(TEST_MIGRATION_DATABASE_URL).path.rstrip("/").rsplit("/", 1)[-1]
        )
        if not database_name.endswith("_migration_test"):
            self.fail(
                "Refusing to run migration test unless the database name ends "
                "with '_migration_test'."
            )

        import psycopg

        connection_kwargs = {}
        if "sslmode=" not in TEST_MIGRATION_DATABASE_URL:
            connection_kwargs["sslmode"] = "require"
        connection = psycopg.connect(
            TEST_MIGRATION_DATABASE_URL, **connection_kwargs
        )
        try:
            self.assertEqual(
                connection.execute("SELECT current_database()").fetchone()[0],
                database_name,
            )
            public_table_count = connection.execute(
                "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public'"
            ).fetchone()[0]
            if public_table_count:
                self.fail(
                    "Refusing to run migration test unless the dedicated "
                    "database has no public tables."
                )
        finally:
            connection.close()

        from studentpulse import create_app

        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            source_path = temporary_path / "migration-source.sqlite3"
            source_app = create_app(
                {
                    "TESTING": True,
                    "SECRET_KEY": "migration-source-test-secret-at-least-32",
                    "DATABASE": str(source_path),
                    "DATABASE_URL": "",
                    "SEED_DEMO_DATA": False,
                    "WTF_CSRF_ENABLED": False,
                }
            )
            faculty_email = f"migration-faculty-{uuid.uuid4().hex}@example.test"
            student_email = f"migration-student-{uuid.uuid4().hex}@example.test"
            with source_app.app_context():
                from studentpulse.db import get_db

                db = get_db()
                faculty_id = db.execute(
                    "INSERT INTO users(name, email, password_hash, role) "
                    "VALUES (?, ?, ?, 'faculty')",
                    ("Migration Test Faculty", faculty_email, "test-hash"),
                ).lastrowid
                student_id = db.execute(
                    "INSERT INTO users(name, email, password_hash, role) "
                    "VALUES (?, ?, ?, 'student')",
                    ("Migration Test Student", student_email, "test-hash"),
                ).lastrowid
                db.execute(
                    "INSERT INTO faculty_student_assignments "
                    "(faculty_id, student_id, assigned_at) VALUES (?, ?, ?)",
                    (faculty_id, student_id, "2026-01-02 03:04:05"),
                )
                db.commit()

            try:
                with patch.dict(
                    os.environ,
                    {
                        "DATABASE_URL": TEST_MIGRATION_DATABASE_URL,
                        "APP_ENV": "development",
                        "SEED_DEMO_DATA": "0",
                        "ALLOW_FACULTY_REGISTRATION": "0",
                    },
                ), patch.object(migration, "PROJECT_ROOT", temporary_path):
                    migration.migrate(
                        source=source_path,
                        database_url=TEST_MIGRATION_DATABASE_URL,
                        dry_run=False,
                    )

                connection = psycopg.connect(
                    TEST_MIGRATION_DATABASE_URL, **connection_kwargs
                )
                try:
                    result = connection.execute(
                        "SELECT faculty_id, student_id, assigned_at "
                        "FROM faculty_student_assignments WHERE faculty_id=%s",
                        (faculty_id,),
                    ).fetchall()
                    self.assertEqual(
                        [
                            (row[0], row[1], str(row[2]))
                            for row in result
                        ],
                        [(faculty_id, student_id, "2026-01-02 03:04:05")],
                    )
                finally:
                    connection.close()
            finally:
                connection = psycopg.connect(
                    TEST_MIGRATION_DATABASE_URL, **connection_kwargs
                )
                try:
                    connection.execute(
                        "DELETE FROM users WHERE email IN (%s, %s)",
                        (faculty_email, student_email),
                    )
                    connection.commit()
                finally:
                    connection.close()


if __name__ == "__main__":
    unittest.main()
