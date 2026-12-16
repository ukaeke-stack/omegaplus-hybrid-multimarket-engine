const test = require("node:test");
const assert = require("node:assert/strict");
const api = require("../../app-prototype/research-job-response.js");

const base = {
  schema_version: "1.0", request_id: "req-1", job_id: "job-1",
  status: "accepted", created_at: "2026-12-14T10:00:00.000Z",
  updated_at: "2026-12-14T10:00:00.000Z"
};
const at = (status, extra = {}, updated = "2026-12-14T10:01:00.000Z") =>
  ({ ...base, status, updated_at: updated, ...extra });

test("accepts each valid response state and its required terminal payload", () => {
  for (const status of ["accepted","queued","processing"]) assert.equal(api.validateResponse(at(status)).valid, true);
  assert.equal(api.validateResponse(at("completed", { result: { predictions: [] } })).valid, true);
  assert.equal(api.validateResponse(at("failed", { error: { code: "provider_unavailable", retryable: true } })).valid, true);
  assert.equal(api.validateResponse(at("abstained", { abstention: { reason_code: "insufficient_evidence" } })).valid, true);
});

test("rejects malformed envelopes, unsupported fields and invalid timestamps", () => {
  assert.equal(api.validateResponse(null).valid, false);
  assert.equal(api.validateResponse({ ...base, unexpected: true }).valid, false);
  assert.equal(api.validateResponse({ ...base, updated_at: "not-a-date" }).valid, false);
  assert.equal(api.validateResponse({ ...base, updated_at: "2026-12-13T00:00:00Z" }).errors.includes("updated_before_created"), true);
  assert.equal(api.validateResponse({ ...base, poll_after_ms: 300001 }).valid, false);
});

test("requires exactly the matching terminal payload", () => {
  assert.equal(api.validateResponse(at("completed")).valid, false);
  assert.equal(api.validateResponse(at("failed", { error: { message: "arbitrary" } })).valid, false);
  assert.equal(api.validateResponse(at("abstained", { abstention: { reason_code: "unknown" }, result: {} })).valid, false);
  assert.equal(api.validateResponse(at("processing", { result: {} })).valid, false);
});

test("allows forward lifecycle movement and idempotent same-state observations", () => {
  assert.equal(api.canTransition("accepted", "queued"), true);
  assert.equal(api.canTransition("accepted", "processing"), true);
  assert.equal(api.canTransition("queued", "processing"), true);
  assert.equal(api.canTransition("processing", "completed"), true);
  assert.equal(api.canTransition("processing", "abstained"), true);
  assert.equal(api.canTransition("processing", "queued"), false);
  assert.equal(api.canTransition("completed", "processing"), false);
  assert.equal(api.isTerminal("failed"), true);
});

test("transition validation preserves job identity and monotonic update time", () => {
  assert.equal(api.validateTransition(at("accepted"), at("queued")).valid, true);
  assert.deepEqual(api.validateTransition(at("queued"), { ...at("processing"), job_id: "job-other" }).errors, ["job_identity_changed"]);
  assert.deepEqual(api.validateTransition(at("processing"), at("queued")).errors, ["invalid_status_transition"]);
  assert.deepEqual(api.validateTransition(at("queued", {}, "2026-12-14T10:02:00Z"), at("processing")).errors, ["updated_at_regressed"]);
  assert.equal(api.validateTransition(at("completed", { result: {} }), at("completed", { result: {} })).valid, true);
});

test("poll delay uses bounded server hints or exponential fallback", () => {
  assert.equal(api.nextPollDelay({ attempt: 0 }), 2000);
  assert.equal(api.nextPollDelay({ attempt: 3 }), 16000);
  assert.equal(api.nextPollDelay({ attempt: 8 }), 30000);
  assert.equal(api.nextPollDelay({ serverHintMs: 500, minMs: 1000, maxMs: 10000 }), 1000);
  assert.equal(api.nextPollDelay({ serverHintMs: 90000, minMs: 1000, maxMs: 10000 }), 10000);
  assert.equal(api.nextPollDelay({ serverHintMs: 4500, minMs: 1000, maxMs: 10000 }), 4500);
});

test("module is a pure contract helper with no direct network or timer APIs", () => {
  const fs = require("node:fs");
  const source = fs.readFileSync(require.resolve("../../app-prototype/research-job-response.js"), "utf8");
  assert.doesNotMatch(source, /\b(fetch|XMLHttpRequest|setTimeout|setInterval)\s*\(/);
});

test("terminal research outcomes are immutable after completion", () => {
  const completed = at("completed", { result: { predictions: [{ fixture_id: "fx-1", market: "over_2_5" }] } });
  const changed = at("completed", { result: { predictions: [{ fixture_id: "fx-1", market: "home_win" }] } });
  assert.deepEqual(api.validateTransition(completed, changed).errors, ["terminal_payload_changed"]);
  const failed = at("failed", { error: { code: "provider_unavailable", retryable: true } });
  const changedFailure = at("failed", { error: { code: "provider_unavailable", retryable: false } });
  assert.deepEqual(api.validateTransition(failed, changedFailure).errors, ["terminal_payload_changed"]);
  const abstained = at("abstained", { abstention: { reason_code: "insufficient_evidence" } });
  const changedAbstention = at("abstained", { abstention: { reason_code: "provider_unavailable" } });
  assert.deepEqual(api.validateTransition(abstained, changedAbstention).errors, ["terminal_payload_changed"]);
});
