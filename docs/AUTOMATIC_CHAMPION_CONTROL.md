# Authorized champion control

The champion registry is the state and audit foundation for bounded automatic strategy promotion. It is not, by itself, a deployment system.

## Owner authorization

The repository owner has explicitly authorized unattended market-specific model development, training, evaluation, qualified promotion, production deployment, monitoring, rollback, and retraining. The grant is recorded in [Production Autonomy Authorization](PRODUCTION_AUTONOMY_AUTHORIZATION.md).

This owner authorization removes the need for per-stage human approval once the trusted lifecycle and production controls are implemented. It does not waive evidence gates, data-source rights, market-specific policies, deployment security, or operational readiness. It does not authorize wagering.

## Registry authorization contract

The current `AutoPromotionAuthorization` object remains a bounded registry-level control. It is immutable, disabled by default, and names the accountable actor, policy version, allowed markets, expiry, maximum promotions per rolling 30-day period, minimum time between promotions, and whether automatic rollback is permitted.

The registry requires a valid enabled authorization record before it can change a champion pointer. The policy version must match the registered experiment policy version. The owner grant must be integrated into a trusted authorization control plane before a corresponding registry authorization can be provisioned. A repository JSON file alone is not a trusted credential or cryptographic authorization.

## Promotion preconditions

`ChampionRegistry.promote_from_registered_evidence` is the only accepted promotion entry point. Direct caller-assembled assessment mappings are rejected. The method loads the evaluated experiment and immutable artifact from the experiment registry, verifies the fixture partition manifest and candidate fingerprint, and then applies the authorization checks. It requires:

- The candidate to match the candidate ID and frozen candidate-artifact fingerprint in the registry-bound assessment.
- The registry-bound independent holdout/shadow/fixture-partition gate to report eligibility.
- The assessment to remain non-deployment-authorizing at the research assessment stage.
- A valid, active registry authorization that allows the candidate's market.
- Rate-limit and minimum-interval checks to pass.

Each champion configuration and each promotion/rollback event is stored immutably. The current champion pointer is updated transactionally.

## Rollback

Rollback requires an active authorization with rollback enabled, the expected current candidate ID, a prior champion snapshot, and a non-empty reason. This prevents a stale monitoring signal from rolling back a newer champion.

## Current implementation limitation

The artifact fingerprint currently identifies the immutable strategy configuration (candidate manifest and code version), not a packaged executable or trained weight file. The registry returns `champion_registered_not_deployed`; the prediction-serving runtime is not yet wired to load this pointer.

The following production components remain required:

- A trusted authorization control plane that records the owner's grant and provisions bounded registry authorization without trusting repository-supplied flags.
- A market lifecycle orchestrator and independent model factory/training workers.
- A verified artifact packager/registry and production serving adapter.
- Protected deployment credentials and production environment configuration.
- Deployment health checks, live performance monitoring, and an automatic rollback trigger.
- End-to-end tests and a verified production deployment/rollback drill.

The raw assessment-mapping promotion API is disabled. Authorization and evidence objects are persisted declarations; they are not cryptographic signatures or proof that external data sources are authentic. Production activation must independently verify evidence provenance and deployment identity.

**Status:** Owner authorization granted; technical enforcement and production activation pending. Do not report a model as deployed until the serving runtime confirms the exact artifact and release identity.
