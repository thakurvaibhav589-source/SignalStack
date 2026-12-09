# Signal Stack - Technical Documentation

**Project:** Company Intelligence & Executive Briefing Engine
**Assignment:** EDXSO AI Engineer Intern
**Status:** Implementation and evidence summary

## 1. Overview and objectives

Signal Stack is a reusable company intelligence workspace. It registers a company, researches public website content, manages company-specific sources, preserves collected evidence, and generates executive briefs from persisted intelligence. Its design emphasizes source traceability, conservative classification, company isolation, and preservation of historical records. It does not generate company facts or interview answers when evidence or user input is absent.

![Signal Stack overview dashboard](screenshots/01_dashboard_overview.png)

## 2. Architecture and technology

The application is a modular FastAPI service that also serves its HTML, CSS, and JavaScript dashboard. The main layers are:

- `app/api/` and `app/schemas/`: REST routes and request/response validation.
- `app/services/`: research, interview, source management, collection, analysis, monitoring, and brief workflows.
- `app/collectors/`: public website and search-provider access with URL, robots, timeout, redirect, and access checks.
- `app/models/` and `app/db/`: SQLAlchemy entities, SQLite sessions, initialization, and additive migrations.
- `app/scheduler/`: process-local APScheduler jobs for weekly monitoring and monthly source audits.
- `app/static/`: responsive browser dashboard.

The stack uses Python, FastAPI, SQLAlchemy, SQLite, HTTPX, Beautiful Soup, Trafilatura, APScheduler, and browser-native HTML/CSS/JavaScript. Brief analysis and ranking use local deterministic rules; paid AI services are not required. The SQLite database defaults to `data/signal_stack.db`.

The stated actual project expenditure is ₹0. See the [Cost Statement](COST_STATEMENT.md) for the cost breakdown and hypothetical future deployment considerations.

## 3. Company registration and research

Company records are registered and managed through `POST /companies`, `GET /companies`, `GET /companies/{company_id}`, and `PATCH /companies/{company_id}`. Duplicate normalized names or website hosts are rejected. Research is started with `POST /companies/{company_id}/research` and gathers a bounded set of relevant public pages.

![Company list and registration](screenshots/02_companies.png)

The collector uses HTTPX for requests, Beautiful Soup for page structure and metadata, and Trafilatura for readable text. It respects robots.txt and validated redirects, applies request limits, and stops on access denials or recognized anti-bot challenges. Profile facts are stored with evidence URLs and excerpts; unsupported fields remain unverified. The application does not bypass access controls.

![Company research results](screenshots/03_company_research.png)

## 4. Intelligence collection, classification, and evidence

Only approved, active sources belonging to the requested company are eligible for intelligence collection. Each stored record retains its company and source IDs, title, original content, evidence URL, discovery timestamp, and a publication date only when explicitly supported by page metadata or content. An unchanged URL/content snapshot is skipped; changed content at the same URL is stored as a new historical snapshot.

Analysis keeps separate dimensions for source category, information type (baseline, development, or unknown), opportunity/threat/neutral classification, verification status, evidence strength, strategic relevance, impact, and urgency. Static company/service information is treated as baseline. A keyword alone does not establish a development; urgency requires a concrete time-bound event or action. Explanations are tied to the collected content. Re-analysis updates analysis fields without replacing evidence or collection history.

Website and provider restrictions can limit coverage. Provider errors are reported rather than represented as successful empty searches. Newly discovered sources remain pending review and inactive until explicitly approved. Credibility is left unset when evidence does not support an assessment.

![Signal Stack source categories](screenshots/05-signal-stack.png)

![Source management](screenshots/06-sources.png)

![Intelligence feed](screenshots/07-intelligence.png)

## 5. Executive intelligence briefs

Briefs are generated locally from persisted intelligence through `POST /companies/{company_id}/briefs/generate`; saved brief history is available through `GET /companies/{company_id}/briefs` and individual retrieval routes. A brief contains an executive summary, customer, competitor, market and internal sections, opportunities, threats/risks, recommended actions, a watch list, and a source appendix. Items retain record/source references, evidence links, and verification status. Baseline and unknown information are not presented as confirmed developments; unsupported recommendations are omitted.

### Persisted company brief examples

The local database contains a latest brief for each demonstration company, generated on **9 December 2026** for the reporting period **2 to 9 December 2026**. The following counts distinguish all stored records from the records reviewed in that brief:

| Company | Stored intelligence records | Records reviewed by latest brief | Brief label breakdown | Supported opportunities/threats |
|---|---:|---:|---|---|
| MeetUniversity | 34 | 28 | 21 baseline, 7 unknown, 0 development-labelled | None reported |
| Zoho | 13 | 13 | 8 baseline, 5 unknown, 0 development-labelled | None reported |
| Tata Motors | 22 | 22 | 9 baseline, 13 unknown, 0 development-labelled | None reported |

MeetUniversity has collected intelligence evidence. The stored Zoho and Tata Motors briefs contain a more limited evidence base and no development-labelled records. None of these briefs supports fabricated opportunity, threat, or customer-signal claims; their absence is reported rather than filled with assumptions. Record totals are database counts, while brief counts are limited to each reporting period.

![Executive briefs](screenshots/09-executive-briefs.png)

## 6. Company representative interview workflow

The interview is a founder/company-representative business-context interview, not candidate recruitment. Company-scoped interview routes create an interview snapshot with ten structured base questions and present one current question at a time. A representative can answer, skip, mark a response confidential, or edit an earlier answer. Follow-up questions can be added based on prior responses. Progress and completion are derived from saved response states, and edits preserve response history. Questions may use stored company context, but answers are never generated automatically.

![Company representative interview](screenshots/04-interview.png)

## 7. Testing and validation

Run the complete test suite from the repository root:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite uses isolated SQLite databases and mocked HTTP responses for deterministic checks of APIs, evidence handling, safety restrictions, deduplication, migrations, interviews, briefs, and scheduler behavior. Mocked tests do not prove that external providers or websites are currently reachable. Consult `docs/OPERATIONS.md` for operational checks and scheduler constraints.

![Monitoring history and scheduler status](screenshots/08-monitoring.png)

## 8. Setup and execution

On Windows PowerShell, from the repository root:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

The application initializes missing SQLite tables and applies additive, idempotent migrations during startup; it does not reset the database. The default database directory is created as needed. Open the dashboard at `http://127.0.0.1:8000/` and Swagger at `http://127.0.0.1:8000/docs`.

The application reads environment variables from the process; it does not automatically load `.env`. Defaults in `app/config.py` support local startup. Use only the settings documented in `.env.example` and `app/config.py`. For Linux/macOS, activate with `source .venv/bin/activate` and run the same pip, Uvicorn, and unittest commands using `python3` to create the virtual environment.

## 9. Limitations and future improvements

External search and website availability are best-effort and subject to provider rate limits, robots rules, publisher terms, and anti-bot restrictions. Customer feedback may not be accessible or sufficiently corroborated; no representative customer signal is claimed without evidence. Current analysis, relevance scoring, and context reassessment are deterministic heuristics, not trained predictions or financial advice. The APScheduler instance is process-local and requires the application process to remain running; multi-worker deployments can run duplicate scheduled jobs unless coordinated externally. Briefs are persisted and available in the API/dashboard, but automatic email or external delivery is not implemented.

Future work could add deployment-level scheduler coordination, configurable retention and operational telemetry, additional permitted source integrations, and human review tools for validating analytical classifications. These are improvements, not claims about current functionality.
