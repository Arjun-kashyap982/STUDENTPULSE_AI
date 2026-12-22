# ESE evidence and evaluation

This document separates research framing, automated checks, and external integration evidence. Passing automated tests does not establish placement outcomes, recommendation quality in real use, or production readiness.

## Nine-objective compliance snapshot

| # | SkillWallet objective | Status | Repository evidence and ESE boundary |
| --- | --- | --- | --- |
| 1 | Analyze student success and career-readiness challenges | Partially implemented | NACE/Tomlinson sources and [`services.py`](../studentpulse/services.py) (`career_explorer`, `analyze_readiness`) support general framing. No local needs study or student-success outcome analysis exists; present this as a sourced design rationale, not a measured local finding. |
| 2 | Design an integrated student-readiness solution | Implemented in the application scope | [`routes.py`](../studentpulse/routes.py), [`services.py`](../studentpulse/services.py), [`db.py`](../studentpulse/db.py), and the architecture diagrams connect profiles, skills, portfolio evidence, tasks, assessments, analytics, and faculty workflows. Demonstrate those integrated workflows; external LMS/provider integrations are not included. |
| 3 | Apply Python for student performance analysis | Implemented | [`services.py`](../studentpulse/services.py) (`analyze_readiness`, `analytics_data`, `confidence_calibration`, `retention_monitor`) computes deterministic, account-scoped indicators from saved and manually entered data. Demonstrate the calculations; do not describe them as predictive outcomes. |
| 4 | Apply AI and prompt engineering techniques | Partially implemented | [`routes.py`](../studentpulse/routes.py) (`ai_growth_plan`, `ai_analytics_insights`, `ai_mock_interview_question`, `ai_mock_interview_evaluate`) uses prompts with limited context; [`ai.py`](../studentpulse/ai.py) validates provider responses. Career Advisor is rules-based, not AI-generated. Provider behavior has mocked tests only; do not claim a live provider result. |
| 5 | Develop the StudentPulse AI application | Implemented | Flask routes, Jinja templates, services, database adapters, browser assets, and automated workflow tests form the existing application. Demonstrate using local/test data; this does not establish production readiness. |
| 6 | Integrate evidence-driven skill analysis | Partially implemented | [`services.py`](../studentpulse/services.py) (`evidence_map`, `_mentions_skill`, `evidence_relationship_graph`) relates role skills to student-entered notes, projects, certifications, and assessments. These are text/self-report signals, not independently verified evidence; the role catalog is starter content. |
| 7 | Evaluate AI recommendations and application performance | Partially implemented | The automated suite and results below evaluate functional behavior and failure handling. No user study, recommendation-quality evaluation, employment outcome analysis, or performance benchmark exists; report only the measured test results. |
| 8 | Demonstrate AI-assisted development practices | Partially evidenced | Copilot co-author trailers are listed below. They do not establish prompts, generated lines, or historical human review. Show the verifiable commit metadata and test command, and claim only review activities actually performed. |
| 9 | Validate and deploy the solution | Partially implemented | Automated tests and [`vercel.json`](../vercel.json), [`api/index.py`](../api/index.py), and [`pythonanywhere_wsgi.py`](../pythonanywhere_wsgi.py) provide validation/configuration evidence. No live deployment or remote integration was verified; demonstrate configuration and tests, not a successful deployment. |

## Objective 1 — Student success and career-readiness challenges

Career readiness is broader than a single academic score or a list of technical skills. The National Association of Colleges and Employers (NACE) describes readiness through a framework of eight competencies and lifelong career management. Tomlinson's graduate-capital model is explicitly conceptual: it frames employability and transitions to work through human, social, cultural, identity, and psychosocial resources, rather than skills alone. Together, these sources provide a defensible general rationale for tracking competencies, evidence, and progress as related but distinct signals.

StudentPulse AI reflects part of that framing: students record skills and evidence, projects, certifications, assessments, career goals, and growth-task progress; the app compares self-reported skills with a small role-skill catalog. Career Advisor uses deterministic rules and the saved student context. Separately configured provider-backed features can generate growth plans, analytics explanations, and mock-interview questions/evaluations.

This is not a local needs assessment. The project has no documented student/recruiter survey, interview study, institutional dataset, or placement/retention outcome analysis. The role catalog is starter content, not labor-market research. Student-entered proficiency and assessment scores are not independently verified. The application therefore cannot demonstrate that its recommendations improve employability or student success.

### Sources

1. National Association of Colleges and Employers (NACE), [“What is career readiness?”](https://www.naceweb.org/career-readiness/competencies/career-readiness-defined/). Professional competency framework; used for general framing, not as evidence of local student needs or outcomes.
2. Tomlinson, M. (2017), [“Forms of graduate capital and their relationship to graduate employability,” *Education + Training*, 59(4), 338–352](https://doi.org/10.1108/ET-05-2016-0090). Crossref's publisher-supplied abstract identifies this as a conceptual model covering human, social, cultural, identity, and psychosocial capital; it is not presented here as a measured causal result.
3. Jackson, D. (2014), [“Testing a model of undergraduate competence in employability skills and its implications for stakeholders,” *Journal of Education and Work*, 27(2), 220–242](https://doi.org/10.1080/13639080.2012.718750). Title and publication metadata are traceable through Crossref. The publisher page was unavailable during this audit, so no specific empirical findings from this paper are asserted.

The cited literature is general rather than India- or institution-specific. It motivates a transparent readiness-support tool; it does not establish the prevalence or causes of career-readiness challenges among this project's intended users.

## Objective 7 — Evaluation methodology and observed results

### Method

The reproducible automated check is the repository's `unittest` suite, run with the project's `.venv`. Tests create isolated SQLite databases for application workflows. Assertions cover behavior rather than real-world effectiveness:

- account, profile, skills, projects, certifications, assessment, task, and analytics workflows;
- faculty access boundaries and assignment-dependent reports/actions;
- rules-based Career Advisor behavior, provider-backed feature validation, and sensitive-context minimization;
- mocked provider success, timeout, outage, rate-limit, and invalid-response handling;
- SQLite-to-PostgreSQL assignment migration inspection/copy logic, exact assignment-pair/timestamp comparison, and required destination schema metadata.

The evaluation criteria are whether the tested route returns the expected status/data, persisted records remain account-scoped, authorization rejects unassigned access, generated provider output is validated before persistence, and migration checks reject missing or altered assignment data/schema. These checks do not measure recommendation relevance, fairness, employment impact, user satisfaction, or response-time performance.

### Actual automated results

Command:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Observed result during this review on 2026-12-22: **72 tests run; 69 passed; 0 failed; 3 skipped**.

- Five focused migration unit tests passed using temporary SQLite data and mocked PostgreSQL metadata/cursor responses.
- Six PostgreSQL schema/query-adapter tests passed without a live database.
- Two PostgreSQL application-workflow tests were skipped because `TEST_DATABASE_URL` was not configured.
- The opt-in end-to-end faculty-assignment migration test was skipped because `TEST_MIGRATION_DATABASE_URL` was not configured.

The migration implementation is therefore covered by unit tests, but the actual PostgreSQL transfer, server-enforced constraints, and index behavior have **not** been exercised against a live PostgreSQL instance in this audit.

### Evaluation limitations and next evidence

- No participant-based usability or recommendation evaluation has been conducted; no participant count or user-quality metric is available.
- No benchmark or load test has measured latency, throughput, or resource use.
- No live LLM provider call was made. Provider tests use mocked HTTP responses; they verify client behavior, not answer quality or a provider account's configuration.
- No live Redis service, deployed Vercel/PythonAnywhere application, or SMTP service was tested.
- The PostgreSQL integration tests must only be run against disposable databases. The assignment migration test requires `TEST_MIGRATION_DATABASE_URL` to name a fresh, empty database ending in `_migration_test`; it does not use `DATABASE_URL` from `.env`. The test leaves its schema and role catalog behind, so discard that dedicated database after use.

To strengthen Objective 7, conduct a separately approved, consent-based student/faculty evaluation with a documented protocol, representative participants, predefined usability/relevance criteria, and privacy safeguards. Report measured results and limitations separately from automated test results. Benchmarking and live integration checks should likewise use isolated staging services and record their configuration/version and observed outputs without exposing credentials.

## Integration verification matrix

| Integration | Evidence available | Verification status |
| --- | --- | --- |
| SQLite | Full application suite uses temporary SQLite databases | Exercised by automated tests |
| PostgreSQL schema and query adapter | DDL assertions, SQL translation tests, and mocked migration metadata checks | Unit-tested; no live PostgreSQL database used |
| Faculty-assignment PostgreSQL migration | Copy/verification unit tests; opt-in live test guarded by a dedicated database name | Live migration unverified; test skipped |
| AI provider | OpenAI-compatible client exercised with mocked HTTP responses, including failures | Client behavior tested; no live provider request |
| Redis rate-limit storage | Production configuration validation and application rate-limit tests | No Redis server connection tested |
| Vercel | Deployment entry point/configuration and startup requirements inspected; tests cover selected configuration guards | No live deployment or hosted health check |
| PythonAnywhere | WSGI/deployment instructions inspected | No live deployment tested |
| SMTP | Tests use a capture/stub sender and production requires explicit configuration | No real email sent |

Configuration presence or source-level compatibility is not evidence that a remote integration is operational.

## AI-assisted development evidence

The Git history contains commits with the trailer `Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>`, including:

- `abb6c24` — “Repair demo authentication and add theme controls”
- `3755114` — “Prepare complete project submission”
- `a478685` — “Complete demo readiness and add architecture diagrams”
- `7a190a5`, `6f60e06`, and `7a5f2c9` — Vercel startup, storage, and entry-point changes
- `036e1d1` — PythonAnywhere demo preparation
- `9f6880c` — initial application

These trailers establish that Copilot was credited as a co-author on those commits. Commit subjects identify broad work areas only; they do not prove which lines were AI-generated, the prompts used, or the extent of an individual's contribution. The repository does not include prompt logs or a complete record of human review decisions. The automated suite result above is verifiable test evidence, but it is not proof of historical manual review. Before submission, the developer should personally inspect the final diff and rehearse the workflows they plan to demonstrate, and should describe only review activities they actually performed.
