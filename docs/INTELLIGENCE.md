# Source discovery, collection and analysis

## Source discovery and approval

External discovery is best-effort. The current implementation uses public provider interfaces including DuckDuckGo HTML search, OpenAlex, Crossref, GDELT and explicitly configured RSS feeds. Provider results must include relevance evidence in their visible titles/snippets or scholarly metadata. A search failure, HTTP 202 verification challenge, 403/429 response, robots failure or timeout is reported and logged; it is not converted into an empty successful search.

The internal company-site crawler is separate from external search. Candidate URLs are normalized and deduplicated within a company. New records are `pending_review` and inactive. A reviewer must use the source lifecycle endpoint to approve or reject them. The system does not infer credibility from a domain and leaves credibility unset when evidence is not sufficient.

Before approval, public availability and robots permission can be checked with the existing safe health probe. Health checks use validated public URLs, bounded redirects and fail-closed robots handling. An HTTP denial or anti-bot challenge is not bypassed. Such a candidate remains pending or is rejected after human review; it is not collected.

## Website collection

`app/collectors/website.py` is shared by company research, source discovery, health checks and intelligence collection. It validates public IP targets, checks `robots.txt`, validates redirect destinations, applies request timeouts and size limits, rejects HTTP access denials and recognized human/anti-bot challenges, and extracts readable text with Trafilatura. Beautiful Soup parses page metadata, links and sections. Character-set declarations are used to avoid corrupting evidence text.

Collection selects sources with `status=approved` and `is_active=true` for the requested company. It stores title, full extracted text, evidence URL, source category, discovered time and a publication date only when supported by explicit metadata or content. No page content is written by the health-only audit.

Duplicate detection combines normalized evidence URLs and normalized content. An unchanged snapshot is skipped. Changed content at the same URL creates a new record, preserving the older snapshot. Failed or incomplete page fetches do not create a record.

## Analysis and ranking

Analysis is local and explainable. It separates:

- source category (customers, competitors, market, internal),
- information type (baseline, development, unknown),
- classification (opportunity, threat, neutral, unknown),
- source credibility,
- evidence strength,
- strategic relevance (0–100),
- business impact,
- urgency,
- verification status.

Static company descriptions, service pages and destination guidance are baseline information. A keyword by itself does not establish an event. Opportunity or threat classification requires an explicit development signal with evidence; urgency requires a concrete time-bound event, effective date or immediate action. Insufficient evidence remains unknown/unclassified. Analysis updates analysis fields only and does not rewrite collected evidence or verification status.

The scoring and classification rules are deterministic heuristics, not a trained model or a calibrated financial prediction. Explanations identify the phrases and company context that triggered the result. Scores should be treated as triage aids and reviewed by a human.

Each record also carries a novelty label (`general_company_information`, `new_development`, `updated_development`, `duplicate_evidence`, `historical_development`, or `unknown`), an event summary when the content supports one, a business-area match against verified company context, publication-date recency, and a conditional recommended action for verified opportunities/threats. Recency is not inferred from discovery time when publication time is unavailable. Similar records and changed URL snapshots remain preserved; the labels help review but do not delete or merge evidence.

## Competitor profiles and source coverage

`GET/POST /companies/{company_id}/competitors` and its item `GET/PATCH` endpoints maintain company-scoped competitor/substitute profiles. A profile links to its originating source when possible, records relationship type and relevance reason, and stores field-level evidence excerpts. Profile history is append-only. Profiles generated from existing competitor sources remain in `needs_review`; a saved source is not automatically an approved profile or a verified competitor fact.

Sources have independent category and type fields. Types distinguish public discussions, review platforms, company-published testimonials/case studies, official competitor/company sites, regulatory sources, industry publications, research publications and unspecified sources. Access metadata is only confirmed after an allowed safe fetch or a recorded successful health check. Customer coverage is a gap when no customer-feedback source is approved and active; scholarly research is not treated as customer feedback.

`PATCH /companies/{company_id}` appends a company-context assessment when business context changes. `POST /companies/{company_id}/context/reassess` adds a manual assessment, and `GET /companies/{company_id}/context/assessments` retrieves history. The overlap rules are intentionally heuristic and return review suggestions, not an automated source approval or removal decision.

## Executive briefs

Briefs are generated locally from stored intelligence records. Their ranked signal list weighs the independent available dimensions: strategic relevance, business impact, urgency, publication-date recency, novelty and source credibility. Missing dimensions are omitted from the normalization instead of guessed. They keep baseline/profile information out of opportunity and threat claims, exclude unsupported classifications from those sections, and cite record ID, source ID, evidence URL and verification state. Source appendices include source type and latest health/access metadata where available. Actions reference specific records. When the reporting period contains no supported developments, the brief says so and does not invent actions or company priorities. Brief history is append-only.

Customer-facing claims require care: an unverified forum/review post is an unverified signal, not a confirmed fact or representative sample. If safe public access to customer feedback is unavailable, the category remains an explicit source-coverage gap rather than being filled with synthetic data.
