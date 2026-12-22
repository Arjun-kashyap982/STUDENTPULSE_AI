import os
import re
import secrets
from datetime import date, timedelta
from pathlib import Path

import click
from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect
from flask_limiter.errors import RateLimitExceeded
from werkzeug.exceptions import HTTPException
from werkzeug.security import generate_password_hash

from .db import close_db, get_db, init_db, purge_expired_ai_messages, seed_demo
from .extensions import limiter
from .guest_demo import guest
from .routes import main


def create_app(test_config=None):
    project_root = Path(__file__).resolve().parent.parent
    if not os.environ.get("VERCEL"):
        load_dotenv(project_root / ".env")
    app_environment = os.environ.get("APP_ENV", "development").lower()
    secret_key = os.environ.get("SECRET_KEY")
    if (
        (not secret_key or secret_key == "replace-with-a-long-random-secret")
        and app_environment != "production"
        and test_config is None
        and not os.environ.get("VERCEL")
    ):
        secret_key = secrets.token_hex(32)
        env_file = project_root / ".env"
        existing_env = env_file.read_text(encoding="utf-8") if env_file.exists() else ""
        env_lines = existing_env.splitlines()
        for index, line in enumerate(env_lines):
            if line.startswith("SECRET_KEY="):
                env_lines[index] = f"SECRET_KEY={secret_key}"
                break
        else:
            env_lines.append(f"SECRET_KEY={secret_key}")
        env_file.write_text("\n".join(env_lines) + "\n", encoding="utf-8")
        os.environ["SECRET_KEY"] = secret_key
    default_database = (
        "/tmp/studentpulse.sqlite3"
        if os.environ.get("VERCEL")
        else str(Path(project_root / "instance" / "studentpulse.sqlite3"))
    )
    if app_environment == "production":
        if not secret_key or secret_key == "replace-with-a-long-random-secret":
            raise RuntimeError("Set SECRET_KEY before starting StudentPulse AI in production.")
        if len(secret_key) < 32:
            raise RuntimeError("SECRET_KEY must be at least 32 characters in production.")

    rate_limit_storage_uri = os.environ.get("RATELIMIT_STORAGE_URI", "").strip()
    if app_environment == "production":
        if rate_limit_storage_uri and not rate_limit_storage_uri.startswith(
            ("redis://", "rediss://")
        ):
            raise RuntimeError(
                "RATELIMIT_STORAGE_URI must be a Redis URL when configured in production."
            )
    if not rate_limit_storage_uri:
        rate_limit_storage_uri = "memory://"

    seed_demo_data = os.environ.get(
        "SEED_DEMO_DATA", "0" if app_environment == "production" else "1"
    ).strip().lower() in {"1", "true", "yes"}
    allow_faculty_registration = os.environ.get(
        "ALLOW_FACULTY_REGISTRATION",
        "0" if app_environment == "production" else "1",
    ).strip().lower() in {"1", "true", "yes"}
    try:
        ai_chat_retention_days = int(os.environ.get("AI_CHAT_RETENTION_DAYS", "0"))
    except ValueError as exc:
        raise RuntimeError("AI_CHAT_RETENTION_DAYS must be a non-negative integer.") from exc
    if ai_chat_retention_days < 0:
        raise RuntimeError("AI_CHAT_RETENTION_DAYS must be a non-negative integer.")
    try:
        ai_timeout_seconds = int(os.environ.get("AI_TIMEOUT_SECONDS", "30"))
    except ValueError as exc:
        raise RuntimeError("AI_TIMEOUT_SECONDS must be an integer between 1 and 120.") from exc
    if not 1 <= ai_timeout_seconds <= 120:
        raise RuntimeError("AI_TIMEOUT_SECONDS must be an integer between 1 and 120.")

    app = Flask(
        __name__,
        instance_relative_config=True,
        template_folder=str(project_root / "templates"),
        static_folder=str(project_root / "static"),
    )
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if (
        os.environ.get("VERCEL")
        and app_environment == "production"
        and not database_url
        and test_config is None
    ):
        raise RuntimeError(
            "Set DATABASE_URL to a Neon PostgreSQL connection URL on Vercel."
        )
    app.config.from_mapping(
        SECRET_KEY=secret_key or "dev-key-change-before-deployment",
        APP_ENV=app_environment,
        DATABASE_URL=database_url,
        DATABASE=database_url or os.environ.get("DATABASE_PATH", default_database),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        AI_API_KEY=os.environ.get("AI_API_KEY", ""),
        AI_BASE_URL=os.environ.get("AI_BASE_URL", "https://api.openai.com/v1"),
        AI_MODEL=os.environ.get("AI_MODEL", "gpt-4o-mini"),
        AI_TIMEOUT_SECONDS=ai_timeout_seconds,
        RATELIMIT_STORAGE_URI=rate_limit_storage_uri,
        RATELIMIT_HEADERS_ENABLED=True,
        RATELIMIT_STRATEGY="moving-window",
        RATELIMIT_IN_MEMORY_FALLBACK_ENABLED=False,
        RATELIMIT_SWALLOW_ERRORS=False,
        RATE_LIMIT_LOGIN=os.environ.get("RATE_LIMIT_LOGIN", "5 per minute"),
        RATE_LIMIT_REGISTRATION=os.environ.get("RATE_LIMIT_REGISTRATION", "5 per hour"),
        RATE_LIMIT_PASSWORD=os.environ.get("RATE_LIMIT_PASSWORD", "5 per hour"),
        RATE_LIMIT_AI_CHAT=os.environ.get("RATE_LIMIT_AI_CHAT", "20 per hour"),
        RATE_LIMIT_AI_GROWTH_PLAN=os.environ.get("RATE_LIMIT_AI_GROWTH_PLAN", "6 per hour"),
        RATE_LIMIT_AI_ANALYTICS=os.environ.get("RATE_LIMIT_AI_ANALYTICS", "12 per hour"),
        RATE_LIMIT_AI_INTERVIEW=os.environ.get("RATE_LIMIT_AI_INTERVIEW", "10 per hour"),
        RATE_LIMIT_EXPENSIVE_API=os.environ.get("RATE_LIMIT_EXPENSIVE_API", "60 per minute"),
        MAIL_SERVER=os.environ.get("MAIL_SERVER", ""),
        MAIL_PORT=int(os.environ.get("MAIL_PORT", "587")),
        MAIL_USERNAME=os.environ.get("MAIL_USERNAME", ""),
        MAIL_PASSWORD=os.environ.get("MAIL_PASSWORD", ""),
        MAIL_DEFAULT_SENDER=os.environ.get("MAIL_DEFAULT_SENDER", ""),
        MAIL_USE_TLS=os.environ.get("MAIL_USE_TLS", "1").strip().lower() in {"1", "true", "yes"},
        MAIL_USE_SSL=os.environ.get("MAIL_USE_SSL", "0").strip().lower() in {"1", "true", "yes"},
        MAIL_TIMEOUT=10,
        PUBLIC_BASE_URL=os.environ.get("PUBLIC_BASE_URL", "").rstrip("/"),
        EMAIL_VERIFICATION_TOKEN_HOURS=24,
        PASSWORD_RESET_TOKEN_HOURS=1,
        AI_CHAT_RETENTION_DAYS=ai_chat_retention_days,
        DEBUG=app_environment != "production" and os.environ.get("FLASK_DEBUG", "0") == "1",
        SEED_DEMO_DATA=seed_demo_data,
        ALLOW_FACULTY_REGISTRATION=allow_faculty_registration,
        TRUSTED_HOSTS=[
            host.strip()
            for host in os.environ.get("TRUSTED_HOSTS", "").split(",")
            if host.strip()
        ] or None,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=app_environment == "production",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_REFRESH_EACH_REQUEST=False,
        WTF_CSRF_ENABLED=True,
    )
    if test_config:
        app.config.update(test_config)
    if (
        app.config["APP_ENV"] == "production"
        and app.config["RATELIMIT_STORAGE_URI"] == "memory://"
    ):
        app.logger.warning(
            "RATELIMIT_STORAGE_URI is not configured; using per-instance memory:// "
            "rate limits. Counters are temporary and not shared across serverless "
            "instances, so this is not suitable for production-grade abuse protection."
        )
    if not os.environ.get("VERCEL"):
        Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    CSRFProtect(app)
    app.register_blueprint(main)
    app.register_blueprint(guest)
    app.teardown_appcontext(close_db)

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        retry_after = getattr(g, "ai_provider_retry_after", None)
        if retry_after is not None:
            response.headers["Retry-After"] = str(retry_after)
        if app_environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000"
            )
        return response

    limiter.init_app(app)

    @app.get("/healthz")
    def health_check():
        get_db().execute("SELECT 1").fetchone()
        return jsonify(status="ok")

    @app.errorhandler(CSRFError)
    def handle_csrf_error(exc):
        if request.path.startswith("/api/"):
            return jsonify(error=exc.description or "CSRF token missing or invalid."), 400
        return exc.get_response()

    @app.errorhandler(RateLimitExceeded)
    def handle_rate_limit_error(exc):
        response = exc.get_response()
        if request.path.startswith("/api/"):
            response.set_data(
                jsonify(
                    error="Too many requests. Please wait before trying again."
                ).get_data()
            )
            response.content_type = "application/json"
        else:
            response.set_data(render_template("429.html"))
            response.content_type = "text/html; charset=utf-8"
        return response

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc):
        if request.path.startswith("/api/"):
            return jsonify(error=exc.description or "Request error."), exc.code
        return exc.get_response()

    @app.context_processor
    def inject_workspace_alerts():
        user = getattr(g, "user", None)
        if user is None:
            return {}
        today = date.today().isoformat()
        horizon = (date.today() + timedelta(days=7)).isoformat()
        db = get_db()
        due_tasks = db.execute(
            "SELECT id, title, due_date FROM tasks WHERE user_id=? AND completed=0 "
            "AND due_date<>'' AND due_date<=? ORDER BY due_date, id LIMIT 6",
            (user["id"], horizon),
        ).fetchall()
        feedback_count = db.execute(
            "SELECT COUNT(*) AS c FROM faculty_feedback WHERE student_id=?",
            (user["id"],),
        ).fetchone()["c"]
        return {
            "shell_alerts": due_tasks,
            "shell_alert_count": len(due_tasks),
            "shell_feedback_count": feedback_count,
            "shell_today": today,
        }

    with app.app_context():
        init_db()
        if app.config["SEED_DEMO_DATA"]:
            seed_demo()

    @app.cli.command("create-faculty")
    def create_faculty_command():
        """Create a faculty account using an interactive password prompt."""
        name = click.prompt("Faculty name").strip()
        email = click.prompt("Faculty email").strip().lower()
        password = click.prompt(
            "Password", hide_input=True, confirmation_prompt=True
        )
        if not name or len(name) > 80:
            raise click.ClickException("Name must contain 1 to 80 characters.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
            raise click.ClickException("Enter a valid email address.")
        if len(password) < 12:
            raise click.ClickException("Faculty passwords must contain at least 12 characters.")

        db = get_db()
        if db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
            raise click.ClickException("An account with that email already exists.")
        cursor = db.execute(
            "INSERT INTO users(name, email, password_hash, role) VALUES (?, ?, ?, 'faculty')",
            (name, email, generate_password_hash(password)),
        )
        db.execute("INSERT INTO profiles(user_id) VALUES (?)", (cursor.lastrowid,))
        db.commit()
        click.echo(f"Faculty account created for {email}.")

    def resolve_assignment_users(faculty_email, student_email):
        db = get_db()
        faculty = db.execute(
            "SELECT id FROM users WHERE email=? AND role='faculty'",
            (faculty_email.strip().lower(),),
        ).fetchone()
        if not faculty:
            raise click.ClickException("No faculty account exists with that email.")
        student = db.execute(
            "SELECT id FROM users WHERE email=? AND role='student'",
            (student_email.strip().lower(),),
        ).fetchone()
        if not student:
            raise click.ClickException("No student account exists with that email.")
        return db, faculty["id"], student["id"]

    @app.cli.command("assign-student")
    @click.option("--faculty-email", required=True)
    @click.option("--student-email", required=True)
    def assign_student_command(faculty_email, student_email):
        """Grant a faculty account access to one student."""
        db, faculty_id, student_id = resolve_assignment_users(faculty_email, student_email)
        if db.execute(
            "SELECT 1 FROM faculty_student_assignments WHERE faculty_id=? AND student_id=?",
            (faculty_id, student_id),
        ).fetchone():
            click.echo("Student is already assigned to this faculty account.")
            return
        db.execute(
            "INSERT INTO faculty_student_assignments(faculty_id, student_id) VALUES (?, ?)",
            (faculty_id, student_id),
        )
        db.commit()
        click.echo("Student assigned to faculty account.")

    @app.cli.command("unassign-student")
    @click.option("--faculty-email", required=True)
    @click.option("--student-email", required=True)
    def unassign_student_command(faculty_email, student_email):
        """Revoke a faculty account's access to one student."""
        db, faculty_id, student_id = resolve_assignment_users(faculty_email, student_email)
        if not db.execute(
            "SELECT 1 FROM faculty_student_assignments WHERE faculty_id=? AND student_id=?",
            (faculty_id, student_id),
        ).fetchone():
            click.echo("Student is not assigned to this faculty account.")
            return
        db.execute(
            "DELETE FROM faculty_student_assignments WHERE faculty_id=? AND student_id=?",
            (faculty_id, student_id),
        )
        db.commit()
        click.echo("Student unassigned from faculty account.")

    @app.cli.command("reset-demo")
    def reset_demo_command():
        """Restore the clearly labeled demo account and its sample data."""
        if not app.config["SEED_DEMO_DATA"]:
            raise click.ClickException(
                "Demo data is disabled. Set SEED_DEMO_DATA=1 only for a safe demo environment."
            )
        seed_demo(reset=True)
        click.echo("Demo account restored: demo@studentpulse.ai / Demo1234!")

    @app.cli.command("purge-ai-chat")
    def purge_ai_chat_command():
        """Delete Career Advisor conversation messages older than the configured retention period."""
        retention_days = app.config["AI_CHAT_RETENTION_DAYS"]
        if retention_days <= 0:
            click.echo("Career Advisor conversation cleanup is disabled; set AI_CHAT_RETENTION_DAYS to a positive value.")
            return
        deleted = purge_expired_ai_messages(retention_days)
        click.echo(f"Deleted {deleted} expired Career Advisor conversation message(s).")

    return app
