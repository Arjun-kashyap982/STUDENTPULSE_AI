# StudentPulse AI — Context and System Architecture

This section is suitable for the MCA project report and viva. It documents the current Flask implementation with SQLite and PostgreSQL support; dashed or “future scope” items are not implemented features.

PostgreSQL, SMTP, and optional provider nodes describe implemented code paths/configuration, not proof of live integration or deployment. See the [ESE evidence and evaluation report](ese-evidence-and-evaluation.md) for the verification status.

## Diagram 1 — Level 0 Context Diagram

![Level 0 context diagram showing the student, StudentPulse AI, optional AI endpoint, and browser-opened learning links](../static/images/architecture-context.svg)

The Level 0 process treats StudentPulse AI as one system and keeps internal modules and its database inside the system boundary.

### External data flows

- **Student → StudentPulse AI:** registration/login, profile and career-goal edits, skills and evidence, project/certificate details, growth-task updates, analytics and Career Advisor requests.
- **StudentPulse AI → Student:** dashboard metrics, readiness and skill-gap explanations, rules-based suggestions, saved growth tasks, and personalized Career Advisor responses.
- **StudentPulse AI ↔ optional AI endpoint:** only when configured, growth-plan generation, analytics explanations, and mock-interview question generation/evaluation call the provider. Growth-plan prompts include the selected career goal, readiness, role-skill gaps, assessment/calibration aggregates, and review-due skill names. Analytics explanations include skill alignment and assessment/task aggregates. Mock interviews send the role, selected skill and difficulty; answer evaluation also sends the question and student answer. Account identity, college, profile notes, project descriptions, and skill evidence are excluded. The Flask AI client applies a bounded timeout, validates provider envelopes and feature-specific output, and returns explicit errors instead of fabricated AI responses. The rules-based Career Advisor does not call this endpoint. Its messages and responses are persisted per user and thread in the configured database; users can clear a thread, and an administrator may opt in to scheduled retention cleanup.
- **Student ↔ configured SMTP service:** registration verification and password recovery send time-limited, one-time links when SMTP and the public application URL are explicitly configured. The database stores token hashes, not the delivered tokens.
- **Student ↔ external learning websites:** recommendations currently provide Google skill-search links that the student opens in a browser. StudentPulse AI does not call YouTube, GitHub, Coursera, freeCodeCamp, Microsoft Learn, AWS Skill Builder, or other learning-platform APIs.

The optional provider client uses an OpenAI-compatible Chat Completions request format. The default configuration is OpenAI; there is no Gemini-specific client or verified Gemini integration in this release. A compatible endpoint can be configured through server environment variables, but Gemini support should not be claimed unless configured and tested separately. Career Advisor guidance is produced by in-app deterministic rules using the signed-in student's saved profile, career goal, and skill-gap analysis; it does not depend on `AI_API_KEY` and does not send conversation messages externally. The application stores account identity/contact details, hashed credentials, academic/profile fields, skills/evidence, projects/certifications, manually recorded assessments, tasks/activity, faculty feedback, and per-user Career Advisor conversation history in SQLite or PostgreSQL. Account deletion removes account-linked records; chat cleanup is disabled unless explicitly configured and scheduled.

### Editable Mermaid source

See [`diagrams/context-level0.mmd`](diagrams/context-level0.mmd).

## Diagram 2 — Internal System Architecture

![Internal StudentPulse AI architecture showing the frontend, Flask routes, implemented Python services, SQLite or PostgreSQL storage, explicit faculty-student assignments, optional AI endpoint, and unimplemented future scope](../static/images/architecture-internal.svg)

The current in-app architecture page also includes a live request-flow diagram for the REST API and optional AI path. The API-specific editable diagram is [`diagrams/api-readiness-flow.mmd`](diagrams/api-readiness-flow.mmd).

### Implemented components

1. **Frontend:** Jinja-rendered HTML, CSS and JavaScript. Chart.js renders analytics from values produced by Flask.
2. **Flask routes:** handle page requests, session-protected REST v1 endpoints, JSON AI endpoints, validation, CSRF, signed sessions, user ownership checks, and faculty-to-student assignment checks.
3. **Authentication and profile service:** email-verified registration, login, Werkzeug password hashes, hashed single-use verification/reset tokens, revocable sessions, profile records, and account-scoped data. Existing accounts are treated as verified by additive migrations; browsers with pre-upgrade session cookies must sign in once again.
4. **Career and skill-gap service:** role-to-skill targets, readiness scoring, gap priority and transparent Python rules. This is not a trained ML model.
5. **Growth-plan and task service:** starter/custom tasks, skill association, priority, estimate, optional deadline and completion activity.
6. **Projects and certifications:** account-scoped CRUD for portfolio evidence.
7. **Dashboard and analytics:** readiness, progress, saved activity, achievements, text-based proof signals, and chart aggregates are derived from the configured database. Assessment comparisons use the student's manually recorded score and confidence values.
8. **Assessments:** account-scoped create, edit, and delete for manually recorded scores, category, focused skill, date, and self-reported confidence.
9. **REST API v1:** read-only, account-scoped JSON endpoints for readiness, portfolio, roadmap, and analytics data. The OpenAPI 3.1 document is served at `/api/v1/openapi.json`; the signed-in API Explorer can try each endpoint.
10. **Career Advisor and optional AI features:** Career Advisor provides deterministic guidance for skill development, placement preparation, resumes, and interviews using the signed-in student's saved career goal and skill gaps. It requires no provider key. Separate provider-backed features generate growth plans, analytics explanations, and mock-interview questions/evaluations through a server-side OpenAI-compatible client; these require `AI_API_KEY`, validate responses, and report provider failures honestly.
11. **Faculty cohort service:** faculty dashboards, individual reports, feedback, task assignment, and exports are limited to explicitly assigned students. Assignments are provisioned from a trusted console; startup does not backfill assignments or link demo accounts. The SQLite-to-PostgreSQL migration includes explicit assignment pairs and verifies their relationships and destination schema; it never invents assignments.
12. **Database:** SQLite and PostgreSQL schemas contain `users`, `account_tokens`, `profiles`, `role_skills`, `skills`, `skill_history`, `projects`, `certifications`, `assessments`, `tasks`, `activities`, `ai_messages`, `faculty_feedback`, `faculty_student_assignments`, and `mock_interviews`.

## REST API v1

The read-only endpoints use the signed-in StudentPulse session cookie and return records belonging to that account. They are intended for same-origin app integrations and the in-app API Explorer; they do not issue API tokens or support cross-origin access.

| Endpoint | Returns |
| --- | --- |
| `GET /api/v1/readiness` | Role readiness, skill levels, recommendation summaries, and text-based evidence matches |
| `GET /api/v1/portfolio` | Saved projects and certifications |
| `GET /api/v1/roadmap` | Growth tasks, completion percentage, and weekly activity |
| `GET /api/v1/analytics` | Account-scoped chart aggregates for skills, assessments, activity, and goals |
| `GET /api/v1/openapi.json` | OpenAPI 3.1 schema for the REST endpoints and optional AI routes |

Unauthenticated data requests return JSON `401` responses. The OpenAPI schema is public and contains no student data. The v1 data endpoints are read-only. The Career Advisor chat `POST` route is authenticated, rate-limited, CSRF-protected, and rules-based; it does not require `AI_API_KEY`. Other provider-backed AI `POST` routes require CSRF protection and use the configured provider only when `AI_API_KEY` is set.

### Explicitly out of scope in the current implementation

There is no predictive machine-learning model, automated resume-analysis service, quiz-delivery engine, LMS/course catalog, direct learning-provider API layer, separate administrator role, or Gemini-specific API adapter. Faculty is a supported role, but access to student records requires an explicit faculty-student assignment. Career Advisor conversation history is persisted per user and session; automatic purge is disabled unless an administrator configures a positive retention period and schedules the cleanup command. Students manually record assessment results; the app does not administer or verify tests. The internal diagram marks unimplemented features as future scope rather than active modules.

## High-resolution exports

The diagrams are scalable vector SVGs (1600×900 and 1800×1200 viewBoxes). They can be inserted directly into PowerPoint or a report without raster-resolution loss. The source of truth for editing is the Mermaid files linked above and [`diagrams/internal-architecture.mmd`](diagrams/internal-architecture.mmd).
