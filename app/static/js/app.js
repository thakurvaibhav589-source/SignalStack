"use strict";

const labels = {
  overview: "Overview", companies: "Companies", research: "Company Research",
  interview: "Interview", signals: "Signal Stack", sources: "Sources",
  intelligence: "Intelligence", monitoring: "Monitoring",
  briefs: "Executive Briefs", settings: "Settings"
};
function readSavedCompany() {
  try { return window.localStorage.getItem("signal-stack-company") || ""; }
  catch (_) { return ""; }
}
function saveCompany(companyId) {
  try {
    if (companyId) window.localStorage.setItem("signal-stack-company", String(companyId));
    else window.localStorage.removeItem("signal-stack-company");
  } catch (_) { /* Storage can be unavailable in private or embedded browsers. */ }
}
const state = {
  view: "overview", companies: [], companyId: readSavedCompany(), companyLoadError: null,
  company: null, discovery: null, monitoringDetail: null, selectedBrief: null,
  interviewId: null, interviewError: null, interviewCreating: false, interviewSetup: null, editingResponse: null, editingSourceId: null,
  editingCompetitorId: null,
  researchResult: null, intelligenceOffset: 0, intelligenceSearch: "", monitoringOffset: 0,
  sourceHealthHistory: [], renderToken: 0,
  filters: { category: "", classification: "", verification_status: "", information_type: "", urgency_level: "", minimum_relevance: "", discovered_after: "", discovered_before: "", sort_by: "discovered_at", sort_order: "desc" }
};
const root = document.getElementById("app-view");
const companySelect = document.getElementById("company-select");

function esc(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
  });
}
function safeUrl(value) {
  try {
    const url = new URL(value, location.origin);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : "";
  } catch (_) { return ""; }
}
function date(value, withTime) {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, withTime
    ? { dateStyle: "medium", timeStyle: "short" }
    : { dateStyle: "medium" }).format(d);
}
function ago(value) {
  if (!value) return "—";
  const hours = Math.floor((Date.now() - new Date(value).getTime()) / 3600000);
  if (!Number.isFinite(hours)) return "—";
  if (hours < 1) return "Just now";
  if (hours < 24) return hours + "h ago";
  if (hours < 168) return Math.floor(hours / 24) + "d ago";
  return date(value);
}
function tone(value) {
  const v = String(value || "").toLowerCase().replaceAll("_", " ");
  if (["approved", "available", "completed", "verified", "opportunity"].includes(v)) return "green";
  if (["pending review", "partial", "neutral", "unknown", "unverified", "running"].includes(v)) return "amber";
  if (["rejected", "failed", "blocked", "threat", "challenge", "unavailable", "error"].includes(v)) return "red";
  return "muted";
}
const readableValues = {
  unknown: "Not assessed", unspecified: "Not specified", baseline: "Company background",
  general_company_information: "Company background", development: "Development",
  new_development: "New development", updated_development: "Updated information",
  historical_development: "Historical development", duplicate_evidence: "Duplicate evidence",
  competitor_official_website: "Competitor website", official_company_website: "Company website",
  company_published_testimonial: "Company testimonial", customer_case_study: "Customer case study",
  independent_customer_feedback: "Customer feedback", public_discussion: "Public discussion",
  review_platform: "Review platform", regulatory_source: "Regulatory source",
  industry_publication: "Industry publication", research_publication: "Research publication",
  pending_review: "Pending review", needs_review: "Needs review", in_progress: "In progress",
  monthly_audit: "Monthly audit", weekly: "Weekly collection", manual: "Manual run",
  public_access_confirmed: "Public access checked",
  not_checked: "Not checked", partial: "Partial", approved: "Approved", rejected: "Rejected",
  verified: "Verified", unverified: "Unverified", opportunity: "Opportunity", threat: "Threat",
  neutral: "Neutral", sufficient: "Sufficient evidence", insufficient: "Limited evidence"
};
function humanize(value) {
  if (value == null || value === "") return "";
  const key = String(value).toLowerCase();
  return readableValues[key] || key.replaceAll("_", " ").replace(/\b\w/g, function (letter) { return letter.toUpperCase(); });
}
function badge(value, color, hideUnknown) {
  if (value == null || value === "") return "";
  const key = String(value).toLowerCase();
  if (hideUnknown && ["unknown", "unspecified", "not_checked"].includes(key)) return "";
  return '<span class="badge badge-' + (color || tone(value)) + '">' + esc(humanize(value)) + "</span>";
}
function formatSchedule(schedule, monthly) {
  if (!schedule) return "Not scheduled";
  const days = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
  const hour = Number(schedule.hour), minute = Number(schedule.minute);
  const clock = new Date(Date.UTC(2024, 0, 1, hour, minute)).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: "UTC" });
  const zone = schedule.timezone || "UTC";
  return (monthly ? "Day " + schedule.day + " of each month" : "Every " + (days[String(schedule.day).slice(0, 3).toLowerCase()] || humanize(schedule.day))) + " at " + clock + " " + zone;
}
function scheduledDate(value, timezone) {
  if (!value) return "Not scheduled";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not scheduled";
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric", month: "short", day: "numeric", weekday: "short",
    hour: "numeric", minute: "2-digit", timeZone: timezone || "UTC", timeZoneName: "short"
  }).format(parsed);
}
function applyIntelligenceSearch() {
  const input = document.getElementById("intel-search-input");
  const query = input ? input.value.trim().toLowerCase() : "";
  state.intelligenceSearch = query;
  document.querySelectorAll("[data-intel-search]").forEach(function (card) {
    card.classList.toggle("hidden", Boolean(query) && !card.dataset.intelSearch.includes(query));
  });
}
function toast(message, error) {
  const node = document.createElement("div");
  node.className = "toast" + (error ? " error" : "");
  node.textContent = message;
  document.getElementById("toast-region").appendChild(node);
  setTimeout(function () { node.remove(); }, 4300);
}
async function api(path, options) {
  options = options || {};
  const init = { method: options.method || "GET", headers: { Accept: "application/json" } };
  const controller = new AbortController();
  const timeoutMs = options.timeoutMs || (init.method === "GET" ? 12000 : 30000);
  const timeout = setTimeout(function () { controller.abort(); }, timeoutMs);
  init.signal = controller.signal;
  if (options.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  try {
    const response = await fetch(path, init);
    const text = await response.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); }
      catch (_) {
        if (response.ok) throw new Error("The API returned a non-JSON response for " + path + ".");
        data = text;
      }
    }
    if (!response.ok) {
      const detail = data && typeof data === "object" ? data.detail : data;
      const message = typeof detail === "string" ? detail : Array.isArray(detail)
        ? detail.map(function (item) { return item.msg || JSON.stringify(item); }).join("; ")
        : "Request failed (" + response.status + ").";
      throw new Error(message);
    }
    return data;
  } catch (error) {
    if (error.name === "AbortError") {
      throw new Error("The request to " + path + " timed out after " + Math.round(timeoutMs / 1000) + " seconds.");
    }
    if (error instanceof TypeError) {
      throw new Error("Could not reach the Signal Stack API for " + path + ". Check that the backend is running.");
    }
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}
function cpath(suffix) {
  return state.companyId ? "/companies/" + encodeURIComponent(state.companyId) + (suffix || "") : "";
}
function panel(title, description, body, link) {
  return '<section class="panel"><div class="panel-header"><div><h2 class="panel-title">' + esc(title) + '</h2>' +
    (description ? '<p class="panel-description">' + esc(description) + "</p>" : "") +
    '</div>' + (link || "") + '</div><div class="panel-body">' + body + "</div></section>";
}
function heading(title, subtitle, actions) {
  return '<div class="page-heading"><div><div class="eyebrow">' + esc(labels[state.view]) + '</div><h1>' + esc(title) +
    '</h1><p class="page-subtitle">' + esc(subtitle) + '</p></div>' +
    (actions ? '<div class="heading-actions">' + actions + "</div>" : "") + "</div>";
}
function empty(title, description, action) {
  return '<div class="empty-state"><div class="empty-icon">⌁</div><strong>' + esc(title) +
    '</strong><p>' + esc(description) + "</p>" + (action || "") + "</div>";
}
function emptyCompany() {
  return panel("No company selected", "Register a company or select one from the top bar.",
    empty("Start with a company", "All research and monitoring remains scoped to a registered company.",
      '<button class="button button-primary" data-view="companies">Open companies</button>'));
}
function button(action, text, kind, extra) {
  return '<button class="button button-' + (kind || "secondary") + '" data-action="' + esc(action) + '" ' + (extra || "") + '>' + text + "</button>";
}
function setSystem(healthy) {
  const el = document.getElementById("system-indicator");
  el.classList.toggle("online", healthy);
  el.classList.toggle("offline", !healthy);
  el.innerHTML = '<span class="status-dot"></span><span>' + (healthy ? "Systems operational" : "API unavailable") + "</span>";
}
async function refreshSystem() {
  try { const data = await api("/health"); setSystem(data.status === "healthy"); }
  catch (_) { setSystem(false); }
}
function populateCompanies() {
  companySelect.innerHTML = '<option value="">Select company</option>' +
    state.companies.map(function (c) { return '<option value="' + c.id + '">' + esc(c.name) + "</option>"; }).join("");
  companySelect.value = state.companyId;
}
async function bootstrap() {
  refreshSystem();
  await render();
  try {
    const companies = await api("/companies?limit=200&offset=0");
    if (!Array.isArray(companies)) throw new Error("The company list response was not a JSON array.");
    state.companies = companies;
    state.companyLoadError = null;
    if (!state.companies.some(function (c) { return String(c.id) === String(state.companyId); })) {
      state.companyId = state.companies[0] ? String(state.companies[0].id) : "";
    }
    saveCompany(state.companyId);
    populateCompanies();
    await render();
  } catch (error) {
    state.companyLoadError = error.message;
    state.companies = [];
    populateCompanies();
    if (state.view === "companies" || (!state.companyId && state.view === "overview")) await render();
    toast("Could not load companies: " + error.message, true);
    setSystem(false);
  }
}
function navigate(view) {
  if (!labels[view]) return;
  state.view = view;
  document.querySelectorAll(".nav-link[data-view]").forEach(function (el) {
    el.classList.toggle("active", el.dataset.view === view);
  });
  document.getElementById("current-view-label").textContent = labels[view];
  closeMenu();
  render();
}
async function companyDetail() {
  if (!state.companyId) return null;
  const requestedId = state.companyId;
  const company = await api("/companies/" + encodeURIComponent(requestedId));
  if (requestedId === state.companyId) state.company = company;
  return company;
}
async function render() {
  const renderToken = ++state.renderToken;
  root.dataset.dashboardView = state.view;
  root.innerHTML = '<div class="loading-state"><span class="spinner"></span><span>Loading ' + esc(labels[state.view].toLowerCase()) + "…</span></div>";
  try {
    if (state.view === "overview") return await overview();
    if (state.view === "companies") return await companiesPage();
    if (state.view === "research") return await researchPage();
    if (state.view === "interview") return await interviewPage();
    if (state.view === "signals") return await signalsPage();
    if (state.view === "sources") return await sourcesPage();
    if (state.view === "intelligence") return await intelligencePage();
    if (state.view === "monitoring") return await monitoringPage();
    if (state.view === "briefs") return await briefsPage();
    return await settingsPage();
  } catch (error) {
    if (renderToken === state.renderToken) root.innerHTML = heading("Unable to load this view", error.message, button("retry", "Retry", "secondary"));
  }
}

async function overview() {
  const renderToken = state.renderToken, companyId = state.companyId;
  if (!companyId) {
    root.innerHTML = heading("Executive Overview", "A concise view of company signals, source health, and executive reporting.") +
      (state.companyLoadError ? '<div class="notice warning">Company list unavailable: ' + esc(state.companyLoadError) +
        ' <button class="text-link" data-action="retry">Retry</button></div>' : "") + emptyCompany();
    return;
  }
  const company = await companyDetail();
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  const request = function (path) {
    return api("/companies/" + encodeURIComponent(companyId) + path).then(
      function (data) { return { data: data, error: null }; },
      function (error) { return { data: null, error: error.message }; }
    );
  };
  const results = await Promise.all([
    request("/sources"),
    request("/intelligence/records?limit=200&offset=0"),
    request("/briefs"),
    request("/monitoring/runs?limit=5&offset=0"),
    request("/sources/health")
  ]);
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  const sources = results[0].data || [];
  const records = results[1].data || [];
  const briefs = results[2].data || [];
  const runs = results[3].data || [];
  const health = results[4].data || [];
  let latestBrief = null, latestBriefError = null;
  if (!results[2].error && briefs.length) {
    try { latestBrief = await api("/companies/" + encodeURIComponent(companyId) + "/briefs/" + briefs[0].id); }
    catch (error) { latestBriefError = error.message; }
    if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  }

  const approved = sources.filter(function (source) { return source.status === "approved" && source.is_active; }).length;
  const audited = health.filter(function (source) { return Boolean(source.audited_at); });
  const available = audited.filter(function (source) { return source.availability_status === "available"; }).length;
  const attention = audited.length - available;
  const notChecked = health.length - audited.length;
  const healthPercent = audited.length ? Math.round(available * 100 / audited.length) : null;
  const sourceNames = new Map(sources.map(function (source) { return [String(source.id), source.name]; }));
  const latestRun = runs[0];
  const reportingContext = latestRun
    ? "Latest monitoring run: " + date(latestRun.completed_at || latestRun.started_at, true)
    : "No monitoring run recorded";

  const kpis = [
    { label: "Total sources", value: results[0].error ? "Unavailable" : sources.length, note: "Company source portfolio", icon: "sources", error: results[0].error },
    { label: "Approved and active", value: results[0].error ? "Unavailable" : approved, note: "Eligible for monitoring", icon: "approved", error: results[0].error },
    { label: "Intelligence records", value: results[1].error ? "Unavailable" : records.length, note: records.length >= 200 ? "Maximum page loaded" : "Persisted evidence records", icon: "intelligence", error: results[1].error },
    { label: "Executive briefs", value: results[2].error ? "Unavailable" : briefs.length, note: "Saved company briefings", icon: "briefs", error: results[2].error }
  ];
  const kpiIcons = {
    sources: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M6.5 12.5 5 14a3 3 0 0 1-4-4l3-3a3 3 0 0 1 4 0M13.5 7.5 15 6a3 3 0 0 1 4 4l-3 3a3 3 0 0 1-4 0M6 13l8-8"/></svg>',
    approved: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.5"/><path d="m6.5 10 2.3 2.3 4.8-5"/></svg>',
    intelligence: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M2 10h3l2-5 3 10 3-7 2 3h3"/></svg>',
    briefs: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 2.5h8l4 4v11H4zM12 2.5v4h4M7 10h6M7 13h6"/></svg>'
  };
  const kpiHtml = kpis.map(function (kpi) {
    return '<article class="overview-kpi overview-kpi-' + kpi.icon + '"><div class="overview-kpi-top"><span>' + esc(kpi.label) +
      '</span><span class="overview-kpi-icon">' + kpiIcons[kpi.icon] + '</span></div><strong class="overview-kpi-value' +
      (kpi.value === "Unavailable" ? ' is-unavailable' : '') + '">' + esc(kpi.value) + '</strong><span class="overview-kpi-note' +
      (kpi.error ? ' is-error' : '') + '">' + esc(kpi.error || kpi.note) + '</span></article>';
  }).join("");

  const runRows = runs.map(function (run) {
    return '<article class="overview-run"><span class="overview-run-marker" aria-hidden="true"><svg viewBox="0 0 18 18"><circle cx="9" cy="9" r="6.5"/><path d="M9 5v4l3 2"/></svg></span><div class="overview-run-copy"><strong>' +
      esc(run.run_type.replaceAll("_", " ")) + ' monitoring</strong><span>' + esc(run.sources_checked) + ' sources checked <i></i> ' +
      esc(run.new_records_created) + ' new records</span><time>' + esc(date(run.started_at, true)) + '</time></div><div class="overview-run-state">' + badge(run.status) + '</div></article>';
  }).join("");

  const recent = records.slice(0, 5).map(function (record) {
    const sourceName = sourceNames.get(String(record.source_id)) || ("Source #" + record.source_id);
    const evidence = safeUrl(record.evidence_url);
    return '<article class="overview-signal"><div class="overview-signal-meta">' + badge(record.category, "blue") +
      '<span>' + esc(sourceName) + '</span><span>' + esc(ago(record.discovered_at)) + '</span></div><div class="overview-signal-main"><h3>' +
      esc(record.title || "Untitled intelligence record") + '</h3><p>' + esc(record.analysis_explanation || (record.content || "").slice(0, 180) || "No summary is available for this record.") +
      '</p></div><div class="overview-signal-footer">' + badge(record.intelligence_classification) + badge(record.verification_status) +
      (evidence ? '<a class="overview-evidence-link" href="' + esc(evidence) + '" target="_blank" rel="noreferrer">Open evidence <span aria-hidden="true">&#8599;</span></a>' : '') + '</div></article>';
  }).join("");

  let healthBody;
  if (results[4].error) {
    healthBody = '<div class="overview-panel-error">' + esc(results[4].error) + '</div>';
  } else if (!health.length || !audited.length) {
    healthBody = '<div class="overview-health-empty"><span class="overview-status-dot status-neutral"></span><div><strong>No source health audit recorded</strong><p>' +
      (health.length ? esc(health.length) + ' approved and active sources have not been checked yet.' : 'There are no approved active sources to check yet.') +
      '</p><button class="text-link" data-action="navigate" data-view="sources">Review source health</button></div></div>';
  } else {
    healthBody = '<div class="overview-health-top"><div class="overview-health-ring" style="--health-angle:' + (healthPercent * 3.6) + 'deg"><strong>' +
      healthPercent + '%</strong></div><div class="overview-health-copy"><strong>' + available + ' of ' + audited.length + ' audited sources available</strong><span>' +
      (health.length - audited.length) + ' eligible sources not checked yet</span></div></div><div class="overview-health-breakdown">' +
      '<div><span><i class="overview-status-dot status-good"></i>Available</span><strong>' + available + '</strong></div>' +
      '<div><span><i class="overview-status-dot status-alert"></i>Needs attention</span><strong>' + attention + '</strong></div>' +
      '<div><span><i class="overview-status-dot status-neutral"></i>Not checked</span><strong>' + notChecked + '</strong></div></div>';
  }

  let briefBody;
  if (results[2].error) briefBody = '<div class="overview-panel-error">' + esc(results[2].error) + '</div>';
  else if (!briefs.length) briefBody = '<div class="overview-brief-empty"><p>No executive briefs have been generated for this company.</p><button class="button button-secondary" data-action="navigate" data-view="briefs">Open executive briefs</button></div>';
  else if (latestBriefError) briefBody = '<div class="overview-panel-error">Latest brief summary unavailable: ' + esc(latestBriefError) + '</div>';
  else {
    const content = latestBrief && latestBrief.content ? latestBrief.content : {};
    briefBody = '<div class="overview-brief-meta"><span class="overview-brief-label">Latest saved brief</span><span>' + esc(briefs[0].record_count) +
      ' referenced records</span><span>' + esc(date(briefs[0].reporting_period_start)) + ' to ' + esc(date(briefs[0].reporting_period_end)) +
      '</span><time>' + esc(date(briefs[0].generated_at, true)) + '</time></div><p class="overview-brief-summary">' +
      esc(content.executive_summary || content.data_note || "No executive summary is available in this saved brief.") +
      '</p><div class="overview-brief-footer">' + badge(content.data_status || "unknown", content.data_status === "sufficient" ? "green" : "amber") + '<button class="button button-light" data-action="open-latest-brief" data-id="' +
      briefs[0].id + '">Open executive brief</button></div>';
  }

  const companyWebsite = safeUrl(company.website);
  const companyDetails = [];
  if (company.industry) companyDetails.push('<span>' + esc(company.industry) + '</span>');
  if (company.website) companyDetails.push(companyWebsite
    ? '<a href="' + esc(companyWebsite) + '" target="_blank" rel="noreferrer">' + esc(company.website) + '</a>'
    : '<span>' + esc(company.website) + '</span>');

  root.innerHTML = '<section class="overview-executive-header"><div class="overview-header-kicker"><span class="overview-kicker-mark"></span>COMPANY INTELLIGENCE</div>' +
    '<div class="overview-header-main"><div><h1>Executive Overview</h1><p>Company signals, source reliability, and executive reporting in one view.</p></div><div class="overview-company-block"><span class="overview-company-name">' +
    esc(company.name) + '</span>' + (companyDetails.length ? '<div>' + companyDetails.join('<span class="overview-header-divider"></span>') + '</div>' : '') +
    '</div></div><div class="overview-reporting-context"><span class="overview-context-label">REPORTING CONTEXT</span><span>' + esc(reportingContext) + '</span></div></section>' +
    '<section class="overview-kpis" aria-label="Company intelligence metrics">' + kpiHtml + '</section>' +
    (results[0].error ? '<div class="overview-errors" role="status"><strong>Source portfolio unavailable</strong><span>' + esc(results[0].error) + '</span></div>' : '') +
    '<div class="overview-dashboard-layout"><div class="overview-primary-column">' +
    '<section class="overview-brief-card"><div class="overview-section-heading"><div><span class="overview-section-eyebrow">EXECUTIVE BRIEFING</span><h2>Latest executive brief</h2></div>' +
    '<span class="overview-brief-glyph" aria-hidden="true">B</span></div><div class="overview-brief-content">' + briefBody + '</div></section>' +
    '<section class="overview-surface overview-intelligence-card"><div class="overview-section-heading"><div><span class="overview-section-eyebrow">SIGNAL FEED</span><h2>Recent intelligence</h2><p>Latest evidence-backed records for ' + esc(company.name) + '.</p></div>' +
    '<button class="button button-outline-small" data-action="navigate" data-view="intelligence">View all</button></div><div class="overview-signal-list">' +
    (results[1].error ? '<div class="overview-panel-error">' + esc(results[1].error) + '</div>' : (records.length ? recent : empty("No intelligence records yet", "Collect from approved sources to build an evidence-backed history."))) +
    '</div></section></div><aside class="overview-secondary-column"><section class="overview-surface overview-health-card"><div class="overview-section-heading"><div><span class="overview-section-eyebrow">SOURCE RELIABILITY</span><h2>Source health</h2></div>' +
    '<button class="overview-icon-link" aria-label="View sources" data-action="navigate" data-view="sources">&#8599;</button></div>' + healthBody + '</section>' +
    '<section class="overview-surface overview-activity-card"><div class="overview-section-heading"><div><span class="overview-section-eyebrow">COLLECTION</span><h2>Monitoring activity</h2><p>Recent runs across approved sources.</p></div>' +
    '<button class="button button-outline-small" data-action="navigate" data-view="monitoring">History</button></div>' +
    (results[3].error ? '<div class="overview-panel-error">' + esc(results[3].error) + '</div>' : (runs.length ? '<div class="overview-run-list">' + runRows + '</div>' : empty("No monitoring runs yet", "Collection history appears after a monitoring run."))) +
    '</section></aside></div>';
}

async function companiesPage() {
  const renderToken = state.renderToken;
  const companies = await api("/companies?limit=200&offset=0");
  if (renderToken !== state.renderToken) return;
  if (!Array.isArray(companies)) throw new Error("The company list response was not a JSON array.");
  state.companies = companies;
  state.companyLoadError = null;
  populateCompanies();
  const cards = state.companies.map(function (company) {
    const initials = company.name.split(/\s+/).slice(0, 2).map(function (word) { return word.charAt(0); }).join("").toUpperCase();
    const profile = [company.products_and_services, company.target_customers, company.geographic_presence].filter(Boolean).map(function (value) { return String(value).slice(0, 120); });
    return `<article class="company-card" data-searchable><div class="company-card-head"><div class="company-monogram">${esc(initials)}</div><div style="min-width:0"><h3>${esc(company.name)}</h3><p>${esc(company.website || "No website added")}</p></div></div>
      <div class="company-card-body"><span>${esc(company.industry || "Industry not provided")}</span><button class="button button-secondary button-small" data-action="select-company" data-id="${company.id}">${String(company.id) === state.companyId ? "Selected" : "Open workspace"}</button></div>
      ${company.description ? `<p class="company-card-description">${esc(String(company.description).slice(0, 180))}</p>` : ""}
      ${profile.length ? `<div class="company-card-context"><span>Saved context</span><p>${esc(profile.join(" ? "))}</p></div>` : '<p class="company-card-context-empty">No additional profile context has been provided.</p>'}</article>`;
  }).join("");
  root.innerHTML = heading("Companies", "Manage the organizations in your intelligence workspace.", button("focus-create-company", "Register company", "primary")) +
    `<div class="content-grid"><div>${cards ? `<div class="company-card-grid">${cards}</div>` : panel("Company portfolio", "Your registered companies.", empty("Your workspace is ready", "Register a company to begin."))}</div>
      <section class="surface-card" id="company-create-card"><h2 class="section-title">Register a company</h2><p class="section-copy">Registration stores the profile. Website research is a separate step.</p><form class="form-grid" data-form="company-create"><div class="field"><label>Company name</label><input name="name" required maxlength="255" placeholder="e.g. Northstar Analytics"></div><div class="field"><label>Website URL</label><input name="website" type="url" required placeholder="https://example.com"></div><div class="form-actions"><button class="button button-primary" type="submit">Register company</button></div></form></section></div>`;
}

async function researchPage() {
  const renderToken = state.renderToken, companyId = state.companyId;
  if (!state.companyId) { root.innerHTML = heading("Company Research", "Review sourced profile facts and research public pages.") + emptyCompany(); return; }
  const c = await companyDetail();
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  const supplemental = await Promise.all([
    api("/companies/" + encodeURIComponent(companyId) + "/competitors").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api("/companies/" + encodeURIComponent(companyId) + "/sources").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api("/companies/" + encodeURIComponent(companyId) + "/context/assessments?limit=1&offset=0").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; })
  ]);
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  const competitorResult = supplemental[0], sourceResult = supplemental[1], assessmentResult = supplemental[2];
  const renderFact = function (f) {
    const evidence = f.supporting_evidence && f.supporting_evidence.length ? f.supporting_evidence :
      (f.evidence_url ? [{ evidence_url: f.evidence_url, evidence_excerpt: f.evidence_excerpt }] : []);
    return '<div class="evidence-card" data-searchable><div class="record-card-top"><h4>' + esc(humanize(f.field_name)) +
      "</h4>" + badge(f.status) + '</div><p>' + esc(f.value || "No supported value recorded.") + "</p>" +
      evidence.map(function (e) { return '<p>' + esc(e.evidence_excerpt || "") + '</p><a href="' + esc(safeUrl(e.evidence_url)) +
        '" target="_blank" rel="noreferrer">' + esc(e.evidence_url) + " ↗</a>"; }).join("") + "</div>";
  };
  const profileFacts = c.profile_facts || [];
  const verifiedFacts = profileFacts.filter(function (fact) { return fact.status === "verified"; }).map(renderFact).join("");
  const unverifiedFacts = profileFacts.filter(function (fact) { return fact.status !== "verified"; }).map(renderFact).join("");
  const competitorSources = (sourceResult.data || []).filter(function (source) { return source.category === "competitors"; });
  const competitorProfiles = competitorResult.data || [];
  const competitorRows = competitorProfiles.map(function (profile) {
    const editing = String(state.editingCompetitorId) === String(profile.id);
    const facts = [
      ["Industry", profile.industry], ["Products and services", profile.products_and_services],
      ["Target customers", profile.target_customers], ["Geographic presence", profile.geographic_presence],
      ["Positioning", profile.positioning], ["Strengths", profile.competitive_strengths],
      ["Potential weaknesses", profile.potential_weaknesses]
    ].filter(function (pair) { return Boolean(pair[1]); }).map(function (pair) { return '<p><strong>' + esc(pair[0]) + ':</strong> ' + esc(pair[1]) + '</p>'; }).join("");
    const evidence = (profile.evidence || []).map(function (item) {
      return '<div class="activity-meta">' + esc(humanize(item.field_name || "Profile evidence")) + ' · ' + esc(humanize(item.evidence_type || "source")) +
        '<p>' + esc(item.excerpt || "") + '</p><a href="' + esc(safeUrl(item.url)) + '" target="_blank" rel="noreferrer">Open evidence</a></div>';
    }).join("");
    const edit = editing ? '<form class="form-grid competitor-edit-form" data-form="competitor-edit" data-id="' + profile.id + '"><div class="field"><label>Relationship</label><select name="relationship_type">' + ["direct", "indirect", "substitute", "unknown"].map(function (kind) { return '<option value="' + kind + '" ' + (profile.relationship_type === kind ? "selected" : "") + '>' + humanize(kind) + '</option>'; }).join("") + '</select></div><div class="field"><label>Review state</label><select name="review_status">' + ["needs_review", "reviewed", "inactive"].map(function (kind) { return '<option value="' + kind + '" ' + (profile.review_status === kind ? "selected" : "") + '>' + humanize(kind) + '</option>'; }).join("") + '</select></div><div class="field full"><label>Why relevant</label><textarea name="relevance_reason" required>' + esc(profile.relevance_reason) + '</textarea></div><div class="form-actions"><button class="button button-primary button-small" type="submit">Save profile</button><button class="button button-quiet button-small" type="button" data-action="cancel-competitor-edit">Cancel</button></div></form>' : '';
    return '<article class="competitor-profile-card" data-searchable><div class="record-card-top"><div><h3>' + esc(profile.name) + '</h3><a href="' + esc(safeUrl(profile.official_website)) + '" target="_blank" rel="noreferrer">' + esc(profile.official_website) + '</a></div><div>' + badge(profile.relationship_type, "blue") + ' ' + badge(profile.verification_status) + '</div></div><div class="record-meta">' + badge(profile.review_status) + (profile.business_area ? badge(profile.business_area, "muted") : '') + '</div><p>' + esc(profile.relevance_reason) + '</p>' + (facts || '<p class="section-copy">Profile facts are unverified or not yet researched; no unsupported details are displayed.</p>') + evidence + '<div class="record-actions"><button data-action="edit-competitor-profile" data-id="' + profile.id + '">Edit review</button>' + (profile.review_status === "reviewed" ? '' : '<button data-action="review-competitor-profile" data-id="' + profile.id + '">Mark reviewed</button>') + (profile.review_status === "inactive" ? '' : '<button data-action="deactivate-competitor-profile" data-id="' + profile.id + '">Deactivate profile</button>') + '</div>' + edit + '</article>';
  }).join("");
  const competitorOptions = '<option value="">No linked source</option>' + competitorSources.map(function (source) { return '<option value="' + source.id + '">' + esc(source.name) + ' — ' + esc(humanize(source.status)) + '</option>'; }).join("");
  const competitorPanel = competitorResult.error
    ? '<div class="inline-error">Competitor profiles unavailable: ' + esc(competitorResult.error) + '</div>'
    : '<div class="competitor-profile-grid">' + (competitorRows || '<p class="section-copy">No structured competitor profiles are available yet. Profiles created from existing sources remain unverified until evidence is attached and reviewed.</p>') + '</div>' +
      '<details class="competitor-create-details"><summary class="button button-secondary">Add competitor profile</summary><form class="form-grid" data-form="competitor-create"><div class="field"><label>Name</label><input name="name" required maxlength="255"></div><div class="field"><label>Official website</label><input name="official_website" type="url" required></div><div class="field"><label>Relationship</label><select name="relationship_type"><option value="unknown">unknown</option><option value="direct">direct</option><option value="indirect">indirect</option><option value="substitute">substitute</option></select></div><div class="field"><label>Link to source</label><select name="source_id">' + competitorOptions + '</select></div><div class="field full"><label>Why relevant</label><textarea name="relevance_reason" required minlength="12"></textarea></div><div class="field"><label>Products/services (optional, evidence required)</label><input name="products_and_services"></div><div class="field"><label>Evidence URL</label><input name="evidence_url" type="url"></div><div class="field full"><label>Evidence excerpt</label><textarea name="evidence_excerpt"></textarea></div><div class="form-actions"><button class="button button-primary" type="submit">Save profile for review</button></div></form></details>';
  const contextAssessment = assessmentResult.error ? '<div class="inline-error">Context reassessment history unavailable: ' + esc(assessmentResult.error) + '</div>' :
    (assessmentResult.data && assessmentResult.data.length ? (function () { const report = assessmentResult.data[0].report || {}; return '<div class="notice">Latest context review: ' + esc(Object.keys(report.changed_fields || {}).map(humanize).join(", ") || "no field changes") + '. ' + esc(report.source_review_count || 0) + ' source(s), ' + esc(report.competitor_review_count || 0) + ' competitor profile(s), and ' + esc(report.intelligence_record_review_count || 0) + ' record(s) flagged for human review. No statuses or evidence were changed.</div>'; }()) : '<div class="notice">No context reassessment has been recorded for this company yet.</div>');
  root.innerHTML = heading("Company Research", "Keep the company profile grounded in public pages and traceable evidence.",
    button("research-company", "⌕ Research website", "primary")) +
    '<div class="content-grid"><div>' + panel("Company profile", "Current profile returned by the company API.",
      '<dl class="company-detail-list"><div><dt>Name</dt><dd>' + esc(c.name) + '</dd></div><div><dt>Website</dt><dd>' +
      esc(c.website || "—") + '</dd></div><div><dt>Industry</dt><dd>' + esc(c.industry || "Unverified") +
      '</dd></div><div><dt>Description</dt><dd>' + esc(c.description || "Unverified") +
      '</dd></div><div><dt>Business context</dt><dd>' + esc(c.business_context || "Not provided") +
      "</dd></div></dl>") + '<div style="height:14px"></div>' +
    panel("Verified profile facts", "Directly supported facts retain their evidence URL and excerpt.",
      verifiedFacts || empty("No verified facts yet", "Research public pages to find facts with relevant evidence.")) + '<div class="research-unverified">' + panel("Unverified or incomplete", "These profile fields remain unverified until public evidence supports them.",
      unverifiedFacts || empty("No unsupported facts", "Profile fields without evidence remain unverified.")) + '</div>' + (state.researchResult ? '<div style="height:14px"></div>' + panel("Latest research run", state.researchResult.pages_researched + " pages researched", (state.researchResult.warnings || []).map(function (w) { return '<div class="notice warning">' + esc(w) + '</div>'; }).join("") + (state.researchResult.pages || []).map(function (pg) { return '<article class="evidence-card"><h4>' + esc(pg.title || "Untitled page") + '</h4><a href="' + esc(safeUrl(pg.url)) + '" target="_blank" rel="noreferrer">' + esc(pg.url) + '</a><p>' + esc((pg.text || "").slice(0, 500)) + '</p><div class="activity-meta">' + (pg.internal_links || []).length + ' relevant internal links</div></article>'; }).join("")) : "") +
    '</div><section class="surface-card"><h2 class="section-title">Edit company context</h2><p class="section-copy">User-provided context stays separate from researched facts.</p><form class="form-grid" data-form="company-update">' +
    fieldInput("name", "Company name", c.name) + fieldInput("website", "Website", c.website || "", "url") +
    fieldInput("industry", "Industry", c.industry || "") +
    '<div class="field full"><label>Description</label><textarea name="description">' + esc(c.description || "") +
    '</textarea></div><div class="field full"><label>Business context</label><textarea name="business_context">' +
    esc(c.business_context || "") + '</textarea></div><div class="field full"><label>Products and services</label><textarea name="products_and_services">' + esc(c.products_and_services || "") + '</textarea></div><div class="field full"><label>Target customers</label><textarea name="target_customers">' + esc(c.target_customers || "") + '</textarea></div><div class="field full"><label>Geographic presence</label><textarea name="geographic_presence">' + esc(c.geographic_presence || "") + '</textarea></div><div class="form-actions"><button class="button button-secondary" type="submit">Save context</button></div></form>' +
    '<div style="height:14px"></div>' + contextAssessment + '<button class="button button-secondary" data-action="reassess-context">Reassess source and competitor relevance</button><div class="notice">Research honors robots.txt and public access restrictions. No authentication or anti-bot protections are bypassed.</div></section></div>' +
    '<section class="surface-card competitor-workspace"><div class="section-heading-row"><div><h2 class="section-title">Competitor profiles</h2><p class="section-copy">Company-scoped profiles keep competitor facts, evidence and relationship review together.</p></div><span class="tag">' + competitorProfiles.length + ' tracked</span></div>' + competitorPanel + '</section>';
}
function fieldInput(name, label, value, type, required) {
  return '<div class="field"><label>' + esc(label) + '</label><input name="' + esc(name) + '" type="' + (type || "text") +
    '" value="' + esc(value || "") + '" ' + (required ? "required" : "") + '></div>';
}

function companyFactValue(company, fields) {
  const fact = (company && company.profile_facts || []).find(function (item) { return fields.includes(item.field_name); });
  return fact && fact.value || "";
}
function companySetupValues(company) {
  return {
    name: company && company.name || "",
    website: company && company.website || "",
    industry: company && company.industry || companyFactValue(company, ["industry"]),
    description: company && company.description || companyFactValue(company, ["description"]),
    products_and_services: company && company.products_and_services || companyFactValue(company, ["products_and_services", "products_services", "services"]),
    target_customers: company && company.target_customers || companyFactValue(company, ["target_customer_segments", "target_customers", "customer_segments"]),
    geographic_presence: company && company.geographic_presence || companyFactValue(company, ["geographic_presence", "regions", "markets"])
  };
}
function normalizeCompanyName(value) {
  return String(value || "").trim().toLocaleLowerCase().replace(/\s+/g, " ");
}
function normalizeCompanyWebsite(value) {
  try { return new URL(value).hostname.toLocaleLowerCase().replace(/^www\./, ""); }
  catch (_) { return String(value || "").trim().toLocaleLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/$/, ""); }
}
async function listAllCompanies() {
  const all = [];
  let offset = 0;
  while (true) {
    const page = await api("/companies?limit=200&offset=" + offset);
    if (!Array.isArray(page)) throw new Error("The company list response was not a JSON array.");
    all.push.apply(all, page);
    if (page.length < 200) return all;
    offset += page.length;
  }
}
async function interviewSetupPage(renderToken, selectedCompanyId) {
  const setup = state.interviewSetup;
  const companiesResult = await listAllCompanies().then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; });
  if (renderToken !== state.renderToken || setup !== state.interviewSetup || selectedCompanyId !== state.companyId) return;
  if (!companiesResult.error) state.companies = companiesResult.data;
  if (setup.companyId !== "new" && setup.loadedCompanyId !== setup.companyId) {
    try {
      setup.company = await api("/companies/" + encodeURIComponent(setup.companyId));
      setup.details = companySetupValues(setup.company);
      setup.baseline = Object.assign({}, setup.details);
      setup.loadedCompanyId = setup.companyId;
    } catch (error) { setup.error = "Could not load the selected company: " + error.message; }
  }
  if (setup.companyId === "new" && !setup.details) {
    setup.details = companySetupValues(null);
    setup.baseline = companySetupValues(null);
    setup.loadedCompanyId = "new";
  }
  if (renderToken !== state.renderToken || setup !== state.interviewSetup || selectedCompanyId !== state.companyId) return;
  const companies = companiesResult.data || [];
  const companyOptions = '<option value="new" ' + (setup.companyId === "new" ? "selected" : "") + '>Register a new company</option>' + companies.map(function (company) {
    return '<option value="' + company.id + '" ' + (String(setup.companyId) === String(company.id) ? "selected" : "") + '>' + esc(company.name) + '</option>';
  }).join("");
  if (setup.step === "review") {
    const profileFacts = setup.company && setup.company.profile_facts || [];
    const verified = profileFacts.filter(function (fact) { return fact.status === "verified"; });
    const unverified = profileFacts.filter(function (fact) { return fact.status !== "verified"; });
    const renderFact = function (fact) {
      const evidence = fact.supporting_evidence && fact.supporting_evidence.length ? fact.supporting_evidence[0] : null;
      const url = fact.evidence_url || (evidence && evidence.evidence_url);
      return '<article class="setup-research-fact"><div><strong>' + esc(String(fact.field_name).replaceAll("_", " ")) + '</strong>' + badge(fact.status) + '</div><p>' + esc(fact.value || "No supported value recorded.") + '</p>' +
        (evidence && evidence.evidence_excerpt ? '<small>' + esc(evidence.evidence_excerpt) + '</small>' : '') + (url ? '<a href="' + esc(safeUrl(url)) + '" target="_blank" rel="noreferrer">Evidence</a>' : '') + '</article>';
    };
    const pages = (setup.researchResult.pages || []).map(function (page) { return '<article class="setup-research-page"><strong>' + esc(page.title || "Untitled page") + '</strong><a href="' + esc(safeUrl(page.url)) + '" target="_blank" rel="noreferrer">' + esc(page.url) + '</a><p>' + esc(String(page.text || "").slice(0, 360)) + '</p></article>'; }).join("");
    root.innerHTML = heading("Review Company Research", "Check the saved company details and the evidence found before opening an interview.", button("back-to-interview-details", "Back to details", "secondary")) +
      (setup.error ? '<div class="inline-error setup-error" role="alert">' + esc(setup.error) + '</div>' : '') +
      '<section class="interview-setup-review"><div class="interview-setup-company-card"><div class="interview-setup-company-title"><span class="interview-setup-kicker">SAVED COMPANY</span><h2>' + esc(setup.company.name) + '</h2><a href="' + esc(safeUrl(setup.company.website)) + '" target="_blank" rel="noreferrer">' + esc(setup.company.website) + '</a></div><div class="interview-setup-company-fields"><div><span>Industry</span><strong>' + esc(setup.company.industry || "Not provided") + '</strong></div><div><span>Business description</span><strong>' + esc(setup.company.description || "Not provided") + '</strong></div><div><span>Products and services</span><strong>' + esc(setup.company.products_and_services || "Not provided") + '</strong></div><div><span>Target customers</span><strong>' + esc(setup.company.target_customers || "Not provided") + '</strong></div><div><span>Geographic presence</span><strong>' + esc(setup.company.geographic_presence || "Not provided") + '</strong></div></div></div>' +
      '<div class="interview-setup-research-grid"><section class="interview-setup-research-panel"><div class="interview-setup-panel-title"><div><span class="interview-setup-kicker">VERIFIED</span><h2>Supported profile facts</h2></div><strong>' + verified.length + '</strong></div>' + (verified.length ? verified.map(renderFact).join("") : '<div class="setup-empty">Research did not verify profile facts on the accessible pages.</div>') + '</section>' +
      '<section class="interview-setup-research-panel setup-unverified"><div class="interview-setup-panel-title"><div><span class="interview-setup-kicker">REVIEW CAREFULLY</span><h2>Unverified information</h2></div><strong>' + unverified.length + '</strong></div>' + (unverified.length ? unverified.map(renderFact).join("") : '<div class="setup-empty">No unverified profile facts were returned.</div>') + '</section></div>' +
      '<section class="interview-setup-research-panel"><div class="interview-setup-panel-title"><div><span class="interview-setup-kicker">PUBLIC PAGES</span><h2>Research findings</h2></div><strong>' + setup.researchResult.pages_researched + ' researched</strong></div>' + ((setup.researchResult.warnings || []).map(function (warning) { return '<div class="notice warning">' + esc(warning) + '</div>'; }).join("")) + (pages || '<div class="setup-empty">No accessible pages were returned. Review the warnings and saved company details.</div>') + '</section>' +
      '<div class="interview-review-footer"><p>Review complete? Starting an interview stores a new interview record. Existing interviews and answers remain unchanged.</p><button class="button button-primary" data-action="start-reviewed-interview" ' + (state.interviewCreating ? "disabled" : "") + '>' + (state.interviewCreating ? "Starting interview..." : "Start Interview") + '</button></div></section>';
    return;
  }
  const d = setup.details || companySetupValues(null);
  const detailError = setup.error || companiesResult.error;
  root.innerHTML = heading("Company Details", "Select or register a company, review its saved context, then research it before starting the interview.", button("cancel-interview-setup", "Cancel", "quiet")) +
    '<section class="interview-setup-shell"><div class="interview-setup-intro"><span class="interview-setup-kicker">STEP 1 OF 2</span><h2>Start with accurate company context.</h2><p>These details are used to prepare relevant interview questions. Saved website facts retain their separate verification and evidence status.</p></div>' +
    (detailError ? '<div class="inline-error setup-error" role="alert">' + esc(detailError) + '</div>' : '') +
    '<form class="interview-company-form" data-form="interview-company-details"><div class="interview-company-select-row"><div class="field"><label for="interview-company-select">Select a saved company or create one</label><select id="interview-company-select" data-change="interview-company">' + companyOptions + '</select></div>' +
    '<div class="interview-selected-company-note">' + (setup.companyId === "new" ? 'New company details will be saved through the company registration API.' : 'Saved details are loaded from the selected company record.') + '</div></div>' +
    '<div class="interview-form-grid">' + fieldInput("name", "Company Name *", d.name, "text", true) + fieldInput("website", "Company Website *", d.website, "url", true) +
    '<div class="field"><label for="setup-industry">Industry</label><input id="setup-industry" name="industry" value="' + esc(d.industry) + '" maxlength="255"></div>' +
    '<div class="field full"><label for="setup-description">Business Description</label><textarea id="setup-description" name="description" rows="3">' + esc(d.description) + '</textarea></div>' +
    '<div class="field full"><label for="setup-products">Products and Services</label><textarea id="setup-products" name="products_and_services" rows="3">' + esc(d.products_and_services) + '</textarea></div>' +
    '<div class="field"><label for="setup-customers">Target Customers</label><textarea id="setup-customers" name="target_customers" rows="3">' + esc(d.target_customers) + '</textarea></div>' +
    '<div class="field"><label for="setup-geography">Geographic Presence</label><textarea id="setup-geography" name="geographic_presence" rows="3">' + esc(d.geographic_presence) + '</textarea></div></div>' +
    '<div class="interview-setup-form-footer"><span>Required fields are marked with *.</span><button class="button button-primary" type="submit" ' + (setup.busy || companiesResult.error ? "disabled" : "") + '>' + (setup.busy ? "Saving and researching..." : setup.companyId !== "new" && setup.saved ? "Research company" : "Save details and research") + '</button></div></form></section>';
}

async function interviewPage() {
  const renderToken = state.renderToken, companyId = state.companyId;
  if (state.interviewSetup) return interviewSetupPage(renderToken, companyId);
  if (!companyId) { root.innerHTML = heading("Founder Interview", "A guided conversation with a founder or company representative to understand the business.") + emptyCompany(); return; }
  const results = await Promise.all([
    api("/companies/" + encodeURIComponent(companyId) + "/interviews").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api("/companies/" + encodeURIComponent(companyId)).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; })
  ]);
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  const interviews = results[0].data || [], company = results[1].data;
  let interview = state.interviewId == null ? null : interviews.find(function (item) { return String(item.id) === String(state.interviewId); });
  if (!interview && state.interviewId == null) interview = interviews.find(function (item) { return item.status === "in_progress"; }) || interviews[0] || null;
  const interviewError = state.interviewError
    ? '<div class="inline-error interview-action-error" role="alert">Interview could not be created: ' + esc(state.interviewError) + '</div>'
    : "";
  const companyFacts = company && Array.isArray(company.profile_facts) ? company.profile_facts : [];
  const factFor = function (names) { return companyFacts.find(function (fact) { return names.includes(fact.field_name); }); };
  const servicesFact = factFor(["products_and_services", "products_services", "services"]);
  const customersFact = factFor(["target_customer_segments", "target_customers", "customer_segments"]);
  const companyPanel = company ? '<div class="interview-company-identity"><div class="interview-company-monogram">' +
    esc(String(company.name || "C").trim().split(/\s+/).slice(0, 2).map(function (part) { return part.charAt(0); }).join("").toUpperCase()) +
    '</div><div><strong>' + esc(company.name) + '</strong><span>' + esc(company.website || "Website not provided") + '</span></div></div>' +
    '<dl class="interview-company-fields"><div><dt>Industry</dt><dd>' + esc(company.industry || "Not provided") + '</dd></div><div><dt>Description</dt><dd>' + esc(company.description || "Not provided") + '</dd></div></dl>' :
    '<div class="interview-context-error" role="status">Company information unavailable: ' + esc(results[1].error || "Company details could not be loaded.") + '</div>';
  const contextFact = function (label, fact) {
    if (!fact) return '<div class="interview-context-fact"><div><strong>' + esc(label) + '</strong>' + badge("unverified") + '</div><p>No supporting profile fact is available.</p></div>';
    const evidence = fact.supporting_evidence && fact.supporting_evidence.length ? fact.supporting_evidence[0] : null;
    const link = fact.evidence_url || (evidence && evidence.evidence_url);
    return '<div class="interview-context-fact"><div><strong>' + esc(label) + '</strong>' + badge(fact.status) + '</div><p>' + esc(fact.value || "No supported value recorded.") + '</p>' +
      (link ? '<a href="' + esc(safeUrl(link)) + '" target="_blank" rel="noreferrer">View supporting evidence</a>' : '') + '</div>';
  };
  const factsList = companyFacts.length ? companyFacts.map(function (fact) {
    const evidence = fact.supporting_evidence && fact.supporting_evidence.length ? fact.supporting_evidence[0] : null;
    const link = fact.evidence_url || (evidence && evidence.evidence_url);
    return '<div class="interview-profile-fact"><div><strong>' + esc(humanize(fact.field_name || "Profile fact")) + '</strong>' + badge(fact.status) + '</div><p>' + esc(fact.value || "No value recorded.") + '</p>' +
      (evidence && evidence.evidence_excerpt ? '<small>' + esc(evidence.evidence_excerpt) + '</small>' : '') + (link ? '<a href="' + esc(safeUrl(link)) + '" target="_blank" rel="noreferrer">Evidence</a>' : '') + '</div>';
  }).join("") : '<p class="interview-context-empty">No researched profile facts are available yet.</p>';
  const historyItems = results[0].error ? '<div class="interview-context-error" role="alert">Interview history unavailable: ' + esc(results[0].error) + '</div>' :
    (interviews.length ? interviews.map(function (item) {
      const selected = interview && String(item.id) === String(interview.id);
      const completed = item.status === "completed";
      return '<button class="interview-history-item' + (selected ? ' is-selected' : '') + '" data-action="select-interview" data-id="' + item.id + '" aria-current="' + (selected ? 'true' : 'false') + '"><span class="interview-history-copy"><strong>Interview #' + item.id + '</strong><time>' + esc(date(item.created_at, true)) + '</time></span><span class="interview-history-status">' + badge(item.status) + '<small>' + item.progress.completed_questions + '/' + item.progress.total_questions + '</small></span></button>';
    }).join("") : '<div class="interview-history-empty">No interviews yet. Start one to capture company context.</div>');
  const creationBanner = interviewError || (results[0].error ? '<div class="inline-error interview-action-error" role="alert">Interview data could not be loaded: ' + esc(results[0].error) + '</div>' : "");
  const newInterviewButton = button("open-interview-setup", "New interview", "secondary");
  const headingHtml = heading("Founder Interview", "Company context, captured directly from the people who know the business.", newInterviewButton);
  if (!interview) {
    root.innerHTML = headingHtml + creationBanner + '<div class="interview-workspace interview-workspace-empty"><aside class="interview-left-panel"><section class="interview-panel"><div class="interview-panel-heading"><span>COMPANY</span><h2>Workspace</h2></div>' + companyPanel + '</section><section class="interview-panel"><div class="interview-panel-heading"><span>HISTORY</span><h2>Previous interviews</h2></div><div class="interview-history-list">' + historyItems + '</div></section></aside><section class="interview-center-panel"><div class="interview-start-card"><span class="interview-step-label">FOUNDER & COMPANY REPRESENTATIVE</span><h2>Build the context behind your company signals.</h2><p>This is a business discovery conversation, not a recruitment interview. Signal Stack asks one question at a time and never fills answers in for your team.</p>' + button("open-interview-setup", "Set up company and research", "primary") + '</div></section><aside class="interview-right-panel"><section class="interview-panel"><div class="interview-panel-heading"><span>COMPANY CONTEXT</span><h2>Profile summary</h2></div>' + contextFact("Products and services", servicesFact) + contextFact("Target customers", customersFact) + '<details class="interview-all-facts"><summary>All researched profile facts</summary>' + factsList + '</details></section></aside></div>';
    return;
  }
  state.interviewId = interview.id;
  const progress = interview.progress, question = interview.current_question;
  const categoryLabels = { company_overview: "Company overview", offerings: "Products and services", customers: "Customer segments", value_proposition: "Customer value", business_model: "Business model", markets: "Markets and regions", alternatives: "Alternatives", success_measures: "Success measures", challenges: "Challenges", priorities: "Priorities" };
  const questionNumber = question ? Number(question.order) + 1 : progress.total_questions;
  const questionCategory = question && question.type === "follow_up" ? "Follow-up" : (question ? categoryLabels[question.key] || "Company context" : "Complete");
  const followupNotice = question && question.type === "follow_up" ? '<div class="interview-followup-banner"><span class="interview-followup-marker">FOLLOW-UP</span><div><strong>A follow-up based on your previous answer</strong><p>This question is linked to an earlier response.</p></div></div>' : "";
  const questionWorkspace = question ? '<section class="interview-question-workspace"><div class="interview-question-topline"><span class="interview-question-index">Question ' + questionNumber + ' of ' + progress.total_questions + '</span><span class="interview-question-category">' + esc(questionCategory) + '</span></div>' +
    followupNotice + '<h2 class="interview-active-question">' + esc(question.prompt) + '</h2>' +
    (question.confidential ? '<div class="interview-confidential-notice"><strong>Sensitive topic</strong><span>You may answer at a high level, mark your response confidential, or skip this question.</span></div>' : '') +
    '<form class="interview-answer-form" data-form="answer-submit"><label for="interview-answer">Your response</label><textarea id="interview-answer" name="answer" class="interview-answer-editor" placeholder="Write an answer based on what your company representative knows..."></textarea><div class="interview-answer-helper">Your answer is saved to this interview. No company information is filled in automatically.</div><div class="interview-answer-footer"><label class="interview-followup-choice"><input type="checkbox" name="request_follow_up"><span><strong>Ask a follow-up</strong><small>Request one relevant follow-up after this answer</small></span></label><div class="interview-answer-actions"><button class="button button-quiet" type="button" data-action="confidential-answer">Mark confidential</button><button class="button button-secondary" type="button" data-action="skip-question">Skip</button><button class="button button-primary" type="submit">Save answer</button></div></div></form></section>' :
    '<section class="interview-completed-card"><span class="interview-complete-mark" aria-hidden="true">✓</span><div><span class="interview-step-label">INTERVIEW COMPLETE</span><h2>Company context captured.</h2><p>This interview remains available in history. You can review its saved responses below.</p></div></section>';
  const responses = (interview.responses || []).slice().reverse().map(function (response) {
    const editing = String(state.editingResponse) === String(response.id);
    const oldVersions = (response.history || []).map(function (version) { return '<div class="interview-archived-version"><div>' + badge(version.response_status) + '<time>' + esc(date(version.archived_at, true)) + '</time></div><p>' + esc(version.answer || "No answer provided.") + '</p></div>'; }).join("");
    return '<article class="interview-response-card' + (response.response_type === "follow_up" ? ' is-follow-up' : '') + '" data-searchable><div class="interview-response-heading"><div><span>' + (response.response_type === "follow_up" ? 'FOLLOW-UP' : 'QUESTION ' + (Number(response.question_order || 0) + 1)) + '</span><h3>' + esc(response.question) + '</h3></div>' +
      (!editing ? '<button class="text-link" data-action="edit-answer" data-id="' + response.id + '">Edit</button>' : '') + '</div>' +
      (editing ? '<form class="interview-edit-form" data-form="answer-edit" data-id="' + response.id + '"><textarea name="answer" aria-label="Edit response">' + esc(response.answer) + '</textarea><label class="interview-skip-edit"><input type="checkbox" name="skip" ' + (response.response_status === "skipped" ? "checked" : "") + '> Mark as skipped</label><div class="interview-answer-actions"><button class="button button-primary button-small" type="submit">Save edit</button><button class="button button-quiet button-small" type="button" data-action="cancel-answer-edit">Cancel</button></div></form>' : '<p class="interview-response-answer">' + esc(response.answer || "No answer provided.") + '</p><div class="interview-response-meta">' + badge(response.response_status) + '<time>' + esc(date(response.created_at, true)) + '</time></div>') +
      (oldVersions ? '<details class="interview-response-history-versions"><summary>' + response.history.length + ' previous ' + (response.history.length === 1 ? 'version' : 'versions') + '</summary>' + oldVersions + '</details>' : '') + '</article>';
  }).join("");
  const contextDetails = '<section class="interview-panel"><div class="interview-panel-heading"><span>COMPANY CONTEXT</span><h2>Profile summary</h2></div>' +
    '<div class="interview-context-description"><strong>Business description</strong><p>' + esc(company && company.description || "No business description has been provided.") + '</p></div>' +
    contextFact("Products and services", servicesFact) + contextFact("Target customers", customersFact) +
    '<details class="interview-all-facts"><summary>All researched profile facts (' + companyFacts.length + ')</summary>' + factsList + '</details></section>';
  const companyError = results[1].error ? '<div class="interview-context-error" role="alert">Company profile could not be loaded: ' + esc(results[1].error) + '</div>' : "";
  const historyError = results[0].error ? '<div class="interview-context-error" role="alert">Interview history could not be loaded: ' + esc(results[0].error) + '</div>' : "";
  root.innerHTML = headingHtml + creationBanner + '<div class="interview-workspace"><aside class="interview-left-panel"><section class="interview-panel"><div class="interview-panel-heading"><span>COMPANY</span><h2>Workspace</h2></div>' + companyPanel + '</section>' +
    '<section class="interview-panel interview-history-panel"><div class="interview-panel-heading"><span>HISTORY</span><h2>Interviews</h2><small>' + interviews.length + ' saved</small></div><div class="interview-history-list">' + historyError + historyItems + '</div></section></aside>' +
    '<main class="interview-center-panel">' + (results[0].error ? '<div class="interview-context-error" role="alert">' + esc(results[0].error) + '</div>' : '') +
    questionWorkspace + '<section class="interview-responses-panel"><div class="interview-panel-heading"><span>RESPONSE RECORD</span><h2>Saved responses</h2><small>' + interview.responses.length + ' entries</small></div>' +
    (responses || '<p class="interview-context-empty">No responses have been saved to this interview yet.</p>') + '</section></main>' +
    '<aside class="interview-right-panel"><section class="interview-progress-card"><div class="interview-panel-heading"><span>INTERVIEW STATUS</span><h2>Progress</h2></div><div class="interview-progress-value"><strong>' + progress.completed_questions + '<i>/</i>' + progress.total_questions + '</strong><span>base questions complete</span></div><div class="interview-progress-track"><span style="width:' + progress.percent_complete + '%"></span></div><div class="interview-progress-stats"><div><span>Answered</span><strong>' + progress.answered_questions + '</strong></div><div><span>Skipped</span><strong>' + progress.skipped_questions + '</strong></div><div><span>Confidential</span><strong>' + progress.confidential_questions + '</strong></div><div><span>Follow-ups</span><strong>' + progress.follow_up_count + '</strong></div></div><div class="interview-status-pill">' + badge(interview.status) + '<time>' + esc(date(interview.updated_at, true)) + '</time></div></section>' + companyError + contextDetails +
    '<div class="interview-context-note">Company context is based on saved profile data and evidence. Unsupported fields remain unverified.</div></aside></div>';
}

async function signalsPage() {
  const renderToken = state.renderToken, companyId = state.companyId;
  if (!companyId) { root.innerHTML = heading("Signal Stack", "Source coverage for the selected company.") + emptyCompany(); return; }
  const results = await Promise.all([
    api(cpath("/sources")).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api("/companies/" + encodeURIComponent(companyId)).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; })
  ]);
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  if (results[0].error) { root.innerHTML = heading("Signal Stack", "Source coverage for the selected company.") + `<div class="inline-error">Sources could not be loaded: ${esc(results[0].error)}</div>`; return; }
  const sources = results[0].data || [], company = results[1].data;
  const approved = sources.filter(function (source) { return source.status === "approved" && source.is_active; }).length;
  const pending = sources.filter(function (source) { return source.status === "pending_review"; }).length;
  const result = state.discovery ? `<div class="notice ${state.discovery.errors && state.discovery.errors.length ? "warning" : "success"}">${esc(state.discovery.candidates_discovered)} relevant candidates found &middot; ${esc(state.discovery.new_candidates_saved)} saved for review &middot; ${esc(state.discovery.duplicates_skipped)} duplicates skipped</div>
    ${(state.discovery.errors || []).length ? `<ul class="inline-error">${state.discovery.errors.map(function (error) { return `<li>${esc(error)}</li>`; }).join("")}</ul>` : ""}
    ${(state.discovery.sources || []).length ? state.discovery.sources.map(function (source) { return `<article class="signal-discovery-result"><div><strong>${esc(source.name)}</strong>${badge(source.category, "blue")} ${badge(source.status)}</div><p>${esc(source.reason || "No relevance explanation was supplied.")}</p><a href="${esc(safeUrl(source.url))}" target="_blank" rel="noreferrer">Review candidate source</a></article>`; }).join("") : empty("No candidates returned", "No relevant candidates were available in that discovery run.")}`
    : empty("No discovery run yet", "Search permitted public providers. Candidates require review before monitoring.", button("discover", "Discover sources", "primary"));
  const categoryInfo = {
    customers: ["Customer needs, feedback and public discussions", "Shows what customers value, question or find difficult."],
    competitors: ["Competing products, services and company updates", "Helps compare alternatives serving similar customers."],
    market: ["Industry news, regulation and research", "Tracks changes in the markets and rules affecting this company."],
    internal: ["Company-owned pages, releases and case studies", "Tracks changes and published information from the company itself."]
  };
  const categories = ["customers", "competitors", "market", "internal"].map(function (category) {
    const group = sources.filter(function (source) { return source.category === category; });
    const active = group.filter(function (source) { return source.status === "approved" && source.is_active; }).length;
    const awaiting = group.filter(function (source) { return source.status === "pending_review"; }).length;
    const items = group.slice(0, 4).map(function (source) {
      return `<div class="signal-source-row"><strong>${esc(source.name)}</strong><span>${source.source_type && source.source_type !== "unspecified" ? esc(humanize(source.source_type)) + " ? " : ""}${esc(source.reason || "Relevance not described.")}</span>${badge(source.status)}</div>`;
    }).join("");
    const gap = active === 0 ? `<div class="coverage-gap"><strong>Coverage gap</strong><span>No approved and active sources in this category.</span></div>` : "";
    return `<article class="signal-category-card signal-category-${category}"><div class="signal-category-heading"><span>${esc(humanize(category))}</span><strong>${group.length}</strong></div><p class="signal-category-focus"><strong>Monitors:</strong> ${esc(categoryInfo[category][0])}</p><p>${esc(categoryInfo[category][1])}${company && company.industry ? ` For ${esc(company.name)}, the recorded industry is ${esc(company.industry)}.` : ""}</p><div class="record-meta"><span class="tag">${active} approved and active</span><span class="tag">${awaiting} awaiting review</span></div>${gap}${items || '<div class="signal-category-empty">No sources in this category.</div>'}</article>`;
  }).join("");
  root.innerHTML = heading("Signal Stack", "Understand what each source category covers for the selected company.", button("discover", "Discover sources", "primary")) +
    `<div class="signal-summary"><span>${sources.length} sources</span><span>${approved} approved and active</span><span>${pending} awaiting review</span>${results[1].error ? `<span class="inline-error">Company profile could not be loaded: ${esc(results[1].error)}</span>` : company ? `<strong>${esc(company.name)}${company.industry ? ` ? ${esc(company.industry)}` : ""}</strong>` : ""}</div>` +
    panel("Source discovery", "Discovery checks public candidates; approval remains a separate human decision.", result) + `<section class="signal-category-grid" aria-label="Source coverage by category">${categories}</section>`;
}

async function sourcesPage() {
  const token = state.renderToken, companyId = state.companyId;
  if (!companyId) { root.innerHTML = heading("Sources", "Manage source approval, activity and health.") + emptyCompany(); return; }
  const responses = await Promise.all([
    api(cpath("/sources")).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api(cpath("/sources/health")).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api(cpath("/sources/health/history?limit=50&offset=0")).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; })
  ]);
  if (token !== state.renderToken || companyId !== state.companyId) return;
  const sources = responses[0].data || [], health = responses[1].data || [], history = responses[2].data || [];
  const sourceTypes = ["independent_customer_feedback", "public_discussion", "company_published_testimonial", "customer_case_study", "official_company_website", "competitor_official_website", "regulatory_source", "industry_publication", "research_publication", "review_platform", "other", "unspecified"];
  const rows = sources.map(function (source) {
    const healthRow = health.find(function (item) { return item.source_id === source.id; });
    const editing = String(state.editingSourceId) === String(source.id);
    const editForm = editing ? `<form class="form-grid" data-form="source-edit" data-id="${source.id}"><div class="field"><label>Name</label><input name="name" required value="${esc(source.name)}"></div><div class="field"><label>URL</label><input name="url" type="url" required value="${esc(source.url)}"></div><div class="field"><label>Category</label><select name="category">${["customers", "competitors", "market", "internal"].map(function (value) { return `<option value="${value}" ${source.category === value ? "selected" : ""}>${esc(humanize(value))}</option>`; }).join("")}</select></div><div class="field"><label>Source type</label><select name="source_type">${sourceTypes.map(function (value) { return `<option value="${value}" ${(source.source_type || "unspecified") === value ? "selected" : ""}>${esc(humanize(value))}</option>`; }).join("")}</select></div><div class="field"><label>Credibility score</label><input name="credibility" type="number" min="0" max="100" value="${source.credibility == null ? "" : source.credibility}"></div><div class="field full"><label>Why this source is relevant</label><textarea name="reason">${esc(source.reason || "")}</textarea></div><div class="form-actions"><button class="button button-primary button-small" type="submit">Save changes</button><button class="button button-quiet button-small" type="button" data-action="cancel-source-edit">Cancel</button></div></form>` : "";
    const healthStatus = healthRow ? humanize(healthRow.availability_status) : "Not checked";
    const activity = source.status === "approved" ? (source.is_active ? "Active" : "Inactive") : "";
    const actions = `<button data-action="edit-source" data-id="${source.id}">Edit</button>${source.status !== "approved" ? `<button data-action="source-status" data-id="${source.id}" data-status="approved">Approve</button>` : ""}${source.status !== "rejected" ? `<button data-action="source-status" data-id="${source.id}" data-status="rejected">Reject</button>` : ""}${source.status !== "pending_review" ? `<button data-action="source-status" data-id="${source.id}" data-status="pending_review">Return to review</button>` : ""}${source.status === "approved" && source.is_active ? `<button data-action="deactivate-source" data-id="${source.id}">Deactivate</button>` : ""}${source.status === "approved" && !source.is_active ? `<button data-action="activate-source" data-id="${source.id}">Activate</button>` : ""}`;
    return `<article class="record-card source-card" data-searchable><div class="record-card-top"><div><h3>${esc(source.name)}</h3><a class="table-subtitle" href="${esc(safeUrl(source.url))}" target="_blank" rel="noreferrer">${esc(source.url)}</a></div><div class="source-statuses">${badge(source.status)}${activity ? badge(activity, activity === "Active" ? "green" : "muted") : ""}</div></div>
      <div class="record-meta">${badge(source.category, "blue")}${source.source_type && source.source_type !== "unspecified" ? badge(source.source_type, "muted") : ""}${source.credibility == null ? "" : `<span class="tag">Credibility ${esc(source.credibility)}/100</span>`}<span class="tag">${esc(healthStatus)}</span>${healthRow && healthRow.http_status_code ? `<span class="tag">HTTP ${esc(healthRow.http_status_code)}</span>` : ""}${healthRow ? `<span class="tag">Robots ${esc(humanize(healthRow.robots_access_status))}</span>` : ""}${healthRow && healthRow.audited_at ? `<span class="tag">Checked ${esc(date(healthRow.audited_at, true))}</span>` : ""}</div>
      ${source.reason ? `<p class="source-reason">${esc(source.reason)}</p>` : '<p class="muted-inline">No relevance explanation is recorded.</p>'}<div class="record-actions">${actions}</div>${editForm}</article>`;
  }).join("");
  const sourceNames = new Map(sources.map(function (source) { return [String(source.id), source.name]; }));
  const historyRows = history.map(function (item) {
    const status = item.availability_status;
    return `<article class="source-health-entry"><div><strong>${esc(sourceNames.get(String(item.source_id)) || "Source #" + item.source_id)}</strong>${badge(status)}</div><p>${esc(date(item.audited_at, true))}${item.http_status_code ? ` ? HTTP ${esc(item.http_status_code)}` : ""} ? Robots ${esc(humanize(item.robots_access_status))}</p><small>${esc(item.consecutive_failure_count)} consecutive failure(s)${item.last_successful_check_at ? ` ? Last successful check ${esc(date(item.last_successful_check_at, true))}` : ""}</small>${item.error_details ? `<p class="inline-error">${esc(item.error_details)}</p>` : ""}</article>`;
  }).join("");
  const historyPanel = responses[2].error ? `<div class="inline-error">Health history could not be loaded: ${esc(responses[2].error)}</div>` : historyRows ? `<details class="source-health-history"><summary>View health history (${history.length} checks)</summary>${historyRows}</details>` : empty("No health history", "Results will appear after a source-health check.");
  const healthError = responses[1].error ? `<div class="inline-error">Source health could not be loaded: ${esc(responses[1].error)}</div>` : "";
  root.innerHTML = heading("Sources", "Review what is monitored, why it matters, and whether it remains accessible.", button("audit-health", "Check source health", "secondary") + button("navigate-signals", "Discover sources", "primary")) +
    (responses[0].error ? `<div class="inline-error">Sources could not be loaded: ${esc(responses[0].error)}</div>` : "") + healthError +
    `<div class="source-summary"><span>${sources.length} sources</span><span>${sources.filter(function (item) { return item.status === "approved" && item.is_active; }).length} approved and active</span><span>${sources.filter(function (item) { return item.status === "pending_review"; }).length} awaiting review</span></div>` +
    `<div class="content-grid"><div>${panel("Company sources", "Only approved and active sources are eligible for collection.", rows || empty("No sources yet", "Add a source or discover candidates for review."))}<div class="monitoring-section-gap"></div>${panel("Source health history", "Past checks are preserved, including checks for inactive sources.", historyPanel)}</div>
    <section class="surface-card"><h2 class="section-title">Add a source</h2><p class="section-copy">New sources start pending and inactive. Approval remains a human decision.</p><form class="form-grid" data-form="source-create"><div class="field full"><label>Source name</label><input name="name" required maxlength="255"></div><div class="field full"><label>Public URL</label><input name="url" type="url" required placeholder="https://"></div><div class="field"><label>Category</label><select name="category"><option value="customers">Customers</option><option value="competitors">Competitors</option><option value="market">Market</option><option value="internal">Internal</option></select></div><div class="field"><label>Source type</label><select name="source_type">${sourceTypes.map(function (value) { return `<option value="${value}">${esc(humanize(value))}</option>`; }).join("")}</select></div><div class="field"><label>Credibility (optional)</label><input name="credibility" type="number" min="0" max="100" placeholder="Not assessed"></div><div class="field full"><label>Why this source is relevant</label><textarea name="reason"></textarea></div><div class="form-actions"><button class="button button-primary" type="submit">Add for review</button></div></form></section></div>`;
}

async function intelligencePage() {
  const token = state.renderToken, companyId = state.companyId, pageSize = 50;
  if (!companyId) { root.innerHTML = heading("Intelligence", "Evidence-linked company intelligence.") + emptyCompany(); return; }
  const params = new URLSearchParams({ limit: String(pageSize + 1), offset: String(state.intelligenceOffset) });
  Object.keys(state.filters).forEach(function (key) { if (state.filters[key]) params.set(key, state.filters[key]); });
  const values = await Promise.all([
    api("/companies/" + encodeURIComponent(companyId) + "/intelligence/records?" + params.toString()),
    api("/companies/" + encodeURIComponent(companyId) + "/sources").catch(function () { return []; })
  ]);
  if (token !== state.renderToken || companyId !== state.companyId) return;
  const allRecords = values[0], sources = values[1], hasNext = allRecords.length > pageSize;
  const records = allRecords.slice(0, pageSize), sourceNames = new Map(sources.map(function (item) { return [String(item.id), item.name]; }));
  const cards = records.map(function (record) {
    const sourceName = record.source_name || sourceNames.get(String(record.source_id)) || "Source #" + record.source_id;
    const background = record.information_type === "baseline" || record.novelty_status === "general_company_information";
    const summary = record.event_summary || (background
      ? "Company background; this page is not classified as a new development."
      : record.analysis_explanation || "Available evidence is not sufficient to assess this as a distinct development.");
    const cssClass = String(record.intelligence_classification || "unknown").toLowerCase().replace(/[^a-z0-9_-]/g, "-");
    const evidenceUrl = safeUrl(record.evidence_url);
    const score = record.strategic_relevance_score == null ? "" : `<span class="intel-score">Relevance <strong>${esc(record.strategic_relevance_score)}/100</strong></span>`;
    const secondary = [
      record.novelty_status && record.novelty_status !== "unknown" ? ["Information status", humanize(record.novelty_status)] : null,
      record.business_area ? ["Business area", record.business_area] : null,
      record.evidence_strength && record.evidence_strength !== "unknown" ? ["Evidence strength", humanize(record.evidence_strength)] : null,
      record.source_type && record.source_type !== "unspecified" ? ["Source type", humanize(record.source_type)] : null,
      record.source_credibility == null ? null : ["Source credibility", record.source_credibility + "/100"],
      record.recency_score == null ? null : ["Publication-date recency", record.recency_score + "/100"],
      record.business_impact_level && record.business_impact_level !== "unknown" ? ["Business impact", humanize(record.business_impact_level)] : null,
      record.urgency_level && record.urgency_level !== "unknown" ? ["Urgency", humanize(record.urgency_level)] : null,
      record.analysis_explanation ? ["Analysis", record.analysis_explanation] : null,
      record.recommended_action ? ["Management consideration", record.recommended_action] : null
    ].filter(Boolean).map(function (pair) { return `<div class="intel-detail-row"><dt>${esc(pair[0])}</dt><dd>${esc(pair[1])}</dd></div>`; }).join("");
    return `<article class="record-card intelligence-card intelligence-${cssClass}" data-searchable data-intel-search="${esc((record.title + " " + sourceName + " " + record.category + " " + summary).toLowerCase())}">
      <div class="intel-card-heading"><div><h3>${esc(record.title || "Untitled record")}</h3><div class="intel-source-line"><strong>${esc(sourceName)}</strong><span>Discovered ${esc(date(record.discovered_at))}</span>${record.published_at ? `<span>Published ${esc(date(record.published_at))}</span>` : ""}</div></div>${score}</div>
      <div class="intel-badges">${badge(record.category, "blue")}${badge(record.intelligence_classification, null, true)}${badge(record.verification_status, null, true)}${badge(record.information_type, "muted", true)}</div>
      <p class="intel-why">${esc(summary)}</p>
      <details class="intel-evidence"><summary>Evidence details</summary><dl class="intel-detail-list">
        <div class="intel-detail-row"><dt>Source</dt><dd>${esc(sourceName)} <span class="muted-inline">(source #${esc(record.source_id)})</span></dd></div>
        <div class="intel-detail-row"><dt>Original URL</dt><dd>${evidenceUrl ? `<a href="${esc(evidenceUrl)}" target="_blank" rel="noreferrer">View evidence</a>` : "Unavailable"}</dd></div>
        <div class="intel-detail-row"><dt>Original extracted content</dt><dd class="intel-original-content">${esc(record.content || "No content was saved.")}</dd></div>
        ${record.published_at ? `<div class="intel-detail-row"><dt>Publication date</dt><dd>${esc(date(record.published_at, true))}</dd></div>` : ""}
        <div class="intel-detail-row"><dt>Discovery date</dt><dd>${esc(date(record.discovered_at, true))}</dd></div>
        <div class="intel-detail-row"><dt>Verification</dt><dd>${esc(humanize(record.verification_status))}</dd></div>${secondary}
      </dl></details></article>`;
  }).join("");
  const makeOptions = function (items, selected) { return items.map(function (item) {
    return `<option value="${esc(item)}" ${selected === item ? "selected" : ""}>${esc(humanize(item))}</option>`;
  }).join(""); };
  root.innerHTML = heading("Intelligence", "Review evidence, understand its relevance, and open the original source.",
    button("analyze", "Re-analyze", "secondary") + button("collect", "Collect approved sources", "primary")) +
    panel("Find intelligence", "Filters apply to saved records; search narrows the current page.",
      `<form class="filter-row" data-form="filters">
        <div class="field"><label>Source category</label><select name="category"><option value="">All categories</option>${makeOptions(["customers", "competitors", "market", "internal"], state.filters.category)}</select></div>
        <div class="field"><label>Classification</label><select name="classification"><option value="">All classifications</option>${makeOptions(["opportunity", "threat", "neutral", "unknown"], state.filters.classification)}</select></div>
        <div class="field"><label>Verification</label><select name="verification_status"><option value="">All</option><option value="verified" ${state.filters.verification_status === "verified" ? "selected" : ""}>Verified</option><option value="unverified" ${state.filters.verification_status === "unverified" ? "selected" : ""}>Unverified</option></select></div>
        <div class="field"><label>Information type</label><select name="information_type"><option value="">All</option>${makeOptions(["baseline", "development", "unknown"], state.filters.information_type)}</select></div>
        <div class="field"><label>Urgency</label><select name="urgency_level"><option value="">All</option>${makeOptions(["high", "medium", "low", "unknown"], state.filters.urgency_level)}</select></div>
        <div class="field"><label>Minimum relevance</label><input name="minimum_relevance" type="number" min="0" max="100" value="${esc(state.filters.minimum_relevance)}"></div>
        <div class="field"><label>Discovered after</label><input name="discovered_after" type="date" value="${esc(state.filters.discovered_after)}"></div>
        <div class="field"><label>Discovered before</label><input name="discovered_before" type="date" value="${esc(state.filters.discovered_before)}"></div>
        <div class="field"><label>Sort by</label><select name="sort_by">${[["discovered_at", "Discovery date"], ["published_at", "Publication date"], ["relevance", "Strategic relevance"], ["recency", "Publication recency"]].map(function (item) { return `<option value="${item[0]}" ${state.filters.sort_by === item[0] ? "selected" : ""}>${item[1]}</option>`; }).join("")}</select></div>
        <div class="field"><label>Order</label><select name="sort_order"><option value="desc" ${state.filters.sort_order === "desc" ? "selected" : ""}>Newest or highest first</option><option value="asc" ${state.filters.sort_order === "asc" ? "selected" : ""}>Oldest or lowest first</option></select></div>
        <button class="button button-secondary button-small" type="submit">Apply filters</button><button class="button button-quiet button-small" type="button" data-action="clear-filters">Clear</button>
      </form><div class="intel-search"><label for="intel-search-input">Search this page</label><input id="intel-search-input" type="search" placeholder="Title, source or summary" value="${esc(state.intelligenceSearch || "")}"></div>`) +
    `<div class="intel-results">${records.length ? cards : empty("No matching evidence", "Try different filters or collect from approved and active sources.")}</div>
    <div class="record-actions">${button("intelligence-previous", "Previous", "secondary", state.intelligenceOffset === 0 ? "disabled" : "")}<span class="tag">Page ${Math.floor(state.intelligenceOffset / pageSize) + 1}</span>${button("intelligence-next", "Next", "secondary", hasNext ? "" : "disabled")}</div>`;
  applyIntelligenceSearch();
}

async function monitoringPage() {
  const token = state.renderToken, companyId = state.companyId, pageSize = 50;
  if (!companyId) { root.innerHTML = heading("Monitoring", "Review collection history and scheduled checks.") + emptyCompany(); return; }
  const values = await Promise.all([
    api("/companies/" + encodeURIComponent(companyId) + "/monitoring/runs?limit=" + (pageSize + 1) + "&offset=" + state.monitoringOffset).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api("/monitoring/scheduler/status").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api("/companies/" + encodeURIComponent(companyId) + "/sources/portfolio-audits?limit=5&offset=0").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; })
  ]);
  if (token !== state.renderToken || companyId !== state.companyId) return;
  const runs = values[0].data || [], hasNext = runs.length > pageSize, schedule = values[1].data;
  const monthly = schedule && schedule.monthly_source_health_audit;
  const weekly = schedule && schedule.schedule;
  const visibleRuns = runs.slice(0, pageSize);
  const runRows = visibleRuns.map(function (run) {
    return `<button class="monitoring-run" data-searchable data-action="run-detail" data-id="${run.id}" aria-label="View ${esc(humanize(run.status))} ${esc(humanize(run.run_type))} run from ${esc(date(run.started_at, true))}">
      <div><h3>${esc(humanize(run.run_type))}</h3><p>${esc(date(run.started_at, true))}</p></div>
      <div class="monitoring-stats"><span>${esc(run.sources_checked)} sources</span><span>${esc(run.pages_collected)} pages</span><span>${esc(run.new_records_created)} new</span><span>${esc(run.duplicates_skipped)} duplicates</span><span>${esc(run.failure_count)} failures</span></div>
      ${badge(run.status)}</button>`;
  }).join("");
  let selected = "";
  if (state.monitoringDetail && state.monitoringDetail.company_id === Number(companyId)) {
    const results = (state.monitoringDetail.source_results || []).map(function (result) {
      const failure = result.status !== "completed";
      return `<article class="monitoring-source-result"><div class="monitoring-source-result-head"><strong>${esc(result.source_name)}</strong>${badge(result.status)}</div>
        <p>${esc(result.pages_checked)} pages checked <span>&middot;</span> ${esc(result.new_records_created)} new records</p>
        ${(result.details || []).length ? `<ul class="monitoring-failures">${result.details.map(function (detail) { return `<li>${esc(detail)}</li>`; }).join("")}</ul>` : (failure ? '<p class="muted-inline">No additional failure details were saved.</p>' : "")}</article>`;
    }).join("");
    selected = `<div class="monitoring-detail-panel"><section class="surface-card"><div class="section-heading-row"><div><h2 class="section-title">Run details</h2><p class="section-copy">${esc(humanize(state.monitoringDetail.run_type))} &middot; ${esc(date(state.monitoringDetail.started_at, true))}</p></div>${badge(state.monitoringDetail.status)}</div>
      <div class="monitoring-detail-stats"><span>${esc(state.monitoringDetail.sources_checked)} sources checked</span><span>${esc(state.monitoringDetail.pages_collected)} pages</span><span>${esc(state.monitoringDetail.new_records_created)} new records</span><span>${esc(state.monitoringDetail.duplicates_skipped)} duplicates skipped</span><span>${esc(state.monitoringDetail.failure_count)} failures</span></div>
      <div class="monitoring-source-results">${results || empty("No source outcomes", "No per-source results were recorded for this run.")}</div></section></div>`;
  }
  const portfolioRuns = values[2].data || [];
  const portfolioHistory = values[2].error
    ? `<div class="inline-error">Source portfolio history could not be loaded: ${esc(values[2].error)}</div>`
    : portfolioRuns.length ? portfolioRuns.map(function (audit) {
      const report = audit.report || {};
      const recommendations = (report.recommendations || []).map(function (item) {
        const subject = item.source_id ? `Source #${item.source_id}: ` : "";
        return `<li><strong>Recommendation</strong><span>${esc(subject + (item.reason || humanize(item.type)))}</span></li>`;
      }).join("");
      const failures = (audit.errors || []).map(function (error) { return `<li>${esc(error)}</li>`; }).join("");
      const sources = (report.sources || []).map(function (source) {
        return `<tr><td>${esc(source.name)}</td><td>${esc(humanize(source.category))}</td><td>${esc(humanize(source.health_status || "not_checked"))}</td><td>${source.http_status_code == null ? "&mdash;" : esc(source.http_status_code)}</td><td>${source.duplicate_of_source_id ? `Duplicate of #${esc(source.duplicate_of_source_id)}` : "&mdash;"}</td><td>${source.relevance_review_recommended || source.declining_relevance ? "Review recommended" : "&mdash;"}</td></tr>`;
      }).join("");
      return `<article class="portfolio-audit-card"><details>
        <summary><span class="portfolio-audit-title"><strong>Source portfolio review</strong><time>${esc(date(audit.audited_at, true))}</time></span>${badge(audit.status)}<span class="portfolio-audit-count">${esc(audit.sources_reviewed)} reviewed</span></summary>
        <div class="portfolio-audit-content"><div class="monitoring-detail-stats"><span>${esc(audit.duplicates_found)} duplicates</span><span>${esc(audit.inactive_sources)} inactive</span><span>${esc(audit.unhealthy_sources)} unhealthy</span><span>${esc(audit.new_sources_since_previous)} new since last review</span><span>${esc(audit.relevance_review_count)} relevance flags</span></div>
          <p class="section-copy">Recommendations are prompts for review. They do not mean sources were added, removed, or changed.</p>
          ${recommendations ? `<ul class="audit-recommendations">${recommendations}</ul>` : '<p class="muted-inline">No recommendations were recorded.</p>'}
          ${failures ? `<div class="inline-error"><strong>Audit errors</strong><ul>${failures}</ul></div>` : ""}
          ${sources ? `<details class="audit-source-table"><summary>Source-level results (${(report.sources || []).length})</summary><div class="table-scroll"><table><thead><tr><th>Source</th><th>Category</th><th>Availability</th><th>HTTP</th><th>Duplicate</th><th>Review</th></tr></thead><tbody>${sources}</tbody></table></div></details>` : ""}
        </div></details></article>`;
    }).join("") : empty("No portfolio reviews recorded", "The first report will appear after a monthly portfolio audit runs.");
  const schedulerPanel = values[1].error
    ? `<div class="inline-error">Schedule information unavailable: ${esc(values[1].error)}</div>${button("refresh-scheduler", "Retry", "secondary")}`
    : `<div class="schedule-card"><div><span class="schedule-label">Weekly collection</span><strong>${esc(formatSchedule(weekly, false))}</strong><small>Next run: ${esc(scheduledDate(schedule.next_run_time, weekly && weekly.timezone))}</small></div>${badge(schedule.running ? "Scheduler active" : "Scheduler stopped", schedule.running ? "green" : "muted")}</div>
      <div class="schedule-card"><div><span class="schedule-label">Monthly source-health audit</span><strong>${esc(formatSchedule(monthly && monthly.schedule, true))}</strong><small>Next run: ${esc(scheduledDate(monthly && monthly.next_run_time, monthly && monthly.schedule && monthly.schedule.timezone))}</small></div>${badge(monthly && monthly.running ? "Scheduler active" : "Scheduler stopped", monthly && monthly.running ? "green" : "muted")}</div>
      <p class="muted-inline">A registered schedule reports configuration; it does not confirm that a scheduled run has completed.</p>`;
  root.innerHTML = heading("Monitoring", "Review collection outcomes, source availability, and scheduled work.", button("refresh-scheduler", "Refresh", "secondary")) +
    panel("Scheduled operations", "Schedule and next-run times use the configured timezone.", schedulerPanel) +
    '<div class="monitoring-section-gap"></div>' + panel("Source portfolio reviews", "Health, duplicate, coverage, and relevance findings are retained for review.", portfolioHistory) +
    '<div class="monitoring-section-gap"></div>' + panel("Collection history", "Partial and failed runs remain visible with their source-level outcomes.",
      values[0].error ? `<div class="inline-error">Monitoring history unavailable: ${esc(values[0].error)}</div>` : (runRows || empty("No monitoring history", "History appears after a collection run."))) +
    `<div class="record-actions">${button("monitoring-previous", "Previous", "secondary", state.monitoringOffset === 0 ? "disabled" : "")}<span class="tag">Page ${Math.floor(state.monitoringOffset / pageSize) + 1}</span>${button("monitoring-next", "Next", "secondary", hasNext ? "" : "disabled")}</div>${selected}`;
}

async function briefsPage() {
  const renderToken = state.renderToken, companyId = state.companyId;
  if (!companyId) { root.innerHTML = heading("Executive Briefs", "Evidence-linked executive reporting.") + emptyCompany(); return; }
  const result = await Promise.all([
    api(cpath("/briefs")).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    companyDetail().then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; })
  ]);
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  if (result[0].error) {
    root.innerHTML = heading("Executive Briefs", "Saved evidence-linked reports for this company.") + `<div class="inline-error">Brief history could not be loaded: ${esc(result[0].error)}</div>${button("refresh", "Retry", "secondary")}`;
    return;
  }
  const briefs = result[0].data || [], company = result[1].data;
  if (state.selectedBrief && !briefs.some(function (brief) { return brief.id === state.selectedBrief.id; })) state.selectedBrief = null;
  let selectionError = null;
  if (!state.selectedBrief && briefs.length) {
    try { state.selectedBrief = await api("/companies/" + encodeURIComponent(companyId) + "/briefs/" + briefs[0].id); }
    catch (error) { selectionError = error.message; }
    if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  }
  const history = briefs.map(function (brief) {
    const selected = state.selectedBrief && state.selectedBrief.id === brief.id;
    return `<button class="brief-history-item ${selected ? "selected" : ""}" data-action="open-brief" data-id="${brief.id}" aria-current="${selected ? "true" : "false"}">
      <strong>${esc(date(brief.generated_at, true))}</strong><span>${esc(brief.record_count)} evidence items</span>
      <small>${esc(date(brief.reporting_period_start))} to ${esc(date(brief.reporting_period_end))}</small>${selected ? '<span class="brief-selected-label">Selected</span>' : ""}</button>`;
  }).join("");
  const selected = state.selectedBrief;
  const report = selectionError
    ? `<div class="inline-error">The latest saved brief could not be opened: ${esc(selectionError)}</div>`
    : selected ? `<div class="brief-report-heading"><div><span class="eyebrow">${esc(company && company.name || "Selected company")}</span><h2>Executive intelligence brief</h2><p>Reporting period: ${esc(date(selected.reporting_period_start))} to ${esc(date(selected.reporting_period_end))}</p></div><div class="brief-report-generated"><span>Generated</span><strong>${esc(date(selected.generated_at, true))}</strong>${badge(selected.content.data_status, selected.content.data_status === "sufficient" ? "green" : "amber")}</div></div>
      <div class="brief-interpretation-note">Evidence excerpts describe what the saved sources contain. Analysis and recommended actions are Signal Stack interpretations linked to those records.</div>
      <div class="notice ${selected.content.data_status === "sufficient" ? "success" : "warning"}">${esc(selected.content.data_note || "Evidence status is not available.")}</div>${briefHtml(selected.content)}`
    : empty("No saved briefs yet", "Generate a brief from intelligence records already collected for this company.");
  root.innerHTML = heading("Executive Briefs", "Company-specific reports built only from saved intelligence evidence.") +
    `<form class="brief-generate-form" data-form="brief-generate"><div class="brief-period-copy"><strong>Reporting period</strong><span>Choose both dates or leave both blank to use the default period.</span></div><div class="field"><label>Start date</label><input type="date" name="reporting_period_start"></div><div class="field"><label>End date</label><input type="date" name="reporting_period_end"></div><button class="button button-primary" type="submit">Generate brief</button></form>` +
    `<div class="brief-library-layout"><main class="brief-report-panel">${report}</main><aside class="brief-history-panel">${panel("Brief history", `${esc(company && company.name || "Selected company")} &middot; ${briefs.length} saved`, history || empty("No brief history", "Generated reports will be saved here."))}</aside></div>`;
}

function briefItemHtml(item, sectionName) {
  if (sectionName === "Recommended actions") {
    return `<article class="brief-item-card"><h4>${esc(item.action || "Management consideration")}</h4><p>${esc(item.rationale || "")}</p><div class="brief-item-meta">Record #${esc(item.record_id)} &middot; ${esc(humanize(item.verification_status))}</div><a href="${esc(safeUrl(item.evidence_url))}" target="_blank" rel="noreferrer">View supporting evidence</a></article>`;
  }
  const title = item.title || item.source_name || "Evidence item";
  const status = item.information_type === "baseline" ? "Company background" : item.novelty_status ? humanize(item.novelty_status) : "";
  return `<article class="brief-item-card"><h4>${esc(title)}</h4><div class="brief-item-meta">${esc(item.source_name || "Source #" + item.source_id)}${item.published_at ? ` &middot; Published ${esc(date(item.published_at))}` : ""} &middot; Discovered ${esc(date(item.discovered_at))}</div>
    <div class="brief-item-badges">${badge(item.category, "blue")}${badge(item.classification, null, true)}${badge(item.verification_status, null, true)}${status ? badge(status, "muted") : ""}${item.strategic_relevance_score == null ? "" : `<span class="intel-score">Relevance ${esc(item.strategic_relevance_score)}/100</span>`}</div>
    ${item.event_summary ? `<p class="brief-event-summary">${esc(item.event_summary)}</p>` : ""}${item.evidence_excerpt ? `<p class="brief-evidence-excerpt">${esc(item.evidence_excerpt)}</p>` : ""}
    <details><summary>Analysis and evidence</summary><p>${esc(item.analysis_explanation || "No additional analysis was recorded.")}</p>${item.rank_explanation ? `<p>${esc(item.rank_explanation)}</p>` : ""}${item.evidence_url ? `<a href="${esc(safeUrl(item.evidence_url))}" target="_blank" rel="noreferrer">View evidence &middot; record #${esc(item.record_id)}</a>` : ""}</details></article>`;
}

function briefHtml(content) {
  const sections = [
    ["Executive summary", content.executive_summary], ["Top signals", content.top_signals || []],
    ["Customer signals", content.customer_intelligence], ["Competitor intelligence", content.competitor_intelligence],
    ["Market intelligence", content.market_intelligence], ["Internal intelligence", content.internal_intelligence],
    ["Opportunities", content.opportunities], ["Risks and threats", content.threats_and_risks],
    ["Recommended actions", content.recommended_actions], ["Watch list", content.watch_list]
  ];
  const bodies = sections.map(function (section) {
    const value = section[1];
    let body;
    if (!Array.isArray(value)) body = `<p class="brief-summary-text">${esc(value || "No summary was recorded.")}</p>`;
    else if (!value.length) body = `<p class="brief-section-empty">${["Opportunities", "Risks and threats", "Recommended actions"].includes(section[0]) ? "No evidence-supported items for this period." : "No items were available in this section for the reporting period."}</p>`;
    else body = value.map(function (item) { return briefItemHtml(item, section[0]); }).join("");
    return `<section class="brief-section"><h3>${esc(section[0])}<span>${Array.isArray(value) ? value.length : ""}</span></h3>${body}</section>`;
  }).join("");
  const appendix = (content.source_appendix || []).map(function (item) {
    return `<article class="brief-appendix-item"><strong>${esc(item.source_name)}</strong><span>${esc(humanize(item.source_category))} &middot; ${esc(humanize(item.verification_status))}</span><div>${item.source_url ? `<a href="${esc(safeUrl(item.source_url))}" target="_blank" rel="noreferrer">Source page</a>` : ""} ${item.evidence_url ? `<a href="${esc(safeUrl(item.evidence_url))}" target="_blank" rel="noreferrer">Evidence item #${esc(item.record_id)}</a>` : ""}</div>${item.last_checked_at ? `<small>Last checked ${esc(date(item.last_checked_at, true))} &middot; ${esc(humanize(item.latest_availability_status || "not_checked"))}</small>` : ""}</article>`;
  }).join("");
  const profiles = (content.competitor_profiles || []).map(function (item) {
    const evidence = (item.evidence || []).map(function (fact) { return `<details class="brief-profile-evidence"><summary>${esc(humanize(fact.field_name))} evidence</summary><p>${esc(fact.excerpt || "")}</p><a href="${esc(safeUrl(fact.url))}" target="_blank" rel="noreferrer">View evidence source</a></details>`; }).join("");
    return `<article class="brief-item-card"><h4>${esc(item.name)}</h4><div class="brief-item-meta">${esc(humanize(item.relationship_type))} &middot; ${esc(humanize(item.verification_status))} &middot; ${esc(humanize(item.review_status))}</div><p>${esc(item.relevance_reason || "")}</p><a href="${esc(safeUrl(item.official_website))}" target="_blank" rel="noreferrer">Company website</a>${evidence}</article>`;
  }).join("");
  return `<div class="brief-content">${bodies}<section class="brief-section"><h3>Competitor profiles</h3>${profiles || '<p class="brief-section-empty">No competitor profiles were included.</p>'}</section><section class="brief-section"><h3>Source appendix <span>${(content.source_appendix || []).length}</span></h3>${appendix || '<p class="brief-section-empty">No sources were referenced in this report.</p>'}</section></div>`;
}

async function settingsPage() {
  const renderToken = state.renderToken, companyId = state.companyId;
  const values = await Promise.all([
    api("/health").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    api("/monitoring/scheduler/status").then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }),
    companyId ? api("/companies/" + encodeURIComponent(companyId)).then(function (data) { return { data: data }; }, function (error) { return { error: error.message }; }) : Promise.resolve({ data: null })
  ]);
  if (renderToken !== state.renderToken || companyId !== state.companyId) return;
  state.company = values[2].data;
  const health = values[0].data, scheduler = values[1].data;
  const monthly = scheduler && scheduler.monthly_source_health_audit;
  const systemStatus = health ? (health.status === "healthy" ? badge("healthy", "green") : badge(health.status, "red")) : badge("unavailable", "red");
  const statusError = values[0].error ? `<div class="inline-error">API health could not be confirmed: ${esc(values[0].error)} ${button("refresh", "Retry", "secondary")}</div>` : "";
  const schedulerError = values[1].error ? `<div class="inline-error">Schedule information is unavailable: ${esc(values[1].error)} ${button("refresh-scheduler", "Retry", "secondary")}</div>` : "";
  const companyError = values[2].error ? `<div class="inline-error">Selected company details could not be loaded: ${esc(values[2].error)}</div>` : "";
  root.innerHTML = heading("Settings", "System health, scheduled work, and the selected company.", button("refresh", "Refresh status", "secondary")) + statusError + schedulerError + companyError +
    `<div class="content-grid settings-layout"><div>${panel("System health", "Current response from the health endpoint.",
      `<div class="settings-row"><span>API</span>${systemStatus}</div><div class="settings-row"><span>Application</span><strong>${esc(health && health.application || "Unavailable")}</strong></div>
       <div class="settings-row"><span>Data handling</span><strong>Local database</strong></div><div class="settings-row"><span>Research access</span><strong>Public pages only; access rules respected</strong></div>
       <div class="settings-row"><span>API documentation</span><a class="settings-secondary-link" href="/docs" target="_blank" rel="noreferrer">Open reference</a></div>`)}
      <div class="monitoring-section-gap"></div>${panel("Access principles", "Signal Stack preserves evidence and honors website restrictions.",
      '<div class="settings-row"><span>Robots rules</span><strong>Respected</strong></div><div class="settings-row"><span>Restricted pages</span><strong>Not bypassed</strong></div><div class="settings-row"><span>AI processing</span><strong>Local rules-based analysis</strong></div>')}</div>
      <div>${panel("Scheduled operations", "Registered schedules and next run times. Registration does not confirm a completed run.",
      scheduler ? `<div class="schedule-card"><div><span class="schedule-label">Weekly intelligence collection</span><strong>${esc(formatSchedule(scheduler.schedule, false))}</strong><small>Next scheduled run: ${esc(scheduledDate(scheduler.next_run_time, scheduler.schedule && scheduler.schedule.timezone))}</small></div>${badge(scheduler.running ? "Scheduler active" : "Scheduler stopped", scheduler.running ? "green" : "muted")}</div>
        <div class="schedule-card"><div><span class="schedule-label">Monthly source-health audit</span><strong>${esc(formatSchedule(monthly && monthly.schedule, true))}</strong><small>Next scheduled run: ${esc(scheduledDate(monthly && monthly.next_run_time, monthly && monthly.schedule && monthly.schedule.timezone))}</small></div>${badge(monthly && monthly.running ? "Scheduler active" : "Scheduler stopped", monthly && monthly.running ? "green" : "muted")}</div>` : '<p class="section-copy">No scheduler state is available.</p>')}
      ${state.company ? `<div class="monitoring-section-gap"></div>${panel("Selected company", "Company-specific pages use this workspace selection.",
        `<div class="settings-row"><span>Company</span><strong>${esc(state.company.name)}</strong></div><div class="settings-row"><span>Industry</span><strong>${esc(state.company.industry || "Not provided")}</strong></div>`)}` : '<div class="notice">Select a company to view company-specific settings.</div>'}</div></div>`;
}

async function mutate(buttonEl, path, options, success, shouldRender) {
  if (buttonEl) buttonEl.disabled = true;
  try {
    const result = await api(path, options);
    if (success) toast(success);
    if (shouldRender !== false) await render();
    return result;
  } catch (error) { toast(error.message, true); }
  finally { if (buttonEl && buttonEl.isConnected) buttonEl.disabled = false; }
}

async function submitForm(event) {
  const form = event.target.closest("form[data-form]");
  if (!form) return;
  event.preventDefault();
  const values = new FormData(form), kind = form.dataset.form;
  if (kind === "company-create") {
    const created = await mutate(form.querySelector("[type=submit]"), "/companies", {
      method: "POST", body: { name: values.get("name"), website: values.get("website") }
    }, "Company registered.", false);
    if (!created) return;
    switchCompany(String(created.id));
    state.companies = await api("/companies?limit=200&offset=0");
    populateCompanies(); navigate("overview");
  }
  if (kind === "company-update") {
    const payload = {};
    ["name", "website", "industry", "description", "business_context", "products_and_services", "target_customers", "geographic_presence"].forEach(function (key) {
      const input = form.elements.namedItem(key);
      if (input) payload[key] = input.value || (key === "website" ? null : "");
    });
    await mutate(form.querySelector("[type=submit]"), cpath(""), { method: "PATCH", body: payload }, "Company context saved.");
  }
  if (kind === "competitor-create") {
    const product = String(values.get("products_and_services") || "").trim();
    const evidenceUrl = String(values.get("evidence_url") || "").trim();
    const excerpt = String(values.get("evidence_excerpt") || "").trim();
    if (Boolean(product) !== Boolean(evidenceUrl && excerpt)) {
      toast("Provide the products/services claim together with its evidence URL and excerpt, or leave all three blank.", true);
      return;
    }
    const sourceId = String(values.get("source_id") || "").trim();
    const body = {
      name: values.get("name"), official_website: values.get("official_website"),
      relationship_type: values.get("relationship_type"),
      relevance_reason: values.get("relevance_reason"),
      source_id: sourceId ? Number(sourceId) : null,
      evidence: product ? [{ field_name: "products_and_services", url: evidenceUrl, excerpt: excerpt, evidence_type: "official_company" }] : []
    };
    if (product) body.products_and_services = product;
    const companyId = state.companyId;
    const result = await mutate(form.querySelector("[type=submit]"), "/companies/" + encodeURIComponent(companyId) + "/competitors", { method: "POST", body: body }, "Competitor profile saved for review.", false);
    if (result && companyId === state.companyId) await render();
  }
  if (kind === "competitor-edit") {
    const body = {
      relevance_reason: values.get("relevance_reason"),
      relationship_type: values.get("relationship_type"),
      review_status: values.get("review_status")
    };
    const companyId = state.companyId;
    const result = await mutate(form.querySelector("[type=submit]"), "/companies/" + encodeURIComponent(companyId) + "/competitors/" + form.dataset.id, { method: "PATCH", body: body }, "Competitor profile updated; prior version retained.", false);
    if (result && companyId === state.companyId) { state.editingCompetitorId = null; await render(); }
  }
  if (kind === "interview-company-details") {
    const setup = state.interviewSetup;
    if (!setup || setup.busy) return;
    const details = {
      name: String(values.get("name") || "").trim(),
      website: String(values.get("website") || "").trim(),
      industry: String(values.get("industry") || "").trim(),
      description: String(values.get("description") || "").trim(),
      products_and_services: String(values.get("products_and_services") || "").trim(),
      target_customers: String(values.get("target_customers") || "").trim(),
      geographic_presence: String(values.get("geographic_presence") || "").trim()
    };
    if (!details.name || !details.website) { setup.error = "Company name and website are required."; await render(); return; }
    try {
      const parsedWebsite = new URL(details.website);
      if (parsedWebsite.protocol !== "http:" && parsedWebsite.protocol !== "https:") throw new Error("Use a valid HTTP or HTTPS company website.");
    } catch (_) { setup.error = "Enter a valid company website URL beginning with http:// or https://."; await render(); return; }

    setup.busy = true; setup.error = null; setup.details = details;
    await render();
    try {
      let companyId = setup.companyId === "new" ? null : String(setup.companyId);
      let existing = setup.company;
      if (companyId == null) {
        const companies = await listAllCompanies();
        const nameKey = normalizeCompanyName(details.name), websiteKey = normalizeCompanyWebsite(details.website);
        const duplicate = companies.find(function (company) {
          return normalizeCompanyName(company.name) === nameKey || normalizeCompanyWebsite(company.website) === websiteKey;
        });
        if (duplicate) {
          companyId = String(duplicate.id);
          existing = await api("/companies/" + encodeURIComponent(companyId));
          setup.companyId = companyId;
          setup.loadedCompanyId = companyId;
          setup.company = existing;
          setup.baseline = companySetupValues(existing);
        }
      }

      if (companyId == null) {
        const saved = await api("/companies", { method: "POST", body: details });
        companyId = String(saved.id);
        existing = saved;
        setup.companyId = companyId;
        setup.loadedCompanyId = companyId;
        setup.company = saved;
        setup.baseline = companySetupValues(saved);
        setup.saved = true;
      } else {
        if (!existing) existing = await api("/companies/" + encodeURIComponent(companyId));
        const baseline = companySetupValues(existing);
        const patch = {};
        Object.keys(details).forEach(function (key) {
          if (details[key] !== String(baseline[key] || "")) patch[key] = details[key] || null;
        });
        if (Object.keys(patch).length) {
          await api("/companies/" + encodeURIComponent(companyId), { method: "PATCH", body: patch });
        }
        setup.saved = true;
      }

      switchCompany(companyId, true);
      setup.companyId = companyId;
      setup.details = details;
      setup.loadedCompanyId = companyId;
      const researchResult = await api("/companies/" + encodeURIComponent(companyId) + "/research", {
        method: "POST", body: { max_pages: 8 }, timeoutMs: 180000
      });
      const refreshed = await api("/companies/" + encodeURIComponent(companyId));
      setup.company = refreshed;
      setup.baseline = companySetupValues(refreshed);
      setup.researchResult = researchResult;
      setup.step = "review";
      setup.saved = true;
      state.researchResult = researchResult;
    } catch (error) {
      setup.error = error.message || "Could not save company details or complete research.";
    } finally {
      setup.busy = false;
      await render();
    }
  }
  if (kind === "source-edit") {
    const cred = values.get("credibility");
    const saved = await mutate(form.querySelector("[type=submit]"), cpath("/sources/" + form.dataset.id), { method: "PATCH", body: {
      name: values.get("name"), url: values.get("url"), category: values.get("category"), source_type: values.get("source_type"), reason: values.get("reason") || null,
      credibility: cred === "" ? null : Number(cred)
    } }, "Source updated.", false);
    if (saved) { state.editingSourceId = null; await render(); }
  }
  if (kind === "source-create") {
    const cred = values.get("credibility");
    const body = { name: values.get("name"), url: values.get("url"), category: values.get("category"), source_type: values.get("source_type"),
      reason: values.get("reason") || null, credibility: cred === "" ? null : Number(cred) };
    await mutate(form.querySelector("[type=submit]"), cpath("/sources"), { method: "POST", body: body }, "Source added for review.");
  }
  if (kind === "answer-submit") {
    const answer = String(values.get("answer") || "").trim();
    if (!answer) { toast("Enter an answer or choose Skip question.", true); return; }
    await mutate(form.querySelector("[type=submit]"), cpath("/interviews/" + state.interviewId + "/answers"),
      { method: "POST", body: { answer: answer, skip: false, request_follow_up: values.has("request_follow_up") } }, "Answer saved.");
  }
  if (kind === "answer-edit") {
    const skip = values.has("skip"), answer = String(values.get("answer") || "").trim();
    if (!skip && !answer) { toast("Enter an answer or mark it skipped.", true); return; }
    const saved = await mutate(form.querySelector("[type=submit]"), cpath("/interviews/" + state.interviewId + "/answers/" + form.dataset.id),
      { method: "PATCH", body: { answer: skip ? null : answer, skip: skip } }, "Response updated.");
    if (saved) {
      state.editingResponse = null;
      await render();
    }
  }
  if (kind === "brief-generate") {
    const start = values.get("reporting_period_start"), end = values.get("reporting_period_end");
    if (Boolean(start) !== Boolean(end)) { toast("Enter both reporting-period dates, or leave both blank.", true); return; }
    if (start && end && start > end) { toast("Reporting-period start must be on or before the end date.", true); return; }
    const body = start ? { reporting_period_start: new Date(start + "T00:00:00Z").toISOString(), reporting_period_end: new Date(end + "T23:59:59Z").toISOString() } : {};
    const companyId = state.companyId;
    const result = await mutate(form.querySelector("[type=submit]"), "/companies/" + encodeURIComponent(companyId) + "/briefs/generate", { method: "POST", body: body }, "Executive brief generated.", false);
    if (result && companyId === state.companyId) { state.selectedBrief = result; await render(); }
  }
  if (kind === "filters") {
    state.filters = { category: values.get("category") || "", classification: values.get("classification") || "", verification_status: values.get("verification_status") || "", information_type: values.get("information_type") || "", urgency_level: values.get("urgency_level") || "", minimum_relevance: values.get("minimum_relevance") || "", discovered_after: values.get("discovered_after") || "", discovered_before: values.get("discovered_before") || "", sort_by: values.get("sort_by") || "discovered_at", sort_order: values.get("sort_order") || "desc" };
    state.intelligenceOffset = 0; await render();
  }
}

async function action(buttonEl) {
  const act = buttonEl.dataset.action, id = buttonEl.dataset.id;
  if (act === "navigate") return navigate(buttonEl.dataset.view);
  if (act === "navigate-intelligence") return navigate("intelligence");
  if (act === "navigate-briefs") return navigate("briefs");
  if (act === "navigate-monitoring") return navigate("monitoring");
  if (act === "navigate-sources") return navigate("sources");
  if (act === "navigate-signals") return navigate("signals");
  if (act === "retry") return bootstrap();
  if (act === "refresh") return render();
  if (act === "refresh-scheduler") return render();
  if (act === "reassess-context") {
    const companyId = state.companyId;
    const assessment = await mutate(buttonEl, "/companies/" + encodeURIComponent(companyId) + "/context/reassess", { method: "POST" }, "Context reassessment saved.", false);
    if (assessment && companyId === state.companyId) await render();
    return;
  }
  if (act === "edit-source") { state.editingSourceId = String(id); return render(); }
  if (act === "cancel-source-edit") { state.editingSourceId = null; return render(); }
  if (act === "deactivate-source") {
    const result = await mutate(buttonEl, cpath("/sources/" + id), { method: "PATCH", body: { is_active: false } }, "Source deactivated; its history is retained.", false);
    if (result) await render();
    return;
  }
  if (act === "activate-source") {
    const result = await mutate(buttonEl, cpath("/sources/" + id), { method: "PATCH", body: { is_active: true } }, "Source activated.", false);
    if (result) await render();
    return;
  }
  if (act === "edit-competitor-profile") { state.editingCompetitorId = String(id); return render(); }
  if (act === "cancel-competitor-edit") { state.editingCompetitorId = null; return render(); }
  if (act === "review-competitor-profile" || act === "deactivate-competitor-profile") {
    const reviewStatus = act === "review-competitor-profile" ? "reviewed" : "inactive";
    const companyId = state.companyId;
    const result = await mutate(buttonEl, "/companies/" + encodeURIComponent(companyId) + "/competitors/" + id, { method: "PATCH", body: { review_status: reviewStatus } }, reviewStatus === "inactive" ? "Profile marked inactive; history is preserved." : "Profile marked reviewed.", false);
    if (result && companyId === state.companyId) await render();
    return;
  }
  if (act === "intelligence-previous") { state.intelligenceOffset = Math.max(0, state.intelligenceOffset - 50); return render(); }
  if (act === "intelligence-next") { state.intelligenceOffset += 50; return render(); }
  if (act === "monitoring-previous") { state.monitoringOffset = Math.max(0, state.monitoringOffset - 50); return render(); }
  if (act === "monitoring-next") { state.monitoringOffset += 50; return render(); }
  if (act === "focus-create-company") {
    document.getElementById("company-create-card").scrollIntoView({ behavior: "smooth", block: "center" });
    document.querySelector('[name="name"]')?.focus();
  }
  if (act === "select-company") {
    switchCompany(String(id));
    await render(); toast("Company workspace switched.");
  }
  if (act === "open-interview-setup") {
    state.interviewError = null;
    state.interviewSetup = {
      companyId: state.companyId || "new", loadedCompanyId: null, company: null,
      details: null, baseline: null, step: "details", error: null, busy: false,
      saved: false, researchResult: null
    };
    return render();
  }
  if (act === "cancel-interview-setup") { state.interviewSetup = null; return render(); }
  if (act === "back-to-interview-details") {
    if (state.interviewSetup) state.interviewSetup.step = "details";
    return render();
  }
  if (act === "research-company") {
    const companyId = state.companyId;
    const result = await mutate(buttonEl, "/companies/" + encodeURIComponent(companyId) + "/research", { method: "POST", body: { max_pages: 8 }, timeoutMs: 180000 }, "Company research finished.", false);
    if (result && companyId === state.companyId) { state.researchResult = result; await render(); }
    return;
  }
  if (act === "start-reviewed-interview") {
    const setup = state.interviewSetup;
    if (!setup || setup.step !== "review" || !setup.researchResult || !setup.companyId || setup.busy || state.interviewCreating) return;
    const companyId = String(setup.companyId);
    state.interviewCreating = true;
    setup.error = null;
    await render();
    try {
      const created = await api("/companies/" + encodeURIComponent(companyId) + "/interviews", { method: "POST" });
      if (!created || created.id == null) throw new Error("The API response did not include the new interview ID.");
      if (companyId !== state.companyId) return;
      state.interviewId = created.id;
      state.interviewSetup = null;
      state.interviewError = null;
      await render();
      if (!created.current_question || !created.progress || created.progress.total_questions !== 10) {
        state.interviewError = "Interview was created, but its first question or 10-question progress was missing from the API response.";
        await render();
      } else toast("Interview started. Progress: 0/10.");
    } catch (error) {
      setup.error = "Interview could not be created: " + error.message;
      await render();
    } finally {
      state.interviewCreating = false;
    }
    return;
  }
  if (act === "select-interview") {
    state.interviewId = String(id);
    state.editingResponse = null;
    state.interviewError = null;
    return render();
  }
  if (act === "cancel-answer-edit") {
    state.editingResponse = null;
    return render();
  }
  if (act === "skip-question") return mutate(buttonEl, cpath("/interviews/" + state.interviewId + "/answers"),
    { method: "POST", body: { answer: null, skip: true, request_follow_up: false } }, "Question skipped.");
  if (act === "confidential-answer") return mutate(buttonEl, cpath("/interviews/" + state.interviewId + "/answers"),
    { method: "POST", body: { answer: "Confidential; prefer not to share.", skip: false, request_follow_up: false } }, "Response marked confidential.");
  if (act === "edit-answer") { state.editingResponse = String(id); return render(); }
  if (act === "discover") {
    const companyId = state.companyId;
    const result = await mutate(buttonEl, "/companies/" + encodeURIComponent(companyId) + "/sources/discover", { method: "POST" }, "Discovery finished.", false);
    if (result && companyId === state.companyId) { state.discovery = result; await render(); }
  }
  if (act === "source-status") return mutate(buttonEl, cpath("/sources/" + id + "/status"),
    { method: "PATCH", body: { status: buttonEl.dataset.status } }, "Source status updated.");
  if (act === "audit-health") return mutate(buttonEl, cpath("/sources/health/audit"), { method: "POST" }, "Source health audit completed.");
  if (act === "collect") return mutate(buttonEl, cpath("/intelligence/collect"), { method: "POST", timeoutMs: 180000 }, "Collection run completed.");
  if (act === "analyze") return mutate(buttonEl, cpath("/intelligence/analyze"), { method: "POST" }, "Analysis completed.");
  if (act === "clear-filters") { state.filters = { category: "", classification: "", verification_status: "", information_type: "", urgency_level: "", minimum_relevance: "", discovered_after: "", discovered_before: "", sort_by: "discovered_at", sort_order: "desc" }; state.intelligenceOffset = 0; return render(); }
  if (act === "run-detail") { const companyId = state.companyId, detail = await api("/companies/" + encodeURIComponent(companyId) + "/monitoring/runs/" + id); if (companyId === state.companyId) { state.monitoringDetail = detail; return render(); } return; }
  if (act === "generate-brief") {
    const result = await mutate(buttonEl, cpath("/briefs/generate"), { method: "POST", body: {} }, "Executive brief generated.", false);
    if (result) { state.selectedBrief = result; await render(); }
  }
  if (act === "open-brief") { const companyId = state.companyId, brief = await api("/companies/" + encodeURIComponent(companyId) + "/briefs/" + id); if (companyId === state.companyId) { state.selectedBrief = brief; return render(); } return; }
  if (act === "open-latest-brief") {
    const companyId = state.companyId;
    const brief = await api("/companies/" + encodeURIComponent(companyId) + "/briefs/" + id);
    if (companyId === state.companyId) { state.selectedBrief = brief; navigate("briefs"); }
    return;
  }
  if (act === "expand-record") {
    const body = buttonEl.closest(".record-card").querySelector(".record-body");
    body.classList.toggle("expanded");
    buttonEl.textContent = body.classList.contains("expanded") ? "Collapse content" : "Expand content";
  }
}

function closeMenu() {
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("mobile-scrim").classList.remove("open");
}
document.addEventListener("click", function (event) {
  const view = event.target.closest("[data-view]");
  if (view) { event.preventDefault(); navigate(view.dataset.view); return; }
  const control = event.target.closest("[data-action]");
  if (control) { event.preventDefault(); action(control).catch(function (error) { toast(error.message, true); }); }
});
document.addEventListener("submit", function (event) {
  submitForm(event).catch(function (error) { toast(error.message, true); });
});
document.addEventListener("change", function (event) {
  if (event.target.matches('[data-change="interview-company"]')) {
    const setup = state.interviewSetup;
    if (!setup) return;
    setup.companyId = event.target.value;
    setup.loadedCompanyId = null;
    setup.company = null;
    setup.error = null;
    setup.saved = false;
    setup.researchResult = null;
    setup.step = "details";
    setup.details = setup.companyId === "new" ? companySetupValues(null) : null;
    setup.baseline = setup.companyId === "new" ? companySetupValues(null) : null;
    if (setup.companyId !== "new") switchCompany(setup.companyId, true);
    render();
  }
});
document.addEventListener("input", function (event) {
  if (event.target.matches("#intel-search-input")) applyIntelligenceSearch();
});
function switchCompany(companyId, preserveInterviewSetup) {
  state.companyId = companyId; state.company = null; state.discovery = null; state.selectedBrief = null;
  state.monitoringDetail = null; state.researchResult = null; state.interviewId = null; state.interviewError = null;
  state.editingResponse = null; state.editingSourceId = null; state.editingCompetitorId = null; state.intelligenceOffset = 0; state.monitoringOffset = 0;
  state.intelligenceSearch = "";
  state.filters = { category: "", classification: "", verification_status: "", information_type: "", urgency_level: "", minimum_relevance: "", discovered_after: "", discovered_before: "", sort_by: "discovered_at", sort_order: "desc" };
  if (!preserveInterviewSetup) state.interviewSetup = null;
  saveCompany(companyId); companySelect.value = companyId;
}
companySelect.addEventListener("change", function () { switchCompany(companySelect.value); render(); });
document.getElementById("global-search").addEventListener("input", function (event) {
  const query = event.target.value.trim().toLowerCase();
  document.querySelectorAll("[data-searchable]").forEach(function (el) {
    el.classList.toggle("hidden", Boolean(query) && !el.textContent.toLowerCase().includes(query));
  });
});
document.getElementById("mobile-menu").addEventListener("click", function () {
  document.getElementById("sidebar").classList.add("open");
  document.getElementById("mobile-scrim").classList.add("open");
});
document.getElementById("mobile-scrim").addEventListener("click", closeMenu);
document.querySelector(".brand").addEventListener("click", function (event) { event.preventDefault(); navigate("overview"); });
document.addEventListener("keydown", function (event) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault(); document.getElementById("global-search").focus();
  }
  if (event.key === "Escape") closeMenu();
});
setInterval(refreshSystem, 60000);
window.signalStackDashboardReady = true;
bootstrap();
