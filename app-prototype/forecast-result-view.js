/* APP-20: safe presentation of validated forecast/job responses. No I/O. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.OmegaForecastResultView = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  const title = value => String(value || "").replace(/[_-]+/g, " ").replace(/\b\w/g, ch => ch.toUpperCase());
  const pct = value => (value * 100).toFixed(1) + "%";
  const time = value => {
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toLocaleString("en-GB", { dateStyle:"medium", timeStyle:"short", timeZone:"UTC" }) + " UTC" : "Not supplied";
  };
  function renderEmpty(message) {
    return '<div class="response-empty"><span class="response-icon">⌁</span><b>No forecast result</b><p>' + escapeHTML(message || "No validated forecast response is available. Live submission is disabled.") + '</p></div>';
  }
  function renderForecastResult(result, validator) {
    const validate = validator || (typeof globalThis !== "undefined" && globalThis.ForecastResultContract && globalThis.ForecastResultContract.validateForecastResult);
    if (typeof validate !== "function") return renderError("result_validator_unavailable");
    const check = validate(result);
    if (!check.valid) return renderError("invalid_forecast_result", check.errors);
    const model = result.model;
    const cards = result.forecasts.map(forecast => '<article class="forecast-card"><div class="forecast-card-heading"><div><span class="eyebrow">FIXTURE ' + escapeHTML(forecast.fixture_id) + '</span><h3>' + escapeHTML(forecast.fixture_id) + '</h3></div><span class="tag">VALIDATED RESULT</span></div>' +
      forecast.markets.map(market => {
        const selected = market.outcomes.find(o => o.key === market.selected_outcome_key) || market.outcomes.reduce((best, item) => item.probability > best.probability ? item : best, market.outcomes[0]);
        const confidence = market.confidence
          ? '<div class="forecast-metric"><small>Confidence score <span>· ' + escapeHTML(title(market.confidence.basis)) + '</span></small><b>' + pct(market.confidence.score) + '</b></div>'
          : '<div class="forecast-metric"><small>Confidence score</small><b>Not provided</b></div>';
        const interval = market.uncertainty.interval
          ? '<span>Interval: ' + pct(market.uncertainty.interval.lower) + '–' + pct(market.uncertainty.interval.upper) + '</span>'
          : '<span>No numeric interval supplied</span>';
        return '<section class="forecast-market-card"><div class="forecast-market-title"><b>' + escapeHTML(title(market.market_key)) + '</b><span class="uncertainty-badge uncertainty-' + escapeHTML(market.uncertainty.level) + '">Uncertainty: ' + escapeHTML(title(market.uncertainty.level)) + '</span></div>' +
          '<div class="forecast-metrics"><div class="forecast-metric"><small>Selected outcome</small><b>' + escapeHTML(selected.key) + '</b></div><div class="forecast-metric"><small>Probability</small><b>' + pct(selected.probability) + '</b></div>' + confidence + '</div>' +
          '<div class="forecast-distribution"><small>Outcome probabilities</small><ul>' + market.outcomes.map(o => '<li><span>' + escapeHTML(o.key) + '</span><b>' + pct(o.probability) + '</b></li>').join("") + '</ul></div>' +
          '<div class="forecast-uncertainty"><b>Uncertainty details</b><p>' + escapeHTML(market.uncertainty.explanation) + '</p>' + interval + '</div></section>';
      }).join("") + '</article>').join("");
    const sources = result.provenance.sources.length
      ? result.provenance.sources.map(source => '<li><b>' + escapeHTML(source.source_id) + '</b><span>' + escapeHTML(title(source.source_type)) + (source.retrieved_at ? ' · retrieved ' + escapeHTML(time(source.retrieved_at)) : ' · retrieval time not supplied') + '</span></li>').join("")
      : '<li>No source records supplied.</li>';
    const warnings = (result.warnings || []).length ? '<ul class="forecast-warnings">' + result.warnings.map(w => '<li>' + escapeHTML(w) + '</li>').join("") + '</ul>' : '<p>No result warnings supplied.</p>';
    return '<div class="forecast-result-summary"><div><span class="eyebrow">RESULT ' + escapeHTML(result.result_id) + '</span><h3>Forecast results</h3><p>Request ' + escapeHTML(result.request_id) + ' · Generated ' + escapeHTML(time(result.generated_at)) + '</p></div><div class="forecast-model"><b>' + escapeHTML(model.name) + ' · ' + escapeHTML(model.version) + '</b><span>Calibration: ' + escapeHTML(title(model.calibration.status)) + '</span></div></div>' +
      '<div class="forecast-result-cards">' + cards + '</div>' +
      '<details class="forecast-provenance" open><summary>Source provenance</summary><p>Data as of ' + escapeHTML(time(result.provenance.data_as_of)) + '</p><ul>' + sources + '</ul></details>' +
      '<details class="forecast-provenance"><summary>Warnings</summary>' + warnings + '</details>' +
      '<p class="forecast-disclaimer">Probability is the modelled likelihood of an outcome. Confidence is a separate score with its stated basis; it is not another probability or a guarantee. Calibration status does not establish predictive accuracy.</p>';
  }
  function renderError(code, errors) {
    const detail = Array.isArray(errors) && errors.length ? '<ul>' + errors.map(e => '<li>' + escapeHTML((e.path ? e.path + ": " : "") + (e.code || e)) + '</li>').join("") + '</ul>' : "";
    return '<div class="forecast-state forecast-state-error" role="alert"><b>Forecast result rejected</b><p>The response failed validation and has not been presented as a prediction.</p><code>' + escapeHTML(code) + '</code>' + detail + '</div>';
  }
  function renderJobState(response, options) {
    const jobValidator = options && options.validateJob;
    if (typeof jobValidator === "function") {
      const check = jobValidator(response);
      if (!check.valid) return renderError("invalid_job_response", check.errors);
    }
    if (!response || typeof response !== "object") return renderEmpty();
    let content;
    switch (response.status) {
      case "completed":
        content = renderForecastResult(response.result, options && options.validateResult);
        break;
      case "failed": {
        const retryable = response.error && response.error.retryable === true;
        const retryMessage = retryable
          ? "A retry may be created as a new job when a provider is configured. This failed job remains unchanged."
          : "This failure is not eligible for retry under the response contract.";
        const retryPolicy = retryable
          ? '<details class="forecast-retry-policy"><summary>Retry requirements</summary><ul><li>Keep the original request ID: ' + escapeHTML(response.request_id) + '.</li><li>Create a new job ID; never reopen or mutate failed job ' + escapeHTML(response.job_id) + '.</li><li>The new job must begin in accepted state.</li><li>Its creation timestamp must not precede this failure update.</li></ul><p>Retry is not available in this prototype because no forecast provider is configured.</p></details>'
          : "";
        content = '<div class="forecast-state forecast-state-error" role="status" data-retryable="' + (retryable ? "true" : "false") + '"><b>Forecast failed</b><p>No prediction is available because the forecast job failed.</p><span>Error code: ' + escapeHTML(response.error && response.error.code || "unspecified_error") + '</span><span>Retry eligible: ' + (retryable ? "Yes" : "No") + '</span><p>' + retryMessage + '</p>' + retryPolicy + '</div>';
        break;
      }
      case "abstained":
        content = '<div class="forecast-state forecast-state-abstained" role="status"><b>Forecast abstained</b><p>No selection or probability is issued. The system did not find sufficient grounds to produce a defensible forecast.</p><span>Reason: ' + escapeHTML(title(response.abstention && response.abstention.reason_code || "unspecified")) + '</span>' + (response.abstention && response.abstention.explanation ? '<p>' + escapeHTML(response.abstention.explanation) + '</p>' : "") + '</div>';
        break;
      case "accepted":
      case "queued":
      case "processing":
        content = '<div class="forecast-state" role="status"><b>Forecast ' + escapeHTML(title(response.status)) + '</b><p>The job is not complete. No probability or selection is available yet.</p></div>';
        break;
      default:
        return renderError("unsupported_job_status");
    }
    const tracking = '<section class="forecast-job-tracking" aria-label="Forecast job tracking"><div><small>Request ID</small><b>' + escapeHTML(response.request_id) + '</b></div><div><small>Job ID</small><b>' + escapeHTML(response.job_id) + '</b></div><div><small>Job status</small><b>' + escapeHTML(title(response.status)) + '</b></div><div><small>Last updated</small><b>' + escapeHTML(time(response.updated_at)) + '</b></div></section>';
    return tracking + content;
  }
  return Object.freeze({ renderEmpty, renderForecastResult, renderJobState, escapeHTML });
});
