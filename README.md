# SIGNAL STACK

Company Intelligence & Executive Briefing Engine for the EDXSO AI Engineer Intern assignment. Signal Stack is a modular FastAPI application with a browser dashboard, SQLite persistence, public-source research and monitoring, and evidence-linked executive briefs.

## Project Demo Video

[Watch the complete application walkthrough](https://drive.google.com/file/d/1_rDGM16ymut85FxiKQ3RRtM8P5WY38ul/view?usp=drive_link)

The video contains a complete walkthrough of the application.

## Quick start on Windows

Run these commands in PowerShell from the folder where you want the project:

### Prerequisites

- Git
- Python and `pip` (the project uses `python` in its commands)
- PowerShell

Confirm Python and Git are available:

```powershell
python --version
git --version
```

### Clone the repository

```powershell
git clone https://github.com/thakurvaibh589-source/SignalStack.git
cd SignalStack
```

### Create and activate a virtual environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, allow scripts for this PowerShell process only, then activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

### Install project requirements

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

The dependencies are listed in `requirements.txt`; no separate database server is required.

### Configure the environment

Copy the provided template:

```powershell
Copy-Item .env.example .env
```

Review `.env.example` for the supported settings, including the SQLite `DATABASE_URL`, optional RSS feed URLs, and weekly/monthly schedule settings. The application reads settings from process environment variables; it does **not** load `.env` automatically because a dotenv loader is not installed. Defaults in `app/config.py` work for a local run. To override a setting in the current PowerShell session, set it before starting the server, for example:

```powershell
$env:WEEKLY_MONITORING_TIMEZONE = "UTC"
```

Use only variables listed in `.env.example` and `app/config.py`. Do not commit secrets or private feed credentials.

### Start FastAPI

From the project root with the virtual environment active:

```powershell
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

At startup, FastAPI initializes the SQLite database at `data/signal_stack.db` by default. It creates missing tables and applies additive, idempotent migrations; it does not reset existing data. The database directory is created when needed.

Open these local URLs in a browser:

- Dashboard: <http://127.0.0.1:8000/>
- Swagger API documentation: <http://127.0.0.1:8000/docs>
- ReDoc API documentation: <http://127.0.0.1:8000/redoc>
- Health check: <http://127.0.0.1:8000/health>

Stop the server with `Ctrl+C` in the PowerShell window.

### Run the test suite

From the project root:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite uses isolated SQLite databases and mocked HTTP responses for deterministic tests. Passing tests do not guarantee that an external website or public provider is currently reachable.

## Linux and macOS

Install Git and Python with `pip`, then run the following from a terminal:

```bash
git clone https://github.com/thakurvaibh589-source/SignalStack.git
cd SignalStack
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

As on Windows, `.env` is a configuration reference and is not loaded automatically. Defaults are available; set any desired supported environment variable in the shell before starting Uvicorn. The SQLite database is initialized on application startup. Visit <http://127.0.0.1:8000/> or <http://127.0.0.1:8000/docs>.

Run tests on Linux/macOS with:

```bash
python -m unittest discover -s tests -v
```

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
- [Operations and scheduling](docs/OPERATIONS.md) documents job timing, reliability, tests, limits and technology costs.
- [Cost statement](docs/COST_STATEMENT.md) summarizes actual project expenditure and distinguishes it from hypothetical future production costs.

### Database safety

Startup creates missing tables and applies additive, idempotent schema migrations. It does not reset the database. Migration `0010_competitor_context_quality` adds evidence-backed competitor profiles and history, context reassessment history, source-type/access metadata, and intelligence novelty/ranking fields. It also labels only legacy facts that can be categorized from their existing metadata. Existing company, interview, source, intelligence, monitoring, health and brief records remain in place.

Company registration rejects a duplicate normalized company name or website host with HTTP 409. A research profile fact is only current when its field-specific evidence supports it. Re-crawls preserve historical evidence, and a page that was not revisited does not by itself invalidate a previously supported fact.

Competitor profiles are company-scoped at `/companies/{company_id}/competitors`. They reference existing sources and carry field-level evidence. New or bootstrapped profiles remain `needs_review`; unsupported fields remain empty/unverified. Source category and source type are separate dimensions. Sources added through discovery remain pending review and inactive until a person approves them.

Company-context edits append an assessment available from `/companies/{company_id}/context/assessments`; `POST /companies/{company_id}/context/reassess` requests a new review. These reports flag possible source/profile relevance changes and suggest research query terms. They do not add sources or change source statuses. Intelligence records retain baseline/development/unknown and novelty information separately from classification. Executive briefs rank persisted signals using explainable stored dimensions and keep evidence references; missing inputs are not filled with synthetic values.

## Weekly intelligence monitoring

The application starts one in-process APScheduler instance with the FastAPI lifespan. Weekly intelligence collection checks approved and active sources for every registered company, defaulting to **Monday at 06:00 UTC**. Startup only registers jobs; it does not immediately run a collection or audit. Each company is handled independently, and collection outcomes are recorded in monitoring history with `run_type="weekly"`.

Configure weekly scheduling with `WEEKLY_MONITORING_DAY` (`mon` through `sun`), `WEEKLY_MONITORING_HOUR` (0–23), `WEEKLY_MONITORING_MINUTE` (0–59), and `WEEKLY_MONITORING_TIMEZONE`. Configure monthly audit scheduling with `MONTHLY_SOURCE_AUDIT_DAY` (1–31), `MONTHLY_SOURCE_AUDIT_HOUR` (0–23), `MONTHLY_SOURCE_AUDIT_MINUTE` (0–59), and `MONTHLY_SOURCE_AUDIT_TIMEZONE`. Both timezone values use IANA names such as `UTC` or `Asia/Kolkata`. The read-only `GET /monitoring/scheduler/status` endpoint reports both jobs and their next run times. With multiple Uvicorn worker processes, each process has its own in-process scheduler; run one worker when single audit/collection runs are required.

The monthly source health and portfolio audit defaults to the **first day of each month at 06:30 UTC**. It checks HTTP availability, robots permission, redirects and access restrictions without extracting or storing page content, then saves an append-only portfolio report covering duplicates, inactive sources, health, category gaps, new sources and lexical relevance review flags. Recommendations are for human review; the audit does not approve, reject, deactivate or delete sources.

`GET /companies/{company_id}/sources/health` returns the latest health state for approved, active sources. `GET /companies/{company_id}/sources/health/history` returns append-only audit history, including past outcomes for sources that are no longer active. `GET /companies/{company_id}/sources/portfolio-audits` returns the saved monthly portfolio reports and their review recommendations.

To manually audit one company from the project root, run `python -m scripts.audit_source_health COMPANY_ID`. The command uses the configured database, commits only source-health audit results, and prints a per-source status summary.

## Technology and cost

- Python, FastAPI, SQLAlchemy, SQLite, HTTPX, Beautiful Soup, Trafilatura, APScheduler, and browser-native HTML/CSS/JavaScript.
- Configuration is environment-backed and defined in `app/config.py`.
- Signal Stack itself uses free/open-source libraries, local SQLite and local rules-based analysis. There are no paid APIs or paid AI services. Public providers may limit or block automated requests; the application surfaces those restrictions and does not bypass them.

## Validation and limitations

Run the complete Python suite with `python -m unittest discover -s tests -v`. Tests use isolated SQLite databases and mocked HTTP responses for deterministic provider, scheduler and access-control cases. Live provider and website reachability can change and should be reported separately from test results.

The scheduler runs in the application process and requires the server to remain running at the scheduled time. The application does not currently email or otherwise deliver briefs automatically; briefs are saved and available in the dashboard/API. See [Operations and scheduling](docs/OPERATIONS.md) for further details.
