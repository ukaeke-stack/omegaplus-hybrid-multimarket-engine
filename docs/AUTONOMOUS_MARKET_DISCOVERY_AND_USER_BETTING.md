# Autonomous market discovery and per-user betting controls

## Market discovery

The discovery layer accepts normalized offers from explicitly authorized provider adapters. Each offer must identify the event scope, market family, selection schema, line, period, and exact settlement rules. The canonical contract fingerprint excludes provider names and provider-specific market IDs but includes every settlement-defining field.

Equivalent offers from different bookmakers are deduplicated into one market contract. Offers with different settlement rules remain separate contracts. Discovery ranks contracts using data coverage, settlement reliability, sample size, source quality, competition coverage, usefulness, and resource cost. Provider authorization is not accepted from a feed's self-reported flag alone: the administrator must also include the provider identifier in a versioned allowlist. The allowlist defaults to empty, so no provider is trusted until explicitly configured. Unapproved listings cannot improve or poison the evidence metrics of an otherwise authorized equivalent contract. Offers below any configured threshold remain visible as rejected discoveries with explicit reasons; they cannot enter training.

The current implementation includes deterministic normalization/ranking, a persistent discovery registry, and a durable idempotent training-dispatch queue. Failed dispatches remain pending and can be retried when the eligible contract is rediscovered. The receiver must deduplicate on canonical contract ID because delivery is at-least-once across process failures. Production provider adapters, scheduled polling, an administrator policy service, data-readiness integration, and the actual per-market training orchestrator remain outstanding. The function does not scrape bookmakers or invent market availability.

## User-level automatic betting

Automatic betting is a personal opt-in feature. Every account has its own settings record and can independently enable/disable the feature, select approved bookmakers/markets/competitions, set a confidence floor, and choose personal per-wager, daily-budget, and daily-loss ceilings. Settings default to disabled and are stored by user ID. Bookmaker credentials are never stored in the settings database.

The platform's maximum stake, exposure, loss, bookmaker allowlist, jurisdiction allowlist, and global enable switch are hard ceilings. A user may configure lower limits but cannot override platform limits. authorize_wager denies by default when the user has not opted in, the platform is disabled, account ownership/connection is unverified, jurisdiction/bookmaker/market is not approved, confidence is insufficient, a duplicate is detected, or paper-trading/integration conformance is missing.

UserBettingSettingsStore persists isolated user preferences and a hash-linked append-only local audit journal. This is a local single-host integrity control, not a tamper-proof remote audit service or multi-host database.

## Live execution boundary

No bookmaker API adapter, credential vault binding, authenticated account-ownership flow, idempotent remote wager reservation, transaction settlement/reconciliation service, jurisdiction policy engine, global kill-switch service, or live monitoring integration is configured by these modules. PlatformBettingLimits.live_execution_enabled defaults to false. Passing the local policy function is necessary but not sufficient for a live wager.

Before live activation, the deployment must implement and independently test:
- approved bookmaker-specific API adapters and delegated credential storage;
- authenticated user identity and bookmaker-account ownership verification;
- atomic idempotency across retries/timeouts and durable wager/settlement ledger;
- independent pre-execution risk service and global/per-user emergency stops;
- jurisdiction and bookmaker-terms review;
- paper trading, integration conformance, operational monitoring, reconciliation and recovery drills;
- protected admin policy configuration and immutable remote audit.

No bookmaker credentials or accounts are connected and no live wagers are executed by this repository change. The wagering authorization covers placing approved wagers from a user's explicitly connected account after every gate passes; it does not authorize deposits, withdrawals, or transfers unrelated to placing those wagers.

## Discovery-to-training authorization revalidation

Training queue entries are delivery records, not standing authorization. On every retry, the current discovery cycle must rediscover the same canonical contract and independently mark it eligible under the current provider allowlist and evidence thresholds. If the contract is absent or newly rejected, the pending entry is retained but not dispatched. A later eligible rediscovery may resume the idempotent handoff. This prevents an old queued approval from bypassing current provider authorization or current data-quality policy.

An authorized provider adapter and configured allowlist are still required. No provider is implicitly trusted, and this queue does not activate bookmaker wagering or model deployment.

## Provider polling identity enforcement

The discovery cycle now checks each adapter's declared provider ID against the configured administrator allowlist before calling its feed method. An unallowlisted adapter is not contacted. Every returned offer must carry the same provider ID as the adapter; a mismatch aborts the cycle before any discovery records or training jobs are written. This prevents an adapter from borrowing another provider's allowlist entry. It does not establish that a listed provider has granted API rights: that still requires contractual authorization and deployment-side credential configuration.


## Durable provider polling scheduler

The polling registry persists each explicitly allowlisted provider's interval, next due time, lease expiry, last attempt/success, consecutive failures and sanitized error code. A poll must atomically claim a due lease before contacting the adapter. A second worker cannot claim the same provider while that lease is active; an expired lease permits crash recovery. Each claim returns a unique opaque lease token; completion must present that exact token while the lease remains active. A worker whose lease expired cannot complete a newer worker's claim. Successful polls reset the failure counter and schedule the configured interval; failures use bounded exponential backoff. All scheduler timestamps must be timezone-aware and are normalized to UTC.

This is a durable single-host SQLite scheduling primitive, not yet an always-running service or distributed scheduler. It does not itself contact providers, create API credentials, establish contractual rights, or turn on model training. A deployment runner must supply an allowlisted adapter, invoke the polling registry, record the discovery outcome, and expose independent health monitoring. Multi-host coordination requires a shared transactional control plane and has not been claimed.


## Scheduled discovery tick integration

`run_scheduled_discovery_cycle` connects the durable polling registry to the existing discovery and training-handoff boundary. Each tick requires an explicit allowlist, provider-specific positive polling interval, timezone-aware clock value, and injected adapter. It contacts only due providers, rejects mismatched provider identities and unauthorized offers, records bounded failure codes/backoff, and excludes failed feeds from that tick's discovery evidence. Pending training handoffs are still revalidated against the current tick's eligible discoveries.

The function is a scheduler tick, not a daemon. It requires an external supervised process to invoke it; no timer, background worker, provider credentials, provider adapter implementation, or live feed has been configured. The polling registry is single-host SQLite and must not be treated as a multi-host coordination service.


### Poll-lease renewal boundary

The durable polling registry now exposes token-bound lease renewal for long-running provider requests. Renewal is accepted only while the caller's exact lease is still live; expired or superseded workers cannot revive or extend it. The renewal primitive is covered by persistence, wrong-token, and expiry tests. The current scheduled discovery tick does not run a heartbeat thread or automatically renew leases while an adapter call is blocked. A supervised runner must integrate periodic renewal before it is used with feeds whose response time can exceed the configured lease. This is not a distributed lease service.


### Provider offer freshness gate

Scheduled discovery now requires every offer to carry a timezone-aware `source_observed_at` timestamp supplied by the provider adapter from provider metadata. The scheduler rejects the entire provider response for that tick if any offer lacks the timestamp, exceeds the configured maximum age (default five minutes), or is beyond the permitted future clock skew (default 30 seconds). Rejected provider responses are backed off and contribute no discovery or training evidence. These timestamps are assertions made by the adapter; a production adapter must preserve source timestamps and establish trustworthy provider clock/provenance. The scheduler does not independently prove the provider's clock or signature. Direct non-scheduled discovery remains a normalization primitive and does not itself enforce freshness.
