# Autonomous market discovery and per-user betting controls

## Market discovery

The discovery layer accepts normalized offers from explicitly authorized provider adapters. Each offer must identify the event scope, market family, selection schema, line, period, and exact settlement rules. The canonical contract fingerprint excludes provider names and provider-specific market IDs but includes every settlement-defining field.

Equivalent offers from different bookmakers are deduplicated into one market contract. Offers with different settlement rules remain separate contracts. Discovery ranks contracts using data coverage, settlement reliability, sample size, source quality, competition coverage, usefulness, and resource cost. Unlicensed sources and offers below any configured threshold remain visible as rejected discoveries with explicit reasons; they cannot enter training.

The current discover_markets implementation is a deterministic normalization/ranking primitive. A production provider adapter, scheduled feed polling, persistent discovery registry, admin policy service, data-readiness connector, and automatic handoff into per-market training are still required. The function does not scrape bookmakers or invent market availability.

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

No credentials, account access, deposits, withdrawals, or real wagers are activated by this repository change.
