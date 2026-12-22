import argparse
import hashlib
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
TABLES = (
    "users",
    "profiles",
    "role_skills",
    "skills",
    "skill_history",
    "projects",
    "certifications",
    "assessments",
    "tasks",
    "activities",
    "ai_messages",
    "account_tokens",
    "faculty_feedback",
    "faculty_student_assignments",
    "mock_interviews",
)
OPTIONAL_SOURCE_TABLES = {"faculty_student_assignments"}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_backup(source, backup_dir):
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_dir / f"studentpulse-{stamp}.sqlite3"
    source_connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    backup_connection = sqlite3.connect(str(backup))
    with backup_connection:
        source_connection.backup(backup_connection)
    source_connection.close()
    backup_connection.close()
    integrity = sqlite3.connect(str(backup)).execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise RuntimeError(f"SQLite backup failed integrity check: {integrity}")
    digest = sha256(backup)
    print(f"BACKUP {backup}")
    print(f"SHA256 {digest}")
    return backup


def inspect_sqlite(source):
    connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise RuntimeError(f"Source SQLite integrity check failed: {integrity}")
    foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_errors:
        raise RuntimeError(
            f"Source SQLite foreign-key check found {len(foreign_key_errors)} problem(s). "
            "Resolve them before migration."
        )

    counts = {}
    columns = {}
    for table in TABLES:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if not exists:
            if table in OPTIONAL_SOURCE_TABLES:
                counts[table] = 0
                columns[table] = []
                continue
            raise RuntimeError(f"Required source table is missing: {table}")
        counts[table] = connection.execute(
            f'SELECT COUNT(*) AS count FROM "{table}"'
        ).fetchone()["count"]
        columns[table] = [
            row["name"]
            for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
        ]
    return connection, counts, columns


def copy_table_rows(sqlite_db, destination_cursor, table, table_columns):
    if table_columns:
        rows = sqlite_db.execute(f'SELECT * FROM "{table}"').fetchall()
        if rows:
            placeholders = ", ".join(["%s"] * len(table_columns))
            column_sql = ", ".join(f'"{column}"' for column in table_columns)
            insert_sql = (
                f'INSERT INTO "{table}" ({column_sql}) VALUES ({placeholders})'
            )
            if table == "role_skills":
                insert_sql += " ON CONFLICT DO NOTHING"
            values = [
                tuple(row[column] for column in table_columns)
                for row in rows
            ]
            destination_cursor.executemany(insert_sql, values)

    return destination_cursor.execute(
        f'SELECT COUNT(*) AS count FROM "{table}"'
    ).fetchone()["count"]


def print_summary(counts, destination=None):
    for table in TABLES:
        suffix = f" -> {destination[table]}" if destination is not None else ""
        print(f"COUNT {table}={counts[table]}{suffix}")


def verify_assignment_schema(pg_connection):
    constraints = pg_connection.execute(
        """
        SELECT contype, pg_get_constraintdef(oid) AS definition
        FROM pg_constraint
        WHERE conrelid = 'public.faculty_student_assignments'::regclass
        """
    ).fetchall()
    definitions = [
        (row["contype"], " ".join(row["definition"].lower().split()))
        for row in constraints
    ]
    required_constraints = (
        ("p", "primary key (faculty_id, student_id)"),
        ("c", "faculty_id <> student_id"),
        (
            "f",
            "foreign key (faculty_id) references users(id) on delete cascade",
        ),
        (
            "f",
            "foreign key (student_id) references users(id) on delete cascade",
        ),
    )
    for constraint_type, definition in required_constraints:
        if not any(
            actual_type == constraint_type and definition in actual_definition
            for actual_type, actual_definition in definitions
        ):
            raise RuntimeError(
                "Verification failed: faculty_student_assignments is missing "
                f"required constraint {definition}."
            )

    indexes = pg_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'public'
          AND tablename = 'faculty_student_assignments'
        """
    ).fetchall()
    if not any(
        row["indexname"] == "idx_faculty_student_assignments_student"
        and "(student_id, faculty_id)"
        in " ".join(row["indexdef"].lower().split())
        for row in indexes
    ):
        raise RuntimeError(
            "Verification failed: faculty_student_assignments is missing "
            "idx_faculty_student_assignments_student."
        )


def verify_assignment_rows(pg_connection, sqlite_db, columns):
    assignment_columns = columns.get("faculty_student_assignments", [])
    if not assignment_columns:
        return

    comparison_columns = ["faculty_id", "student_id"]
    if "assigned_at" in assignment_columns:
        comparison_columns.append("assigned_at")

    source_rows = sqlite_db.execute(
        "SELECT " + ", ".join(f'"{column}"' for column in comparison_columns)
        + ' FROM "faculty_student_assignments"'
    ).fetchall()
    destination_rows = pg_connection.execute(
        "SELECT " + ", ".join(f'"{column}"' for column in comparison_columns)
        + ' FROM "faculty_student_assignments"'
    ).fetchall()

    source_assignments = {
        tuple(row[column] for column in comparison_columns) for row in source_rows
    }
    destination_assignments = {
        tuple(row[column] for column in comparison_columns)
        for row in destination_rows
    }
    if source_assignments != destination_assignments:
        raise RuntimeError(
            "Verification failed: faculty_student_assignments differs from SQLite."
        )


def verify_destination(pg_connection, source_counts, sqlite_db, columns):
    verify_assignment_schema(pg_connection)

    for table in TABLES:
        row = pg_connection.execute(
            f'SELECT COUNT(*) AS count FROM "{table}"'
        ).fetchone()
        destination_count = row["count"]
        if (
            destination_count != source_counts[table]
            if table != "role_skills"
            else destination_count < source_counts[table]
        ):
            raise RuntimeError(
                f"Verification failed: {table} has {destination_count} rows, "
                f"but SQLite has {source_counts[table]}."
            )

    unvalidated = pg_connection.execute(
        """
        SELECT COUNT(*) AS count
        FROM pg_constraint
        WHERE contype = 'f'
          AND connamespace = 'public'::regnamespace
          AND NOT convalidated
        """
    ).fetchone()["count"]
    if unvalidated:
        raise RuntimeError(
            f"PostgreSQL foreign-key verification found {unvalidated} unvalidated constraint(s)."
        )

    id_columns = {
        "users": "id",
        "skills": "id",
        "skill_history": "id",
        "projects": "id",
        "certifications": "id",
        "assessments": "id",
        "tasks": "id",
        "activities": "id",
        "ai_messages": "id",
        "account_tokens": "id",
        "faculty_feedback": "id",
        "mock_interviews": "id",
        "profiles": "user_id",
    }
    for table, id_column in id_columns.items():
        source_rows = sqlite_db.execute(f'SELECT * FROM "{table}"').fetchall()
        if not source_rows:
            continue
        source_ids = [row[id_column] for row in source_rows]
        pg_connection.execute(
            f'SELECT * FROM "{table}" WHERE "{id_column}" = ANY(%s)',
            (source_ids,),
        )
        destination_rows = {
            row[id_column]: row for row in pg_connection.fetchall()
        }
        missing = set(source_ids) - set(destination_rows)
        if missing:
            raise RuntimeError(
                f"Verification failed: {table} is missing primary keys {sorted(missing)[:10]}."
            )
        for source_row in source_rows:
            destination_row = destination_rows[source_row[id_column]]
            differences = [
                column
                for column in columns[table]
                if source_row[column] != destination_row[column]
            ]
            if differences:
                raise RuntimeError(
                    f"Verification failed: {table} ID {source_row[id_column]} "
                    f"differs in {', '.join(differences)}."
                )

    foreign_key_checks = (
        ("profiles", "user_id", "users", "id"),
        ("skills", "user_id", "users", "id"),
        ("skill_history", "skill_id", "skills", "id"),
        ("skill_history", "user_id", "users", "id"),
        ("projects", "user_id", "users", "id"),
        ("certifications", "user_id", "users", "id"),
        ("assessments", "user_id", "users", "id"),
        ("tasks", "user_id", "users", "id"),
        ("tasks", "assigned_by", "users", "id"),
        ("activities", "user_id", "users", "id"),
        ("ai_messages", "user_id", "users", "id"),
        ("account_tokens", "user_id", "users", "id"),
        ("faculty_feedback", "student_id", "users", "id"),
        ("faculty_feedback", "faculty_id", "users", "id"),
        ("faculty_student_assignments", "faculty_id", "users", "id"),
        ("faculty_student_assignments", "student_id", "users", "id"),
        ("mock_interviews", "user_id", "users", "id"),
    )
    for child, child_column, parent, parent_column in foreign_key_checks:
        result = pg_connection.execute(
            f'SELECT COUNT(*) AS count FROM "{child}" c '
            f'LEFT JOIN "{parent}" p ON p."{parent_column}"=c."{child_column}" '
            f'WHERE c."{child_column}" IS NOT NULL AND p."{parent_column}" IS NULL'
        ).fetchone()["count"]
        if result:
            raise RuntimeError(
                f"Foreign-key verification failed: {child}.{child_column} "
                f"has {result} orphaned row(s)."
            )

    verify_assignment_rows(pg_connection, sqlite_db, columns)

    for row in sqlite_db.execute("SELECT role, skill_name, target_level, explanation FROM role_skills"):
        match = pg_connection.execute(
            "SELECT target_level, explanation FROM role_skills "
            "WHERE role=%s AND skill_name=%s",
            (row["role"], row["skill_name"]),
        ).fetchone()
        if not match or (
            match["target_level"] != row["target_level"]
            or match["explanation"] != row["explanation"]
        ):
            raise RuntimeError(
                f"Verification failed: role_skills record {row['role']}/{row['skill_name']} differs."
            )

    print("FOREIGN_KEYS=ok")
    print("PRIMARY_KEYS=verified")
    print("COUNTS=verified")


def migrate(source, database_url, dry_run):
    backup = create_backup(source, PROJECT_ROOT / "backups")
    sqlite_db, source_counts, columns = inspect_sqlite(backup)
    print_summary(source_counts)

    if dry_run:
        sqlite_db.close()
        print("DRY_RUN=ok (no PostgreSQL writes performed)")
        return

    if not database_url:
        raise RuntimeError("Set DATABASE_URL or pass --database-url.")

    sys.path.insert(0, str(PROJECT_ROOT))
    os.environ["DATABASE_URL"] = database_url
    os.environ["APP_ENV"] = "development"
    os.environ["SEED_DEMO_DATA"] = "0"
    os.environ["ALLOW_FACULTY_REGISTRATION"] = "0"

    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError("Install requirements.txt before running migration.") from exc

    connection_kwargs = {
        "row_factory": dict_row,
        "connect_timeout": 15,
        "application_name": "studentpulse-migration",
    }
    if "sslmode=" not in database_url:
        connection_kwargs["sslmode"] = "require"
    pg = psycopg.connect(database_url, **connection_kwargs)

    try:
        from studentpulse import create_app

        create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "migration-only-secret-at-least-32-characters",
                "DATABASE": database_url,
                "DATABASE_URL": database_url,
                "SEED_DEMO_DATA": False,
                "WTF_CSRF_ENABLED": False,
            }
        )
        pg_app_db = psycopg.connect(database_url, **connection_kwargs)
        pg_app_db.row_factory = dict_row
        try:
            for table in TABLES:
                existing = pg_app_db.execute(
                    f'SELECT COUNT(*) AS count FROM "{table}"'
                ).fetchone()["count"]
                if table != "role_skills" and existing:
                    raise RuntimeError(
                        f"Destination table {table} already contains {existing} rows. "
                        "No records will be overwritten. Migrate only into an empty Neon schema."
                    )
            pg_app_db.commit()
        finally:
            pg_app_db.close()

        direct_cursor = pg.cursor()
        direct_cursor.execute("BEGIN")
        destination_counts = {}

        for table in TABLES:
            destination_counts[table] = copy_table_rows(
                sqlite_db, direct_cursor, table, columns[table]
            )

        id_tables = (
            "users",
            "skills",
            "skill_history",
            "projects",
            "certifications",
            "assessments",
            "tasks",
            "activities",
            "ai_messages",
            "account_tokens",
            "faculty_feedback",
            "mock_interviews",
        )
        for table in id_tables:
            direct_cursor.execute(
                f"""
                SELECT setval(
                    pg_get_serial_sequence('{table}', 'id'),
                    COALESCE((SELECT MAX(id) FROM "{table}"), 1),
                    EXISTS (SELECT 1 FROM "{table}")
                )
                """
            )
        verify_destination(direct_cursor, source_counts, sqlite_db, columns)
        direct_cursor.execute("COMMIT")
        print_summary(source_counts, destination_counts)
        print("MIGRATION=ok")
        print(f"BACKUP={backup}")
    except Exception:
        try:
            pg.rollback()
        except Exception:
            pass
        raise
    finally:
        sqlite_db.close()
        pg.close()


def parse_args():
    parser = argparse.ArgumentParser(
        description="Safely transfer StudentPulse AI data from SQLite to PostgreSQL."
    )
    parser.add_argument(
        "--source",
        default=str(PROJECT_ROOT / "instance" / "studentpulse.sqlite3"),
        help="Source SQLite database path.",
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        help="PostgreSQL DATABASE_URL. Neon pooled URL is recommended for Vercel.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Create a backup and inspect source data without writing PostgreSQL.",
    )
    parser.add_argument(
        "--backup-only",
        action="store_true",
        help="Create and verify a backup without connecting to PostgreSQL.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    source = Path(args.source)
    if not source.is_file():
        raise SystemExit(f"Source SQLite database does not exist: {source}")

    if args.backup_only:
        backup = create_backup(source, PROJECT_ROOT / "backups")
        print(f"BACKUP_ONLY=ok {backup}")
        return

    migrate(
        source=source,
        database_url=args.database_url,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
