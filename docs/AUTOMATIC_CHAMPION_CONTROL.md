# Authorized champion control

The champion registry is the state and audit foundation for bounded automatic strategy promotion. It is not a deployment system.

## Authorization

An operator must create and register an immutable `AutoPromotionAuthorization`. The authorization is disabled by default and must explicitly set `enabled=True`. It names the accountable actor, policy version, allowed markets, expiry, maximum promotions per rolling 30-day period, minimum time between promotions, and whether automatic rollback is permitted.

The authorization record is immutable and disabled by default. A new policy requires a new authorization ID; an expired authorization cannot be reused. The authorization policy version must match the registered experiment policy version. Prospective shadow evidence must also show that paired candidate-versus-champion Brier and log-loss degradation block-bootstrap upper confidence bounds remain within policy; a favourable point estimate alone is insufficient.

## Promotion preconditions

`ChampionRegistry.promote_from_registered_evidence` is the only accepted promotion entry point. Direct caller-assembled assessment mappings are rejected. The method loads the evaluated experiment and immutable artifact from the experiment registry, verifies the fixture partition manifest and candidate fingerprint, and then applies the authorization checks. It requires:
- The candidate to match the candidate ID and frozen candidate-artifact fingerprint in the registry-bound assessment.
- The registry-bound independent holdout/shadow/fixture-partition gate to report eligibility.
- The assessment to remain non-deployment-authorizing.
- A valid, active authorization that allows the candidate's market.
- Rate-limit and minimum-interval checks to pass.

Each champion configuration and each promotion/rollback event is stored immutably. The current champion pointer is updated transactionally.

## Rollback

Rollback requires an active authorization with rollback enabled, the expected current candidate ID, a prior champion snapshot, and a non-empty reason. This prevents a stale monitoring signal from rolling back a newer champion.

## Current limitation

The artifact fingerprint currently identifies the immutable strategy configuration (candidate manifest and code version), not a packaged executable or trained weight file. The registry returns `champion_registered_not_deployed`; the prediction-serving runtime is not yet wired to load this pointer. A separate runtime adapter, deployment health checks, live performance monitor, and automatic rollback trigger remain required.

The raw assessment-mapping promotion API is disabled. Authorization and evidence objects are persisted declarations. They are not cryptographic signatures or proof that external data sources are authentic. Production activation must place authorization registration behind a trusted administrative control and independently verify evidence provenance.
