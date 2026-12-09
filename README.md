# SIGNAL STACK

Company Intelligence & Executive Briefing Engine scaffold for the EDXSO AI Engineer Intern assignment.

## Company research

- `POST /companies` registers a company from its name and HTTP(S) website URL.
- `GET /companies/{company_id}` retrieves company details and researched profile fields.
- `PATCH /companies/{company_id}` updates company details.
- `POST /companies/{company_id}/research` researches up to eight relevant public pages by default. Set `max_pages` in the request body to a value from 1 to 10.
- `GET /companies` lists registered companies. Company-specific interview, source, competitor, intelligence, monitoring and brief routes are listed in Swagger.
- `GET /health` reports API health; Swagger UI is available at `/docs`.

Research uses HTTPX, Beautiful Soup, and Trafilatura. It checks `robots.txt`, uses bounded requests and timeouts, follows only validated public redirects, and stops when a site denies access or presents a recognized anti-bot challenge. Facts extracted from explicit website descriptions and labeled sections include their evidence URL and excerpt. Fields without matching evidence are reported as unverified. No AI-generated profile claims are produced.

### Source discovery providers

- OpenAlex and Crossref are used only for market/research candidates. Scholarly papers are not classified as customer reviews or competitor websites just because a search used those terms.
- GDELT is a market-news fallback and is used only when its robots policy can be checked and access is allowed.
- DuckDuckGo remains a fallback; HTTP 202 challenges, access denials, and result-free pages are reported as provider failures.
- RSS feeds are opt-in through `CUSTOMER_RSS_FEEDS`, `COMPETITOR_RSS_FEEDS`, and `MARKET_RSS_FEEDS`. Each setting accepts semicolon-separated feed URLs. Verify that a publisher permits automated feed access before configuring it; feeds still pass URL safety, robots, relevance, and duplicate checks.
- Crossref uses a descriptive `SignalStackResearch/0.1` User-Agent and spaces API calls. Set `CROSSREF_MAILTO` to a real operational contact to identify the client in the User-Agent and Crossref request. HTTP 429 responses are reported and their `Retry-After` delay is honored; the failed query is not retried automatically.
- OpenAlex keyless API access is used with per-process request spacing. A configured free API key is not required by this application.

Provider failures remain visible in the source discovery response. A missing category is not filled with fabricated candidates.

The discovery response separates `raw_provider_results` (normalized rows returned by external providers), `rejected_for_relevance`, `candidates_discovered` (relevant, URL-deduplicated candidates before access checks), `rejected_for_access`, and `new_candidates_saved`. Scholarly works from OpenAlex and Crossref require specific student-market relevance evidence; broad education-abroad titles without an abstract or direct market signal are excluded. Provider/access errors are returned to the caller and logged; a failed query is not reported as a successful empty search.

## Architecture and workflow notes

- [Architecture](docs/ARCHITECTURE.md) describes the application layers, data model, evidence and migrations.
- [Collection, analysis and source discovery](docs/INTELLIGENCE.md) documents crawler restrictions, source status, record snapshots, analysis dimensions and brief behavior.
- [Operations and scheduling](docs/OPERATIONS.md) documents setup, job timing, reliability, tests, limits and technology costs.

## Database safety

Startup creates missing tables and applies additive, idempotent schema migrations. It does not reset the database. Migration `0010_competitor_context_quality` adds evidence-backed competitor profiles and history, context reassessment history, source-type/access metadata, and intelligence novelty/ranking fields. It also labels only legacy facts that can be categorized from their existing metadata. Existing company, interview, source, intelligence, monitoring, health and brief records remain in place.

Company registration rejects a duplicate normalized company name or website host with HTTP 409. A research profile fact is only current when its field-specific evidence supports it. Re-crawls preserve historical evidence, and a page that was not revisited does not by itself invalidate a previously supported fact.

Competitor profiles are company-scoped at `/companies/{company_id}/competitors`. They reference existing sources and carry field-level evidence. New or bootstrapped profiles remain `needs_review`; unsupported fields remain empty/unverified. Source category and source type are separate dimensions. Sources added through discovery remain pending review and inactive until a person approves them.

Company-context edits append an assessment available from `/companies/{company_id}/context/assessments`; `POST /companies/{company_id}/context/reassess` requests a new review. These reports flag possible source/profile relevance changes and suggest research query terms. They do not add sources or change source statuses. Intelligence records retain baseline/development/unknown and novelty information separately from classification. Executive briefs rank persisted signals using explainable stored dimensions and keep evidence references; missing inputs are not filled with synthetic values.

## Technology

- Python, FastAPI, SQLAlchemy, and SQLite
- Configuration is environment-backed and defined in `app/config.py`.

## Run the application

Install dependencies with `pip install -r requirements.txt`, then run `uvicorn main:app --reload` from the project root. The SQLite database is stored in `data/signal_stack.db`; tables are initialized during application startup.

## Weekly intelligence monitoring

The application starts one in-process APScheduler instance with the FastAPI lifespan. Weekly intelligence collection checks approved and active sources for every registered company, defaulting to **Monday at 06:00 UTC**. Startup only registers jobs; it does not immediately run a collection or audit. Each company is handled independently, and collection outcomes are recorded in monitoring history with `run_type="weekly"`.

The monthly source health and portfolio audit defaults to the **first day of each month at 06:30 UTC**. It checks HTTP availability, robots permission, redirects and access restrictions without extracting or storing page content, then saves an append-only portfolio report covering duplicates, inactive sources, health, category gaps, new sources and lexical relevance review flags. Recommendations are for human review; the audit does not approve, reject, deactivate or delete sources.

Configure weekly scheduling with `WEEKLY_MONITORING_DAY` (`mon` through `sun`), `WEEKLY_MONITORING_HOUR` (0–23), `WEEKLY_MONITORING_MINUTE` (0–59), and `WEEKLY_MONITORING_TIMEZONE`. Configure monthly audit scheduling with `MONTHLY_SOURCE_AUDIT_DAY` (1–31), `MONTHLY_SOURCE_AUDIT_HOUR` (0–23), `MONTHLY_SOURCE_AUDIT_MINUTE` (0–59), and `MONTHLY_SOURCE_AUDIT_TIMEZONE`. Both timezone values use IANA names such as `UTC` or `Asia/Kolkata`. The read-only `GET /monitoring/scheduler/status` endpoint reports both jobs and their next run times. With multiple Uvicorn worker processes, each process has its own in-process scheduler; run one worker when single audit/collection runs are required.

`GET /companies/{company_id}/sources/health` returns the latest health state for approved, active sources. `GET /companies/{company_id}/sources/health/history` returns append-only audit history, including past outcomes for sources that are no longer active. `GET /companies/{company_id}/sources/portfolio-audits` returns the saved monthly portfolio reports and their review recommendations.

To manually audit one company from the project root, run `python -m scripts.audit_source_health COMPANY_ID`. The command uses the configured database, commits only source-health audit results, and prints a per-source status summary.

## Configuration

Copy `.env.example` to `.env` and set values as needed. The current scaffold reads environment variables directly; a dotenv loader is not included.

## Validation

Run the complete Python suite with `python -m unittest discover -s tests -v`. Tests use isolated SQLite databases and mocked HTTP responses for deterministic provider, scheduler and access-control cases. The deployment's current live data counts and provider restrictions should be reported separately from these mocked tests; passing unit tests do not imply that an external provider is currently available.
#   S i g n a l S t a c k  
 