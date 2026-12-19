/* Statz-inspired matchday controls and match-centre tabs.
   This layer only changes local UI filters; it does not fetch external data or forecasts. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const dateInput = $("matchday-date");
  const fixtureDate = $("date-filter");
  const statusFilter = $("status-filter");
  const pad = (n) => String(n).padStart(2, "0");
  const asISO = (date) => date.getFullYear()+"-"+pad(date.getMonth()+1)+"-"+pad(date.getDate());
  const fromISO = (value) => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value || "")) return new Date();
    const [y,m,d] = value.split("-").map(Number);
    return new Date(y,m-1,d);
  };
  function setDate(value) {
    if (!dateInput || !fixtureDate) return;
    dateInput.value = value;
    fixtureDate.value = value;
    fixtureDate.dispatchEvent(new Event("change", {bubbles:true}));
  }
  document.addEventListener("click", (event) => {
    const shift = event.target.closest("[data-day-shift]");
    if (shift) {
      const next = fromISO(dateInput?.value || fixtureDate?.value || asISO(new Date()));
      next.setDate(next.getDate() + Number(shift.dataset.dayShift));
      setDate(asISO(next));
      return;
    }
    if (event.target.closest("[data-day-today]")) {
      setDate(asISO(new Date()));
      return;
    }
    const status = event.target.closest("[data-fixture-status]");
    if (status && statusFilter) {
      statusFilter.value = status.dataset.fixtureStatus;
      statusFilter.dispatchEvent(new Event("change", {bubbles:true}));
      document.querySelectorAll("[data-fixture-status]").forEach((tab) => {
        const active = tab === status;
        tab.classList.toggle("active", active);
        tab.setAttribute("aria-pressed", String(active));
      });
      return;
    }
    const tab = event.target.closest("[data-match-tab]");
    if (tab) {
      const panel = $("match-centre-panel");
      const key = tab.dataset.matchTab;
      document.querySelectorAll("[data-match-tab]").forEach((item) => {
        const active = item === tab;
        item.classList.toggle("active", active);
        item.setAttribute("aria-selected", String(active));
        item.tabIndex = active ? 0 : -1;
      });
      if (!panel) return;
      panel.setAttribute("aria-labelledby", tab.id);
      if (!panel.dataset.overviewMarkup) panel.dataset.overviewMarkup = panel.innerHTML;
      if (key === "overview") {
        panel.innerHTML = panel.dataset.overviewMarkup;
      } else {
        const copy = {
          statistics: ["Match statistics unavailable", "Verified in-match and historical statistics have not been connected. Possession, shots, expected goals and form comparisons will appear here only when source-backed records are available."],
          projections: ["No OMEGAPLUS projection available", "The independent OMEGAPLUS model has not returned a validated forecast for this fixture. External provider predictions are not used as production selections."],
          lineups: ["Lineups not available", "Predicted and confirmed lineups require a verified team-news source. No player names or availability claims are inferred."]
        }[key];
        panel.innerHTML = '<div class="match-centre-empty"><b>'+copy[0]+'</b><p>'+copy[1]+'</p><small>DATA STATUS · NOT CONNECTED</small></div>';
      }
    }
  });

  // WAI-ARIA tabs keyboard interaction: roving focus with arrow, Home and End keys.
  document.addEventListener("keydown", (event) => {
    const current = event.target.closest("[data-match-tab]");
    if (!current) return;
    const tabs = [...document.querySelectorAll("[data-match-tab]")];
    const index = tabs.indexOf(current);
    if (index < 0 || !tabs.length) return;
    let next = null;
    if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
    else if (event.key === "ArrowLeft") next = tabs[(index - 1 + tabs.length) % tabs.length];
    else if (event.key === "Home") next = tabs[0];
    else if (event.key === "End") next = tabs[tabs.length - 1];
    if (!next) return;
    event.preventDefault();
    next.focus();
    next.click();
  });

  dateInput?.addEventListener("change", () => setDate(dateInput.value));
  if (dateInput && fixtureDate && !dateInput.value && fixtureDate.value) dateInput.value = fixtureDate.value;
  document.querySelectorAll("[data-fixture-status]").forEach((tab) => tab.setAttribute("aria-pressed", String(tab.classList.contains("active"))));
})();
