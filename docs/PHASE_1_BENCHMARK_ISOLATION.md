# Phase 1 — optional benchmark isolation

## Decision

The MODEL-12 WFD chronological data-readiness audit is an optional research
diagnostic. It must not be a required pull-request check for unrelated
application, API, persistence, or user-interface changes.

The workflow `.github/workflows/model-12-wfd-data-readiness.yml` therefore
runs only when the dedicated
`feature/model-12-data-readiness-audit` branch is pushed or an operator
explicitly dispatches it. It is not triggered by general pull requests.

## What this separation guarantees

- A missing WFD acquisition artifact or a failed chronological audit cannot
  block unrelated pull requests.
- Normal Python CI remains responsible for application regression checks.
- The WFD audit still runs as a dedicated diagnostic and retains its report
  artifact when the report was produced.
- A skipped workflow, failed workflow, or absent report is never a passing
  benchmark and never creates model approval.
- The audit's strict source, licence, kickoff-time, and result-availability
  requirements remain unchanged. Missing publication timestamps are not
  inferred from retrieval timestamps.

## Model eligibility remains fail-closed

This workflow separation is operational isolation only. It does not relax
model validation or grant forecasting authorization.

A model/market must remain ineligible for production use unless its own
market-specific evidence satisfies the applicable chronological evaluation,
independent holdout, calibration, settlement, and prospective shadow gates.
A successful Python CI run proves software tests passed; it does not prove
predictive performance.

## Remaining Phase 1 work

1. Define explicit per-market eligibility states and make them queryable.
2. Ensure approval evidence is bound to the exact market, candidate artifact,
   policy version, and independent evidence fingerprints.
3. Ensure a benchmark that is skipped, unavailable, or failed leaves the
   affected market blocked rather than silently approved.
4. Add tests proving an unavailable optional benchmark does not interrupt
   unrelated application CI, while the affected market cannot pass its
   production-approval gate.
5. Verify the full test suite and inspect the resulting workflow run before
   considering this change complete.

No deployment, paid resource, production authorization, or betting execution
is included in this phase.
