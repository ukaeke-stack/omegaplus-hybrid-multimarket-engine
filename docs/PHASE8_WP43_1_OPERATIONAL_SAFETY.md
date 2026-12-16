# Phase 8 WP43.1 — Operational safety and release-boundary controls

**Status:** Operational safety specification; this is not a deployed runtime control.  
**Scope:** Forecast generation, research experiments, champion selection, shadow execution, monitoring, rollback, and future user-facing serving.

## 1. Safety objective

OMEGAPLUS must produce traceable research outputs without allowing incomplete data, weak evidence, stale models, failed dependencies, or unauthorized automation to become production decisions.

The system has distinct states:
1. **Research:** offline experiments and historical evaluation.
2. **Shadow:** prospective forecasts recorded for evaluation, not served as production recommendations.
3. **Approved:** a candidate has passed the applicable evidence and human-release gates.
4. **Serving:** a separately authorized runtime serves a specifically approved version.
5. **Disabled:** serving or automation is blocked pending investigation.

A state transition must be explicit, recorded, and reversible. No code path may infer production authorization merely from a successful backtest, champion registration, shadow forecast, or model-health result.

## 2. Existing controls and limits observed

The repository's existing documentation describes several useful boundaries:
- Champion promotion requires registered evidence and a bounded, expiring authorization.
- Champion registration returns `champion_registered_not_deployed`; the serving runtime is not yet wired to load the champion pointer.
- The shadow adapter labels output `shadow_forecast_not_production` and keeps production eligibility and deployment authorization false.
- The strategy lab requires pre-registration, chronological evaluation, sealed holdout protection, and prospective shadow evidence.
- Champion health monitoring is a decision engine, not a live monitoring service; it does not fetch results, calculate confidence intervals, schedule windows, or deploy rollback.

These are documented design/code boundaries, not proof of a complete production operating environment. The remaining integration gaps must stay visible in release decisions.

## 3. Fail-safe behavior

| Failure or unsafe condition | Required behavior |
|---|---|
| Fixture identity, kickoff, or status is unresolved | Do not publish a selection; quarantine the fixture record for reconciliation |
| Source feed unavailable, stale, conflicting, or outside coverage policy | Mark affected market unavailable; do not silently reuse stale inputs |
| Feature cutoff exceeds forecast timestamp | Reject the forecast and record a leakage/integrity defect |
| Model artifact, candidate fingerprint, or code version mismatch | Refuse execution; alert and preserve diagnostic identifiers |
| Champion absent, expired, or not approved for the market | Do not substitute an arbitrary candidate; mark service unavailable |
| Evaluation/settlement evidence incomplete or underpowered | Keep candidate in research/shadow; no promotion |
| Monitoring inputs are delayed or unverified | Mark health unknown; never treat missing evidence as healthy |
| Rollback target is stale or expected-current-candidate mismatches | Reject rollback and require fresh operator review |
| Audit-event persistence unavailable for privileged change | Block the privileged change |
| Serving dependency or authorization check fails | Fail closed for protected actions; return a safe unavailable response |

The system must distinguish `unknown`, `stale`, `invalid`, `degraded`, and `healthy`. Missing evidence is not a pass.

## 4. Forecast publication contract

Every user-facing forecast must be traceable to:
- Stable fixture ID, competition, teams, kickoff timestamp, and fixture status.
- Exact market contract and settlement definition.
- Forecast creation timestamp and information cutoff.
- Source and feature snapshot fingerprints.
- Model/candidate ID, version, code version, and configuration fingerprint.
- Calibrated probability, decision threshold, and any abstention reason.
- Evidence state and explicit release eligibility.
- Immutable prediction-ledger identifier.

Publication must be blocked if any required field is missing, the fixture is already started/completed/postponed/cancelled, source provenance fails, or the model is not approved for that market and release channel. Corrections create a new version with a reason; prior published records remain preserved.

Confidence values must be calibrated probabilities or clearly labelled heuristic scores. They must not be presented as guarantees, certainty, or expected profit.

## 5. Automation and human-approval boundaries

Permitted autonomous activity:
- Run bounded offline experiments using approved datasets and compute budgets.
- Generate candidates within a versioned strategy grammar.
- Reject candidates that fail pre-registered quality/evidence gates.
- Run approved shadow forecasts and produce internal reports.
- Trigger alerts and recommend a rollback for operator review.

Must require explicit, authenticated, audited approval:
- Changing a market from research/shadow to serving.
- Enabling or extending automatic champion promotion.
- Changing evidence thresholds, settlement contracts, data-source trust, or market eligibility.
- Publishing new performance or profitability claims.
- Enabling any financial transaction or automated wagering capability.

The engine must not place bets, access bookmaker accounts, initiate deposits/withdrawals, or execute transactions. Forecast serving and financial execution are separate risk domains; this project does not authorize the latter.

## 6. Monitoring and operational response

A future serving deployment must monitor:
- Feed freshness, fixture reconciliation, missingness, source disagreement, and provider error rates.
- Forecast volume, abstention rate, latency, and model/version distribution.
- Calibration, Brier score, log loss, coverage, drift, and segment degradation using independently settled evidence.
- Queue age, scheduler lag, failed jobs, retry volume, and dead-letter growth.
- Authentication/authorization denials, privileged changes, audit-sink health, and unusual export activity.
- Availability of the serving API, database, cache, and storage dependencies.

Every alert must have severity, owner, evidence links/IDs, response target, and a runbook. Define service-level objectives only after baseline measurements exist; do not invent uptime or latency guarantees.

Incident severity should reflect impact and scope:
- **Critical:** unauthorized access or mutation, cross-tenant disclosure, corrupted prediction/settlement ledger, or unapproved transaction execution.
- **High:** production forecast integrity failure, widespread stale/incorrect fixture data, audit evidence loss, or serving a mismatched/unapproved model.
- **Medium:** isolated provider outage, degraded coverage, or non-critical queue/monitoring delay with safe fallback active.
- **Low:** cosmetic reporting defect without impact on forecast integrity or access control.

On incident declaration: stop affected publication/automation, preserve logs and immutable records, identify impacted fixtures/forecasts/tenants, notify accountable operators, restore only from a verified known-good state, and document root cause and corrective tests.

## 7. Rollback and recovery controls

- A rollback must identify the exact current candidate, prior champion snapshot, market, authorization, reason, and event ID.
- Use compare-and-swap semantics so stale health signals cannot roll back a newer champion.
- Rollback of a registry pointer is not equivalent to deploying a previous model into a serving runtime.
- Serving rollback must verify artifact fingerprint, code compatibility, configuration, schema compatibility, and health checks before traffic is restored.
- If no verified safe version exists, keep the affected market disabled rather than selecting an unverified fallback.
- After recovery, reconcile forecasts produced during the incident and mark affected records; never silently rewrite historical predictions.

## 8. Required operational tests

Before any serving release, demonstrate:
1. Unresolved/postponed/already-started fixtures cannot be published.
2. Stale/conflicting source inputs force abstention or quarantine.
3. Feature timestamps and model fingerprints are enforced at runtime.
4. Missing/underpowered monitoring evidence cannot trigger a healthy state or promotion.
5. An unapproved candidate cannot be served even if it is registered as champion.
6. Human approval is required for release-policy changes and is recorded.
7. Duplicate/replayed jobs are idempotent and cannot duplicate prediction or settlement records.
8. Provider outage, database outage, queue delay, and audit-sink outage follow documented fail-safe behavior.
9. Rollback rejects stale expected-version values and restores only a verified artifact.
10. Incident stop/disable controls prevent further affected publication and preserve evidence.
11. Monitoring alerts and runbooks are exercised in a production-like environment.
12. Recovery and post-incident reconciliation preserve the append-only historical ledger.

## 9. Work-plan acceptance matrix

| Deliverable | Acceptance evidence | Status |
|---|---|---|
| State model and release boundaries | Reviewed state-transition contract | Specified |
| Fail-safe behavior | Failure-mode tests per table | Not implemented/verified |
| Forecast publication contract | Runtime schema and negative tests | Not implemented/verified |
| Automation approval policy | Authenticated approval flow and audit trail | Not implemented/verified |
| Monitoring and incident response | Live metrics, alert tests, runbooks | Not implemented/verified |
| Rollback and recovery | Integration test against serving adapter | Not implemented/verified |
| Operational acceptance | Production-like exercise and signed review | Not started |

**WP43.1 completion means the safety requirements are documented. Operational safety is not accepted until the runtime controls, tests, monitoring, and incident exercises exist.**
