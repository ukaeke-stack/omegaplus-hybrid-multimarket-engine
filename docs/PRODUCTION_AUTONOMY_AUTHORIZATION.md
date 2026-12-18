# OMEGAPLUS autonomous production lifecycle and wagering authorization

**Authorization state:** Owner authorization recorded on 2026-12-17 for autonomous market-model lifecycle and extended on 2026-12-18 to optional per-user automated wagering.
**Scope:** All registered and future market-specific models, plus optional account-scoped automated betting.
**Wagering:** Authorized in principle, subject to all controls and activation gates below. This does not permit bypassing applicable law, bookmaker terms, account-owner consent, or platform risk limits.

## Granted autonomous model lifecycle

The repository owner authorizes OMEGAPLUS, once corresponding safeguards are implemented, to:

1. Discover newly available bookmaker market contracts from authorized provider feeds.
2. Normalize, deduplicate, rank, and reject market contracts using explicit evidence and resource policies.
3. Create independent model/training pipelines for each eligible market.
4. Acquire and prepare data only from sources for which deployment has valid credentials and permitted usage rights.
5. Train, tune, evaluate, calibrate, and retrain market-specific models within configured compute and data budgets.
6. Run leakage-safe chronological evaluation, sealed holdout evaluation, and prospective shadow evaluation.
7. Automatically promote and deploy a candidate only when every applicable, pre-registered market release gate passes.
8. Monitor deployed versions, disable unhealthy versions, and automatically roll back to the last known-good release.
9. Preserve immutable model, dataset, evaluation, promotion, deployment, rollback, market-discovery, and betting audit records.

Common football data and feature infrastructure may be shared. Target definitions, settlement contracts, model artifacts, calibration, evaluation, and release decisions remain market-specific. A model for one market cannot stand in for another market.

## Per-user wagering authorization

Automated betting is an optional feature for every eligible user, not an administrator-only facility. The authorization covers placing approved wagers from a user's explicitly connected bookmaker account after every gate passes; it does not authorize deposits, withdrawals, or unrelated transfers. Each user must explicitly opt in; it is disabled by default. Every user has an isolated profile, bookmaker connection, personal limits, market/competition filters, confidence threshold, pause control, and private betting history.

The administrator controls platform-wide hard ceilings and approved integration/jurisdiction policies. A user may set stricter limits but cannot override platform ceilings. Every wager must pass independent platform-level and user-level authorization.

## Mandatory wagering safeguards

- Maximum stake, daily exposure, and daily loss limits at both platform and user levels. Worst-case stake loss is included in loss-limit evaluation.
- Independent authorization and risk checks before every wager.
- Duplicate prevention and atomic idempotency across retries/timeouts.
- Durable wager state, settlement reconciliation, and append-only transaction/audit records.
- Automatic shutdown on risk, integrity, data-quality, compliance, or operational failures.
- A user-level emergency stop and a platform-wide administrator emergency stop.
- Verified user identity, bookmaker-account ownership, and delegated credential handling.
- Jurisdiction and bookmaker-terms review before any live integration.
- Paper-trading and bookmaker integration-conformance tests before live execution.

## Non-negotiable model production gates

A model must fail closed and remain out of production if any required item is missing, ambiguous, or invalid:

- A versioned market contract and settlement definition.
- Authorized, provenance-tracked data sources and sufficient data coverage.
- Leakage-safe feature timestamps and reproducible dataset fingerprints.
- Chronological walk-forward evaluation and an untouched independent holdout.
- Pre-registered benchmarks, sample-size requirements, uncertainty bounds, calibration limits, and segment stability thresholds.
- Prospective shadow evidence when required by that market's versioned release policy.
- Reproducible model artifact, code version, dependency manifest, and evaluation evidence.
- Deployment health checks, monitoring thresholds, rollback target, and append-only audit event.

Thresholds must be specified in a versioned policy before evaluation. They must not be invented or relaxed after seeing results. Unit-test success, a high backtest score, or an authorization grant alone is not evidence of model readiness.

## Authorization versus technical activation

This document records the owner's authorization. It does **not** claim that autonomous market discovery, production model deployment, or live wagering is fully operational.

Implemented in this change:
- Persistent discovery registry and retryable, idempotent-at-the-contract-ID training-dispatch queue; only admin-allowlisted providers can make a market eligible.
- Deterministic market-contract normalization, provider-offer deduplication, eligibility checks, and ranking primitives.
- User-scoped betting settings with disabled-by-default opt-in and local SQLite persistence.
- Platform/user policy evaluation with fail-closed checks for account verification, bookmaker, jurisdiction, market, confidence, stake, exposure, loss, duplicate detection, and pre-live test evidence.
- A local idempotent wager reservation/state ledger and hash-linked append-only audit primitives.

Still required before autonomous discovery/training is complete:
- Authorized live bookmaker feed adapters and scheduled polling.
- Persistent discovery registry, administrator policy service, data-readiness integration, and automatic handoff to independent per-market training.
- Full orchestrator integration with existing champion/release/deployment lifecycle.

Still required before live wagering:
- Bookmaker-specific API adapters, protected delegated credential storage, and verified account-ownership flow.
- Production multi-user settings/control plane and strongly consistent distributed wager ledger.
- Independent risk service, remote immutable audit, global/user emergency-stop integration, and verified settlement/reconciliation.
- Jurisdictional and bookmaker-terms review, paper trading, integration conformance, monitoring, and recovery drills.
- Protected production configuration and credentials. No secrets are committed by this change.

The GitHub repository connection can update source files and pull requests, but does not expose repository Actions secrets or deployment-environment secret administration. No bookmaker account was connected and no credentials, deposits, withdrawals, or real wagers were activated by this change.

## Implementation completion criteria

This authorization is fully enforced only when all of the following are true:

1. Authorization is represented in a trusted, auditable control plane and cannot be forged by repository content alone.
2. Market discovery, provider adapters, eligibility ranking, data readiness, and automatic per-market training orchestration are integrated and verified.
3. The promotion service consumes verified registry-bound evidence and a versioned policy.
4. The deployment controller deploys immutable artifacts and records the resulting release identity.
5. Runtime monitoring can disable and roll back the exact active version safely.
6. Every user has isolated settings, explicit opt-in, verified account binding, personal limits, private transaction history, and independent emergency stop.
7. Every wager is protected by platform and user risk checks, atomic idempotency, append-only audit, and verified settlement.
8. Global shutdown, legal/compliance policy, approved bookmaker integrations, paper trading, and live integration conformance are independently verified.
9. CI exercises positive and negative paths, including missing credentials, insufficient data, leakage, failed gates, duplicate/replayed wagers, limit breaches, settlement failures, and emergency shutdown.
10. The actual production platform has protected secrets, remote durable storage, monitoring, and successful deployment/rollback and wager-reconciliation drills.

Until these criteria are verified, production deployment and live wagering remain technically inactive even though owner authorization has been granted.
