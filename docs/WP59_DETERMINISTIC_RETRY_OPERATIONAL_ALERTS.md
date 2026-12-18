# WP59 — Deterministic evidence retry operational alerts

## Scope
Adds `evaluate_evidence_retry_alerts()`, a pure evaluator over the existing WP58
queue-health snapshot. It emits stable alert records using a caller-supplied,
timezone-aware evaluation time and explicit threshold policy.

## Signals
- Scheduled retries overdue beyond warning or critical thresholds.
- Expired worker leases.
- Blocked retries and exhausted attempt ceilings.
- Evidence marked changed/invalid (critical) or otherwise not fresh (warning).
- Repeated worker errors, with configurable warning and critical counts.

Alerts contain provider/evidence identifiers, bounded reason codes, severity,
and minimal observed values. Arbitrary provider response text and exception
messages are not copied into alert records.

## Safety boundaries
The evaluator is read-only and performs no database access, network requests,
retry dispatch, approval changes, allowlist updates, model activation, or wagering.
A blocked/overdue alert is an operational signal, not evidence of provider
misconduct or a legal/rights determination. Human review remains required where
the evidence status indicates change or invalidity.

## Validation
Tests cover deterministic output, threshold boundaries/escalation, future versus
overdue work, expired leases, blocked/exhausted work, stale/changed evidence,
worker-error escalation, malformed input, and input immutability. Integrated
GitHub Actions results are reported separately from this documentation.
