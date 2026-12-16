const $ = (id) => document.getElementById(id);
const number = (value) => Number(value || 0).toLocaleString();
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};
async function api(path) {
  const response = await fetch(path, { headers: { Accept: "application/json" }, cache: "no-store" });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.message || payload.error || `HTTP ${response.status}`);
  return payload;
}
function setMetric(id, value) { $(id).textContent = value; }
function renderMetrics(performance) {
  setMetric("metric-published", number(performance.published));
  setMetric("metric-settled", number(performance.settled_decisions));
  setMetric("metric-wins", number(performance.win));
  setMetric("metric-accuracy", performance.accuracy_pct == null ? "—" : `${performance.accuracy_pct.toFixed(1)}%`);
  $("metric-accuracy-note").textContent = performance.accuracy_pct == null
    ? "No settled decisions yet" : `${number(performance.loss)} losses · ${number(performance.pending)} pending · ${number(performance.void)} void`;
}
function renderReports(reports) {
  const host = $("reports");
  host.replaceChildren();
  if (!reports.length) {
    host.append(el("p", "empty", "No reports have been published to this ledger yet. The application will show real records when the report-generation service publishes them."));
    return;
  }
  for (const report of reports) {
    const button = el("button", "report-row");
    button.type = "button";
    button.addEventListener("click", () => loadReport(report.report_id));
    const main = el("span", "report-main");
    main.append(el("strong", "", report.report_type), el("small", "", report.report_date_wat));
    const count = el("span", "report-count", `${number(report.selection_count)} selections`);
    button.append(main, count);
    host.append(button);
  }
}
function renderReport(report) {
  $("detail-title").textContent = report.report_type;
  $("detail-meta").textContent = `${report.report_date_wat} · ${report.report_id} · Published ${report.published_at_utc}`;
  const body = $("detail-body");
  body.replaceChildren();
  const table = el("div", "selection-table");
  for (const selection of report.selections) {
    const card = el("article", "selection-card");
    const fixture = el("strong", "fixture", `${selection.home_team} vs ${selection.away_team}`);
    const meta = el("p", "selection-meta", `${selection.competition} · ${new Date(selection.kickoff_utc).toLocaleString("en-GB", { timeZone: "Africa/Lagos" })} WAT`);
    const pick = el("div", "pick-line", `${selection.selection} · model probability ${Number(selection.confidence_pct).toFixed(1)}%`);
    const status = selection.settlement_events.length
      ? selection.settlement_events[selection.settlement_events.length - 1].status.toUpperCase()
      : "PENDING";
    const badge = el("span", `settlement ${status.toLowerCase()}`, status);
    card.append(fixture, meta, pick, badge);
    if (selection.settlement_events.length) {
      const event = selection.settlement_events[selection.settlement_events.length - 1];
      if (event.home_goals !== null && event.away_goals !== null) {
        card.append(el("small", "score", `Full time: ${event.home_goals}–${event.away_goals}`));
      }
    }
    table.append(card);
  }
  body.append(table);
  const source = el("details", "provenance");
  source.append(el("summary", "", "View source manifest"));
  const pre = el("pre", "");
  pre.textContent = JSON.stringify(report.source_manifest, null, 2);
  source.append(pre);
  body.append(source);
}
function renderReportPerformance(snapshot) {
  const host = $("report-performance");
  host.replaceChildren();
  const heading = el("h3", "performance-heading", "Report performance");
  host.append(heading);
  const groups = [
    ["This report day", snapshot.daily],
    ["Cumulative through report day", snapshot.cumulative]
  ];
  for (const [label, stats] of groups) {
    const section = el("section", "report-performance-group");
    section.append(el("h4", "", label));
    const grid = el("div", "report-performance-grid");
    const accuracy = stats.accuracy_pct == null ? "—" : `${stats.accuracy_pct.toFixed(1)}%`;
    const values = [
      ["Accuracy", accuracy],
      ["Wins / losses", `${number(stats.win)} / ${number(stats.loss)}`],
      ["Pending", number(stats.pending)],
      ["Void", number(stats.void)]
    ];
    for (const [name, value] of values) {
      const metric = el("div", "report-performance-metric");
      metric.append(el("span", "", name), el("strong", "", value));
      grid.append(metric);
    }
    section.append(grid);
    host.append(section);
  }
  host.append(el("small", "accuracy-definition", snapshot.accuracy_definition));
}
async function loadReport(id) {
  $("detail-title").textContent = "Loading report…";
  $("report-performance").replaceChildren();
  const encoded = encodeURIComponent(id);
  let report;
  try {
    report = await api(`/api/v1/reports/${encoded}`);
    renderReport(report);
  } catch (error) {
    $("detail-title").textContent = "Unable to load report";
    $("detail-meta").textContent = error.message;
    $("report-performance").replaceChildren(el("p", "empty error", "Report performance is unavailable until a report loads."));
    return;
  }
  try {
    const performance = await api(`/api/v1/reports/${encoded}/performance`);
    renderReportPerformance(performance);
  } catch (error) {
    $("report-performance").replaceChildren(
      el("p", "empty error", `Report loaded, but performance could not be retrieved: ${error.message}`)
    );
  }
}
async function refresh() {
  $("connection").textContent = "Updating";
  $("connection").className = "connection";
  try {
    const [health, status, list] = await Promise.all([
      api("/api/v1/health"), api("/api/v1/status"), api("/api/v1/reports?limit=50")
    ]);
    $("connection").textContent = "Connected";
    $("connection").className = "connection online";
    $("system-mode").textContent = status.mode.toUpperCase();
    $("system-note").textContent = status.research_forecast_generation === "enabled"
      ? "Research-only Over 2.5 generation and publication enabled · production disabled"
      : "Research forecast generation unavailable";
    renderMetrics(status.performance_through_today_wat);
    renderReports(list.reports);
    $("updated").textContent = `Updated ${new Date(health.checked_at_wat).toLocaleString("en-GB", { timeZone: "Africa/Lagos" })} WAT`;
  } catch (error) {
    $("connection").textContent = "Unavailable";
    $("connection").className = "connection offline";
    $("system-mode").textContent = "BACKEND UNAVAILABLE";
    $("system-note").textContent = error.message;
    $("reports").replaceChildren(el("p", "empty error", "Cannot retrieve real report records. Check the backend and database connection."));
    $("updated").textContent = "Data refresh failed";
  }
}
$("refresh").addEventListener("click", refresh);
refresh();
