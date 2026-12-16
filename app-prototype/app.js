/* OMEGAPLUS mobile prototype shell.
 * This is a navigation and empty-state layer only. It does not fabricate
 * fixtures, call a forecast service, or write to the permanent report ledger.
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const views = ["overview", "fixtures", "predictions", "builder", "history", "command"];
  const selected = new Set();

  function showView(name) {
    if (!views.includes(name)) return;
    document.querySelectorAll(".view").forEach((view) => {
      view.classList.toggle("active", view.id === `view-${name}`);
    });
    document.querySelectorAll(".nav-item[data-view]").forEach((button) => {
      const active = button.dataset.view === name;
      button.classList.toggle("active", active);
      if (active) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
    const label = document.querySelector(`.nav-item[data-view="${name}"]`);
    $("page-name").textContent = label ? label.textContent.trim().replace(/\s+\d+$/, "") : name;
    $("main-navigation").classList.remove("open");
    $("menu-toggle").setAttribute("aria-expanded", "false");
  }

  function setStatus(id, heading, detail, blocked = false) {
    const target = $(id);
    if (!target) return;
    target.classList.toggle("blocked", blocked);
    target.replaceChildren();
    const title = document.createElement("b");
    title.textContent = heading;
    const text = document.createElement("span");
    text.textContent = detail;
    target.append(title, text);
  }

  function emptyState(target, message) {
    if (!target) return;
    const node = document.createElement("div");
    node.className = "empty-state";
    node.textContent = message;
    target.replaceChildren(node);
  }

  function refreshEmptyStates() {
    $("fixture-count").textContent = "0";
    $("overview-fixture-total").textContent = "00";
    $("result-count").textContent = "0 verified fixtures";
    emptyState($("overview-fixtures"), "No verified fixtures are available. Connect an approved fixture source before publishing a research report.");
    emptyState($("all-fixtures"), "No fixtures loaded. This is intentional: the prototype will not invent teams, competitions, dates or kickoff times.");
    emptyState($("selected-fixtures"), "No verified fixtures selected.");
    emptyState($("request-history-list"), "No prepared research requests are stored in this prototype.");
    emptyState($("forecast-result-history"), "No verified forecast result records are available.");
    emptyState($("forecast-evaluation-dashboard"), "No evaluation records are available. Accuracy remains unreported until verified results are settled.");
    $("forecast-fixture").replaceChildren(new Option("No verified fixtures available", ""));
    $("forecast-fixture").disabled = true;
    $("forecast-market").value = "over_2_5";
    $("forecast-market").disabled = true;
    $("select-visible").disabled = true;
    $("clear-visible").disabled = true;
    $("export-research-set").disabled = true;
    $("validate-research-set").disabled = true;
    $("clear-selections").disabled = true;
    $("builder-total").textContent = "0";
    $("unique-fixture-count").textContent = "0";
    $("market-assignment-count").textContent = "0";
    $("unverified-fixture-count").textContent = "0";
    $("overview-selections").textContent = "00";
    $("builder-subtitle").textContent = "No verified fixtures selected.";
    $("export-status").textContent = "Export is disabled until verified fixture records exist.";
  }

  function runCommand(raw) {
    const command = String(raw || "").trim().toLowerCase();
    const feedback = $("command-feedback");
    if (!command) {
      feedback.textContent = "Enter a command.";
      return;
    }
    if (command.includes("fixture") || command.startsWith("find ")) {
      showView("fixtures");
      const term = command.startsWith("find ") ? command.slice(5).trim() : "";
      $("fixture-search").value = term;
      feedback.textContent = term
        ? `Fixture search opened for “${term}”. No verified fixture feed is connected, so no result can be returned.`
        : "Fixture discovery opened. No verified fixture feed is connected.";
      return;
    }
    if (command.includes("over 2.5") || command.includes("market")) {
      showView("predictions");
      $("forecast-market").value = "over_2_5";
      feedback.textContent = "Prediction Centre opened with Over 2.5 selected. Forecast submission remains disabled.";
      return;
    }
    if (command.includes("builder") || command.includes("research set")) {
      showView("builder");
      feedback.textContent = "Research builder opened. Additions are unavailable until verified fixtures are loaded.";
      return;
    }
    if (command.includes("history")) {
      showView("history");
      feedback.textContent = "Request history opened. No local request records are present.";
      return;
    }
    if (command.includes("validate")) {
      showView("builder");
      setStatus("builder-validation", "Validation blocked", "A research set cannot be validated because no verified fixture records are loaded.", true);
      feedback.textContent = "Validation blocked: no verified fixture records.";
      return;
    }
    if (command.includes("clear")) {
      selected.clear();
    
  async function loadLedgerReports() {
    const status = $("ledger-connection-status");
    const list = $("forecast-result-history");
    const detail = $("ledger-report-detail");
    if (!status || !list) return;
    status.replaceChildren();
    const heading = document.createElement("b");
    heading.textContent = "Ledger connection: loading";
    const note = document.createElement("span");
    note.textContent = "Requesting report summaries from the authenticated API.";
    status.append(heading, note);
    detail.hidden = true;
    try {
      const response = await fetch("/api/v1/reports?limit=50", {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
        credentials: "same-origin"
      });
      if (response.status === 401) throw new Error("Authentication required. Sign in through the server's HTTP authentication prompt, then refresh.");
      if (!response.ok) throw new Error(`Ledger API returned HTTP ${response.status}.`);
      const payload = await response.json();
      const reports = Array.isArray(payload.reports) ? payload.reports : [];
      status.classList.remove("blocked");
      status.replaceChildren();
      const ok = document.createElement("b");
      ok.textContent = "Ledger connection: authenticated";
      const summary = document.createElement("span");
      summary.textContent = `${reports.length} published report(s) returned. Read-only access.`;
      status.append(ok, summary);
      if (!reports.length) {
        emptyState(list, "The persistent ledger is reachable but contains no published reports yet.");
        return;
      }
      const fragment = document.createDocumentFragment();
      reports.forEach((report) => {
        const card = document.createElement("article");
        card.className = "history-card";
        const title = document.createElement("b");
        title.textContent = `${report.report_date_wat} · ${report.report_type}`;
        const meta = document.createElement("p");
        meta.textContent = `${report.selection_count} selection(s) · Published ${report.published_at_utc}`;
        const open = document.createElement("button");
        open.type = "button";
        open.className = "text-button";
        open.textContent = "Open report details";
        open.addEventListener("click", () => loadLedgerReportDetail(report.report_id));
        card.append(title, meta, open);
        fragment.append(card);
      });
      list.replaceChildren(fragment);
      const latest = reports[0];
      const performanceResponse = await fetch(`/api/v1/performance?date=${encodeURIComponent(latest.report_date_wat)}`, {
        headers: { Accept: "application/json" }, cache: "no-store", credentials: "same-origin"
      });
      if (performanceResponse.ok) {
        const performance = await performanceResponse.json();
        const daily = performance.daily || {};
        const cumulative = performance.cumulative || {};
        const panel = document.createElement("article");
        panel.className = "history-card";
        const label = document.createElement("b");
        label.textContent = `Performance · ${latest.report_date_wat} WAT`;
        const stats = document.createElement("p");
        stats.textContent = `Daily: ${daily.win || 0} wins / ${daily.loss || 0} losses / ${daily.pending || 0} pending / ${daily.void || 0} void · Accuracy: ${daily.accuracy_pct == null ? "not yet measurable" : daily.accuracy_pct.toFixed(1) + "%"} · Cumulative decided: ${cumulative.settled_decisions || 0}`;
        panel.append(label, stats);
        list.prepend(panel);
      }
    } catch (error) {
      status.classList.add("blocked");
      status.replaceChildren();
      const failed = document.createElement("b");
      failed.textContent = "Ledger connection unavailable";
      const reason = document.createElement("span");
      reason.textContent = error instanceof Error ? error.message : "Unknown API error.";
      status.append(failed, reason);
      emptyState(list, "No server report data could be loaded. Existing ledger records were not changed.");
    }
  }

  async function loadLedgerReportDetail(reportId) {
    const detail = $("ledger-report-detail");
    if (!detail) return;
    detail.hidden = false;
    detail.textContent = "Loading report detail…";
    try {
      const response = await fetch(`/api/v1/reports/${encodeURIComponent(reportId)}`, {
        headers: { Accept: "application/json" }, cache: "no-store", credentials: "same-origin"
      });
      if (!response.ok) throw new Error(`Report detail request failed (HTTP ${response.status}).`);
      const report = await response.json();
      const heading = document.createElement("h3");
      heading.textContent = `Report ${report.report_id}`;
      const meta = document.createElement("p");
      meta.textContent = `${report.report_date_wat} · ${report.report_type} · ${report.selections.length} selection(s)`;
      const rows = document.createElement("div");
      rows.className = "history-list";
      report.selections.forEach((selection) => {
        const row = document.createElement("article");
        row.className = "history-card";
        const title = document.createElement("b");
        title.textContent = `${selection.home_team} vs ${selection.away_team}`;
        const info = document.createElement("p");
        info.textContent = `${selection.competition} · ${selection.kickoff_wat} · ${selection.selection} · Raw model probability ${Number(selection.confidence_pct).toFixed(1)}% · ${selection.selection_id}`;
        const events = document.createElement("p");
        events.textContent = selection.settlement_events.length
          ? selection.settlement_events.map((event) => `${event.status}: ${event.home_goals ?? "?"}-${event.away_goals ?? "?"}`).join(" · ")
          : "Settlement: pending";
        row.append(title, info, events);
        rows.append(row);
      });
      detail.replaceChildren(heading, meta, rows);
    } catch (error) {
      detail.textContent = error instanceof Error ? error.message : "Unable to load report detail.";
    }
  }

  refreshEmptyStates();
  loadLedgerReports();
      showView("builder");
      feedback.textContent = "The research set is already empty.";
      return;
    }
    feedback.textContent = "Command not recognised. Try: show fixtures, open market Over 2.5, open builder, or open request history.";
  }

  document.addEventListener("click", (event) => {
    const nav = event.target.closest("[data-view]");
    const go = event.target.closest("[data-go]");
    const example = event.target.closest("[data-command]");
    if (nav) showView(nav.dataset.view);
    else if (go) showView(go.dataset.go);
    else if (example) {
      $("command-input").value = example.dataset.command;
      runCommand(example.dataset.command);
    }
  });

  $("menu-toggle").addEventListener("click", () => {
    const open = $("main-navigation").classList.toggle("open");
    $("menu-toggle").setAttribute("aria-expanded", String(open));
  });
  $("run-command").addEventListener("click", () => runCommand($("command-input").value));
  $("command-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter") runCommand($("command-input").value);
  });
  $("check-forecast-readiness").addEventListener("click", () => {
    setStatus("forecast-request-status", "Request blocked", "No verified fixture data, deployed forecast endpoint, or production authorization is configured. Nothing was submitted.", true);
  });
  $("reset-forecast").addEventListener("click", () => {
    $("forecast-market").value = "over_2_5";
    setStatus("forecast-request-status", "Request reset", "No request has been submitted.");
    $("forecast-result-content").innerHTML = '<div class="response-empty"><span class="response-icon">⌁</span><b>No forecast response</b><p>No validated forecast is available. Live submission is disabled.</p></div>';
  });
  $("fixture-search").addEventListener("input", () => {
    $("result-count").textContent = "0 verified fixtures";
  });
  $("select-visible").addEventListener("click", () => {
    setStatus("builder-validation", "No fixtures selected", "There are no verified fixtures to select.", true);
  });
  $("clear-visible").addEventListener("click", () => setStatus("builder-validation", "Research set empty", "No fixture selections are stored."));
  $("clear-selections").addEventListener("click", () => {
    selected.clear();
    refreshEmptyStates();
    setStatus("builder-validation", "Research set empty", "No fixture selections are stored.");
  });
  $("validate-research-set").addEventListener("click", () => {
    setStatus("builder-validation", "Validation blocked", "At least one verified fixture is required. No fixture feed is configured.", true);
  });
  $("export-research-set").addEventListener("click", () => {
    setStatus("builder-validation", "Export blocked", "An empty or unverified research set cannot be exported.", true);
  });
  $("refresh-ledger-reports")?.addEventListener("click", loadLedgerReports);
  $("refresh-request-history").addEventListener("click", () => {
    emptyState($("request-history-list"), "No prepared research requests are stored in this prototype.");
    setStatus("request-history-feedback", "History refreshed", "No local request records are present.");
  });

  refreshEmptyStates();
  setStatus("fixture-validation-status", "Fixture contract idle", "No fixture records supplied; validation has not been passed.");
  setStatus("builder-validation", "Research set empty", "No verified fixture records are available.");
  setStatus("forecast-request-status", "Submission disabled", "The prototype has no deployed forecast service. Readiness checks cannot submit a request.");
  showView("overview");
})();
