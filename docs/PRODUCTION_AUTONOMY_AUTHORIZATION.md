# OMEGAPLUS autonomous production lifecycle authorization

**Authorization state:** Explicitly granted by the repository owner in ChatGPT on 2026-12-17.  
**Scope:** All registered and future market-specific models in this repository.  
**Wagering:** Explicitly authorized by the repository owner on 2026-12-18 as an optional, per-user capability, subject to the controls and activation gates below. This is not permission to bypass applicable law, bookmaker terms, account-owner consent, or platform risk limits.

## Granted operating scope

The repository owner authorizes OMEGAPLUS to perform the following without per-stage approval, once the corresponding controls are implemented:

1. Discover newly registered market definitions.
2. Create an independent model/training pipeline for each market.\n7. Acquire and prepare data only from sources for which the deployment has valid credentials and permitted usage rights.\n8. Train, tune, evaluate, calibrate, and retrain market-specific models within configured compute and data budgets.\n9. Run leakage-safe chronological evaluation, sealed holdout evaluation, and prospective shadow evaluation.\n10. Automatically promote and deploy a candidate only when every applicable, pre-registered market release gate passes.\n11. Monitor deployed versions, disable unhealthy versions, and automatically roll back to the last known-good release.
8. Preserve immutable model, dataset, evaluation, promotion, deployment, and rollback records.

Common football data and feature infrastructure may be shared. Target definitions, settlement contracts, model artifacts, calibration, evaluation, and release decisions remain market-specific. A model for one market cannot stand in for another market.

## Non-negotiable production gates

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

This document records the owner's authorization. It does **not** claim that production deployment is already operational.

The current repository implementation has important gaps:

- `assess_promotion_eligibility` is an eligibility assessment, not a deployment authorization.
- `ChampionRegistry` can register champion state and audit promotion/rollback events, but its current result is `champion_registered_not_deployed`.
- The prediction-serving runtime is not yet wired to load and serve a promoted artifact.
- An end-to-end autonomous orchestrator, production deployment adapter, live health monitor, and automated rollback trigger still need implementation and integration.
- The GitHub repository connection can update source files and pull requests, but does not expose repository Actions secrets or deployment-environment secret administration. No credentials were changed by this commit.

Therefore, the authorization state is **granted**, while runtime enforcement and production activation remain **pending implementation and infrastructure integration**. Do not represent the engine as production-enabled until those components are implemented, tested, and verified in the actual deployment environment.

## Deployment and credential requirements

- Keep all provider, database, signing, registry, and deployment credentials in the deployment platform's secret manager or protected GitHub environment; never commit secrets.
- Use narrowly scoped, short-lived deployment credentials where supported.
- Separate build/test permissions from production deployment permissions.
- Require immutable artifact identity and provenance checks at deployment time.
- Production deployment must be triggered only by a verified release decision, not by a user-supplied boolean or untrusted workflow input.
- Use a protected production environment, deployment concurrency lock, health checks, and automatic rollback.
- Missing credentials, missing environment protection, failed health checks, or unavailable audit storage must block deployment.

## Autonomy and emergency controls

Routine training, evaluation, qualifying promotion, deployment, monitoring, rollback, and retraining are authorized to run without per-stage human approval once the safeguards above are operational.

The system must retain an emergency stop that disables new promotions/deployments and can disable a faulty model. It must not erase prior evidence or silently rewrite historical decisions. Changes to the owner's authorization and external data permissions remain outside this grant. Wagering is authorized only through an independently enforced, user-opt-in execution service; it is never enabled by default.

## Implementation completion criteria

This authorization is fully enforced only when all of the following are true:

1. The authorization is represented in a trusted, auditable control plane and cannot be forged by repository content alone.
2. Every user has an isolated betting profile, explicit opt-in, independent bookmaker connection, personal stake/budget/loss limits, market/competition filters, confidence threshold, pause control, and complete private transaction history.\n7. Platform-wide limits are hard ceilings; users may choose stricter settings but cannot raise limits beyond administrator policy. Every wager passes both platform and user risk checks.\n8. Duplicate prevention, atomic wager reservation, append-only transaction/audit records, settlement reconciliation, account disconnection, and global/user emergency stops are enforced.\n9. Live execution remains disabled until jurisdiction and bookmaker terms are reviewed, approved integrations are configured, user identity/account ownership is verified, and paper-trading plus live integration conformance tests pass.\n10. The model factory and lifecycle orchestrator can discover and train every registered market independently.\n7. The promotion service consumes verified registry-bound evidence and a versioned policy.\n8. The deployment controller deploys immutable artifacts and records the resulting release identity.\n9. Runtime monitoring can disable and roll back the exact active version safely.\n10. CI exercises positive and negative paths, including missing credentials, insufficient data, leakage, failed gates, stale rollback signals, and deployment health failures.\n11. The actual production platform has the required protected environment and secret bindings configured and a verified deployment/rollback drill completed.

Until these criteria are verified, production deployment remains technically inactive even though owner authorization has been granted.
