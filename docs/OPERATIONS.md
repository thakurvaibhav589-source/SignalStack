# Operations, scheduling and reliability

## Setup

From the repository root, use the virtual environment or another Python environment compatible with `requirements.txt`:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn main:app --reload
```

The default SQLite file is `data/signal_stack.db`. FastAPI initializes missing schema at startup and applies additive, idempotent migrations. Back up the database file before moving the project or changing database configuration.

Migration `0010_competitor_context_quality` adds competitor profile/history and company context-assessment tables plus source-type/access and intelligence novelty/ranking columns. It is additive and idempotent. For manual schema work, create a file-level or SQLite online backup first, then start the application once; startup applies missing schema. Do not remove the database or migration marker to force a rerun.

## Weekly intelligence workflow

The FastAPI lifespan starts one APScheduler instance per process. The weekly job ID is `weekly-intelligence-monitoring`; its default is Monday at 06:00 UTC. For each registered company, the job collects from approved/active sources, records monitoring outcomes, analyzes stored records and saves a brief. Company failures are isolated and logged. Collection history commits before analysis/brief generation, so a later-stage error does not discard collected evidence.

Configure the weekly time with `WEEKLY_MONITORING_DAY`, `WEEKLY_MONITORING_HOUR`, `WEEKLY_MONITORING_MINUTE` and `WEEKLY_MONITORING_TIMEZONE`. Timezone values are IANA names, such as `UTC` or `Asia/Kolkata`.

## Monthly source audit

The monthly job ID is `monthly-source-health-audit`; by default it runs on the first day of the month at 06:30 UTC. It checks approved/active sources for HTTP availability, redirects, robots permission, timeouts, denials and challenges. It stores append-only per-source outcomes and consecutive failure counts without extracting page content.

The same monthly job saves a source portfolio report. It records duplicates, pending/inactive sources, health outcomes, new source candidates, category gaps and review recommendations. Relevance changes are identified with a simple lexical-overlap heuristic, not semantic inference. The audit never approves, rejects, deactivates or deletes a source. Scheduled failures are logged and failed portfolio runs are persisted where the database is available.

Configure the monthly day/time with `MONTHLY_SOURCE_AUDIT_DAY`, `MONTHLY_SOURCE_AUDIT_HOUR`, `MONTHLY_SOURCE_AUDIT_MINUTE` and `MONTHLY_SOURCE_AUDIT_TIMEZONE`. `GET /monitoring/scheduler/status` reports both jobs and their next run times. `GET /companies/{company_id}/sources/portfolio-audits` returns saved reports. The dashboard Monitoring section displays recent portfolio findings and failures.

The scheduler is process-local. Run one Uvicorn worker when exactly one scheduled run is required. Startup registers jobs but does not immediately collect, audit, analyze or generate a brief. Scheduled execution was exercised by automated tests with isolated databases and mocked network calls; production execution still depends on the server remaining running at the scheduled time.

## Manual operations

- Manual source-health audit: `POST /companies/{company_id}/sources/health/audit`.
- One-company health CLI: `python -m scripts.audit_source_health COMPANY_ID`.
- Manual company collection, analysis and brief generation are available through their existing company-scoped API routes.
- Swagger reference: `http://127.0.0.1:8000/docs`.

No manual action is required to generate founder answers. New company interviews remain unanswered until a real company representative supplies responses.

## Competitor and context workflows

- Competitor profiles: `/companies/{company_id}/competitors` (`GET`, `POST`) and `/companies/{company_id}/competitors/{profile_id}` (`GET`, `PATCH`). Include evidence for factual fields; new profiles remain in review.
- Context assessment history: `GET /companies/{company_id}/context/assessments`; request a new review with `POST /companies/{company_id}/context/reassess`. Company profile edits also append an assessment when relevant context fields change.
- Source `source_type` describes evidence kind; it does not replace source category or lifecycle state. Only approved/active sources are collected. Customer feedback is not inferred from scholarly or company-authored material.

Context-impact review uses lexical overlap to recommend human review; it is not semantic relevance scoring. Intelligence novelty and brief ranking use explainable deterministic rules. Review evidence excerpts and source access history before relying on a score.

## Tests and cost

Run the full suite from the repository root:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

Automated tests use in-memory SQLite and mocked HTTP to verify errors, safety decisions and scheduler execution. They do not prove that a third-party source will remain reachable. Live provider and website checks must be reported separately.

Signal Stack itself uses free/open-source Python libraries, local SQLite and local rules-based analysis. There are no paid APIs or paid AI services. Public providers may limit or block automated requests; the application surfaces those restrictions and does not bypass them. The application does not currently email or otherwise deliver briefs automatically; briefs are saved and available in the dashboard/API.
