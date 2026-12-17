/* Provisional APP-18 response contract helpers. Pure functions; no network or timers. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.ResearchJobResponse = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const STATUSES = Object.freeze(["accepted", "queued", "processing", "completed", "failed", "abstained"]);
  const TERMINAL = new Set(["completed", "failed", "abstained"]);
  const NEXT = Object.freeze({
    accepted: new Set(["accepted", "queued", "processing", "failed"]),
    queued: new Set(["queued", "processing", "failed"]),
    processing: new Set(["processing", "completed", "failed", "abstained"]),
    completed: new Set(["completed"]), failed: new Set(["failed"]), abstained: new Set(["abstained"])
  });
  const DEFAULTS = Object.freeze({ minMs: 1000, maxMs: 30000, baseMs: 2000 });
  const isRecord = value => value !== null && typeof value === "object" && !Array.isArray(value);
  function validDate(value) {
    return typeof value === "string" && Number.isFinite(Date.parse(value)) && /^\d{4}-\d{2}-\d{2}T/.test(value);
  }
  function validateResponse(value) {
    const errors = [];
    if (!isRecord(value)) return { valid: false, errors: ["response_must_be_object"] };
    const allowed = new Set(["schema_version","request_id","job_id","status","created_at","updated_at","poll_after_ms","result","error","abstention"]);
    Object.keys(value).forEach(key => { if (!allowed.has(key)) errors.push("unsupported_field:" + key); });
    if (value.schema_version !== "1.0") errors.push("unsupported_schema_version");
    ["request_id","job_id"].forEach(key => { if (typeof value[key] !== "string" || !value[key].trim() || value[key].length > 128) errors.push("invalid_" + key); });
    if (!STATUSES.includes(value.status)) errors.push("invalid_status");
    if (!validDate(value.created_at) || !validDate(value.updated_at)) errors.push("invalid_timestamp");
    else if (Date.parse(value.updated_at) < Date.parse(value.created_at)) errors.push("updated_before_created");
    if (value.poll_after_ms !== undefined && (!Number.isInteger(value.poll_after_ms) || value.poll_after_ms < 0 || value.poll_after_ms > 300000)) errors.push("invalid_poll_after_ms");
    const payloads = ["result","error","abstention"].filter(key => value[key] !== undefined);
    if (["accepted","queued","processing"].includes(value.status) && payloads.length) errors.push("active_status_has_terminal_payload");
    if (value.status === "completed" && (!isRecord(value.result) || payloads.length !== 1)) errors.push("completed_requires_result_only");
    if (value.status === "failed" && (!isRecord(value.error) || typeof value.error.code !== "string" || !value.error.code.trim() || Object.keys(value.error).some(k => !["code","retryable"].includes(k)) || payloads.length !== 1)) errors.push("failed_requires_error_only");
    if (value.status === "abstained" && (!isRecord(value.abstention) || typeof value.abstention.reason_code !== "string" || !value.abstention.reason_code.trim() || Object.keys(value.abstention).some(k => !["reason_code","explanation"].includes(k)) || payloads.length !== 1)) errors.push("abstained_requires_reason_only");
    if (value.error && value.error.retryable !== undefined && typeof value.error.retryable !== "boolean") errors.push("invalid_retryable");
    if (value.abstention && value.abstention.explanation !== undefined && (typeof value.abstention.explanation !== "string" || value.abstention.explanation.length > 1000)) errors.push("invalid_abstention_explanation");
    return { valid: errors.length === 0, errors };
  }
  function canTransition(fromStatus, toStatus) { return Boolean(NEXT[fromStatus] && NEXT[fromStatus].has(toStatus)); }
  function validateTransition(previous, next) {
    if (!validateResponse(previous).valid || !validateResponse(next).valid) return { valid: false, errors: ["invalid_observation"] };
    if (previous.request_id !== next.request_id || previous.job_id !== next.job_id) return { valid: false, errors: ["job_identity_changed"] };
    if (previous.created_at !== next.created_at) return { valid: false, errors: ["job_creation_time_changed"] };
    if (!canTransition(previous.status, next.status)) return { valid: false, errors: ["invalid_status_transition"] };
    if (Date.parse(next.updated_at) < Date.parse(previous.updated_at)) return { valid: false, errors: ["updated_at_regressed"] };
    if (TERMINAL.has(previous.status) && previous.status === next.status) {
      const payloadKey = previous.status === "completed" ? "result" : previous.status === "failed" ? "error" : "abstention";
      if (JSON.stringify(previous[payloadKey]) !== JSON.stringify(next[payloadKey])) return { valid: false, errors: ["terminal_payload_changed"] };
    }
    return { valid: true, errors: [] };
  }
  function validateRetry(previous, next) {
    if (!validateResponse(previous).valid || !validateResponse(next).valid) return { valid: false, errors: ["invalid_observation"] };
    if (previous.status !== "failed" || !previous.error || previous.error.retryable !== true) return { valid: false, errors: ["retry_not_permitted"] };
    if (next.request_id !== previous.request_id) return { valid: false, errors: ["request_identity_changed"] };
    if (next.job_id === previous.job_id) return { valid: false, errors: ["retry_requires_new_job_id"] };
    if (next.status !== "accepted") return { valid: false, errors: ["retry_must_start_accepted"] };
    if (Date.parse(next.created_at) < Date.parse(previous.updated_at)) return { valid: false, errors: ["retry_created_before_failure"] };
    return { valid: true, errors: [] };
  }
  function nextPollDelay(options) {
    const input = isRecord(options) ? options : {};
    const minMs = Number.isInteger(input.minMs) && input.minMs >= 0 ? input.minMs : DEFAULTS.minMs;
    const maxMs = Number.isInteger(input.maxMs) && input.maxMs >= minMs ? input.maxMs : DEFAULTS.maxMs;
    const baseMs = Number.isInteger(input.baseMs) && input.baseMs >= 0 ? input.baseMs : DEFAULTS.baseMs;
    const attempt = Number.isInteger(input.attempt) && input.attempt >= 0 ? Math.min(input.attempt, 20) : 0;
    const suggested = Number.isInteger(input.serverHintMs) && input.serverHintMs >= 0 ? input.serverHintMs : Math.min(maxMs, baseMs * (2 ** attempt));
    return Math.max(minMs, Math.min(maxMs, suggested));
  }
  return Object.freeze({ STATUSES, DEFAULTS, validateResponse, canTransition, validateTransition, validateRetry, nextPollDelay, isTerminal: status => TERMINAL.has(status) });
});
