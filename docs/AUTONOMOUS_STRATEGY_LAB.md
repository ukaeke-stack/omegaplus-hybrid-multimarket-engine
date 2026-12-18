# Autonomous Strategy Research and Production Lifecycle

## Purpose

The Strategy Lab searches for, tests, and ranks candidate forecasting strategies using reproducible historical experiments and prospective shadow forecasts. Under the repository owner's explicit authorization recorded in [Production Autonomy Authorization](PRODUCTION_AUTONOMY_AUTHORIZATION.md), the intended lifecycle extends from research through automatic production deployment when every versioned market release gate passes.

This authorization does not make an unqualified candidate production-ready. The Lab must never promote a strategy merely because it wins on one backtest or a small sample.

## Learning cycle

1. **Observe:** ingest versioned, provenance-backed match, feature, odds, prediction, and settlement records. Preserve the information-availability timestamp for every input.
2. **Discover:** detect newly registered market contracts and verify that the settlement definition, source rights, and required data schema are available.
3. **Generate candidates:** create independent candidates from a versioned strategy grammar for each market. Every candidate records its parent, parameters, code version, market contract, and hypothesis.
4. **Pre-register:** freeze the candidate definition, target market, data fingerprint, temporal folds, benchmark set, metrics, and promotion rule before evaluation.
5. **Evaluate chronologically:** use rolling-origin folds with strict prediction-time feature cutoffs. Keep the final holdout sealed. Compare against simple prevalence/league baselines, the current champion, and a valid market-implied benchmark when timestamped odds exist.
6. **Stress-test:** measure performance by competition, season, home/away cohort, odds band, and data-coverage cohort. Report sample sizes and uncertainty; flag sparse or unstable segments.
7. **Shadow:** run eligible candidates alongside the champion on genuinely future fixtures. Predictions are immutable and timestamped before kickoff.
8. **Promote and deploy:** automatically promote and deploy only when the trusted release controller verifies every pre-registered market gate and deployment prerequisite. Failed or incomplete evidence remains ineligible.
9. **Monitor and recover:** monitor calibration, log loss/Brier score, coverage, drift, service health, and (only with reliable odds and settlement) net returns. Disable unhealthy releases and restore the last known-good version using compare-and-swap safeguards.
10. **Retrain:** schedule or trigger bounded retraining on new settled evidence or detected drift. Retraining creates a new candidate and repeats the complete validation lifecycle; it never silently overwrites the deployed artifact.

## Required experiment record

Each experiment must persist:

- Unique experiment ID and creation timestamp.
- Market catalogue ID and exact settlement contract.
- Candidate strategy ID, parent/champion ID, parameters, hypothesis, and code version.
- Training data fingerprint, source provenance, feature version, and maximum information cutoff.
- Pre-registered temporal folds and untouched holdout identifier.
- Baselines and champion version.
- Per-fold and aggregate metrics, sample sizes, confidence intervals, calibration diagnostics, and segment results.
- Shadow forecast count, timestamp integrity, settlement completeness, and monitoring status.
- Decision state (proposed, evaluated, shadow, qualified, deployed, rejected, retired) plus decision reason and policy version.
- Immutable model artifact digest, deployment release ID, health-check result, and rollback lineage when applicable.

Experiment records and forecast outcomes are append-only. Corrections create new versions; they do not rewrite prior evidence.

## Production release gates

A candidate is ineligible if any of the following is true:

- Training or feature data contains information unavailable at the forecast cutoff.
- The candidate was not evaluated on the same market contract and comparable folds as its benchmark.
- The untouched holdout was used during candidate generation, tuning, or repeated model selection.
- Required sample size, source coverage, settlement completeness, or uncertainty criteria are not met.
- Improvement is limited to one narrow segment while materially degrading other sufficiently sampled segments.
- Calibration deteriorates beyond the market-specific tolerance.
- Performance improvement does not survive multiple-comparison control or a pre-registered minimum-effect threshold.
- Prospective shadow evidence is absent when the market's release policy requires it.
- The immutable artifact, production credentials, protected environment, audit sink, health check, or rollback target is unavailable.

Exact minimum sample sizes, confidence levels, non-inferiority margins, calibration tolerances, and market-specific thresholds must be configured and versioned before experiments run. They must not be chosen after seeing results. Missing policy values block release.

## Autonomy boundaries

Authorized for unattended execution once implemented:
- Discover registered markets and create bounded, independent training pipelines.
- Generate candidate configurations inside an approved strategy grammar.
- Run reproducible offline experiments within compute and data budgets.
- Rank candidates, write experiment reports, and reject weak candidates.
- Start shadow evaluation after data-integrity and leakage checks pass.
- Promote and deploy candidates only after trusted automated release gates pass.
- Monitor, disable, roll back, and retrain under immutable audit controls.

Not included in this authorization:
- Autonomous wagering, bookmaker account access, or movement of funds.
- Bypassing market contracts, data-source rights, quality gates, or deployment safeguards.
- Inventing release thresholds or treating a successful CI run as predictive evidence.

## Durable delivery and recovery substrate

The repository now includes a SQLite-backed transactional outbox with account-scoped event identifiers, immutable event identity, append-only delivery audit and dead-letter records, atomic worker claims, expiring leases, bounded exponential retries, stale-worker rejection, and restart persistence. A synchronous one-batch dispatcher invokes an injected handler and persists success or retry/dead-letter outcomes. Active leases can be renewed before expiry, and expired leases cannot be revived by stale workers. Dead-letter redrive creates a new event identity while preserving the original dead-letter and audit trail. The delivery contract is at-least-once: downstream consumers must deduplicate using the stable event ID because a worker can complete an external side effect and crash before acknowledging it.

The repository now includes a cooperative polling worker with graceful stop checks, bounded runs, cycle-level exception isolation, and injectable cycle/error callbacks. Lease renewal is available through an explicit callback supplied to lease-aware handlers; it is cooperative rather than an independent heartbeat thread. Telemetry callback failures are counted and isolated so a failing metrics or alert sink does not terminate delivery polling. The worker still cannot interrupt a blocked handler, and this in-process loop is not an OS process supervisor. Production integration still requires durable database provisioning/backup, authorization and audit around redrive operations, real metrics/alert delivery, downstream idempotency tests, and failure drills. Until those are integrated and verified, this component does not establish production delivery reliability by itself.

## Current implementation status

The repository currently contains research evaluation and a champion registry, but the registry's documented result is `champion_registered_not_deployed`. The serving runtime, lifecycle orchestrator, deployment adapter, live health monitor, and automatic rollback trigger are not yet fully integrated. The owner's authorization is recorded, but it must not be represented as an active production deployment until the implementation and actual infrastructure have been verified.

## Definition of done

The autonomous lifecycle is operational only when it can reproduce each experiment from its manifest, demonstrate leakage-safe out-of-sample comparison, preserve immutable results, reject underpowered or unstable candidates, complete a prospective shadow cycle, deploy an immutable qualified artifact, verify production health, and automatically roll back a failed release.


## WP43.8 implementation addendum

A cooperative `OutboxWorker` now provides polling, graceful stop checks, bounded execution for controlled runs, cycle-level exception isolation, and injectable cycle/error callbacks. The dispatcher also supports an optional lease-aware handler contract: the handler receives a heartbeat callback and can renew its own active lease during long-running work. Each renewal is persisted in the append-only delivery audit; stale or expired leases remain rejected.

This is cooperative heartbeat, not an independent heartbeat thread. The handler must call the callback often enough to stay within its lease, and a handler blocked in an operation that cannot yield cannot be protected by this mechanism. Production use still needs process supervision, durable database operations and backup, alert delivery/metrics sinks, downstream idempotency tests, and failure drills. The worker and heartbeat additions are not production activation.


## WP43.9 — SQLite backup and recovery verification

The transactional outbox now exposes a consistent SQLite online-backup operation. It verifies the resulting snapshot with SQLite integrity and foreign-key checks before reporting success. A read-only verification helper can independently check an existing backup, and tests reopen the backup as a separate database to confirm event state and append-only audit history survive restoration.

This is a local snapshot/recovery primitive, not a complete production backup service. Production still requires durable off-host storage, encryption and access controls, retention policy, backup scheduling, restore drills, recovery-point/recovery-time objectives, and monitoring. SQLite remains a single-node persistence choice; it is not being represented as a multi-node production database.


## WP43.10 — At-least-once delivery and idempotent consumer boundary

Added a SQLite transactional inbox consumer keyed by `(account_id, event_id)`. It stores a content digest and applies consumer-local database effects in the same SQLite transaction as the inbox receipt. Repeated delivery with the same identity and content is ignored; reuse of the identity with different content is rejected. If the local effect raises, both the receipt and local writes roll back so a retry can safely process the event.

A failure-injection test applies the local effect and then simulates a worker crash before the outbox acknowledgement. After lease expiry and redelivery, the consumer recognizes the duplicate and does not apply the effect twice.

This provides atomic deduplication only for effects in the consumer's same SQLite database transaction. It does not guarantee exactly-once behavior for external HTTP calls, messages, or other systems. Those integrations must use the downstream provider's idempotency key or a transactional integration/outbox of their own.



## WP43.11 — Bounded worker restart controller

Added a deterministic lifecycle controller that creates a fresh cooperative worker after a failed run, applies capped exponential backoff, records running/failed/backoff/stopped/terminal-failure transitions, and stops after the configured restart budget. Tests cover recovery after a transient failure, restart exhaustion, backoff capping, and telemetry callback failure isolation.

This remains an in-process controller around a worker factory. It does not spawn or supervise operating-system processes, terminate blocked handlers, isolate memory, or guarantee recovery after host/process termination. Production still needs an external process/container supervisor (or managed job runtime), durable lifecycle state, health probes, and deployment-level restart policy. A clean worker return is treated as a stopped lifecycle, not automatically restarted.



## WP43.12 — Durable worker lifecycle journal

Added `SQLiteWorkerLifecycleStore`, an append-only event journal for worker running, failed, backoff, stopped, and terminal-failure transitions. The supervisor can write each transition to this journal before notifying its optional telemetry callback. Journal write failures propagate and stop the controller rather than silently losing required lifecycle evidence. The journal stores bounded diagnostic fields and excludes arbitrary worker result payloads.

The journal survives reopening the SQLite file and supports ordered event inspection. It is an audit record only: it does not yet restore restart budgets, resume a worker, or prove whether a process is alive after host failure. The database still needs protected production storage, backup/retention policy, and an external supervisor. SQLite file access and filesystem permissions remain deployment responsibilities.


## WP43.13 — Durable supervisor run recovery and lease ownership

The worker lifecycle store now maintains a separate mutable run-state table alongside the append-only event journal. A caller supplies a stable `run_id` to resume a prior run; the store preserves attempt/restart counters and the configured restart budget. SQLite `BEGIN IMMEDIATE` serializes acquisition, active leases reject a second supervisor, and owner-token compare-and-swap rejects stale supervisors after lease transfer. Stopped and terminal-failure runs cannot be resumed under the same identifier; intentional new runs require a new ID. Restart policy changes are rejected mid-run.

The supervisor now acquires a durable run lease, restores its counters, and persists each state transition. The default lease is one hour and can be configured. This is crash-recovery metadata and single-database ownership, not an OS/container process manager. A worker blocked longer than its lease can lose ownership because this in-process controller cannot renew the lease independently while blocked. Production must use an external process manager and a heartbeat/lease design appropriate to the actual worker runtime. The event journal and run-state update are separate SQLite transactions, so a crash between them remains a recovery edge that requires further atomic-transition hardening and failure-injection tests. Production use also requires protected durable storage, backups, and multi-process deployment validation.


Recovery semantics: reclaiming an expired run whose last persisted state was `running` or `failed` consumes one restart from the existing budget. If that exhausts the configured allowance, the run is durably marked `terminal_failure`; it cannot be resumed under the same ID. A run last recorded in `backoff` has already consumed its restart before the backoff transition and does not consume another on recovery.


## WP43.13 atomic-transition hardening

Supervisor-driven lifecycle transitions now use a single SQLite `BEGIN IMMEDIATE` transaction to append the immutable event and update the recoverable run-state row under the current owner token. If ownership validation or either write fails, both changes roll back. The supervisor no longer performs the audit append and budget update as separate commits. Tests exercise stale-owner rollback and verify that successful supervisor transitions keep the event journal and run-state view aligned.

This closes the identified database crash window for transitions made through the supervisor's atomic API. Direct low-level journal writes remain available for audit/test use and do not mutate run state; production supervisor integration must use `transition_with_event`. This does not remove the need for external process supervision, lease renewal/heartbeat, durable protected storage, or multi-process deployment drills.


## WP43.14 — Cooperative heartbeat and non-revivable lease renewal

The durable supervisor store now exposes lease renewal guarded by both the current owner token and an unexpired lease. A stale or expired owner cannot revive its lease. Atomic lifecycle transitions also reject decreasing attempt/restart counters and validate the lease before appending an event. The supervisor supplies a heartbeat callback to worker implementations whose `run` method explicitly accepts `heartbeat` or keyword arguments; compatible long-running workers must call it periodically while making progress.

This is cooperative renewal, not an independent heartbeat thread or OS/container process supervisor. Workers blocked in non-yielding calls cannot heartbeat, and no external process is started or terminated by this controller. Production still requires a real process/container manager, independent health monitoring, lease-renewal policy, fencing at external side-effect boundaries, and process-kill/restart failure drills. A heartbeat callback must not be treated as proof that a worker is healthy unless the worker invokes it only after meaningful progress.


## WP43.15 — External OS-process supervision primitive

Added a bounded external-process supervisor that launches an explicit argv sequence with `shell=False`, closed inherited file descriptors, detached POSIX process groups, and standard streams disconnected by default. It monitors child exit, supports an injected health probe and stop signal, renews a supplied lease heartbeat while polling, applies capped restart backoff, and enforces graceful termination followed by forced process-group termination. Health-probe or heartbeat failure stops the child before consuming the bounded restart policy. Callback exceptions from the stop signal also trigger child cleanup before propagating.

The implementation is a reusable process-supervision primitive, not a configured systemd/Kubernetes/Windows Service deployment, not a production daemon, and not proof that the host can recover from power loss. POSIX process groups are terminated as a unit; on non-POSIX platforms the standard-library fallback controls the direct child only. Production still requires deployment-specific service-manager integration, process identity/permissions, resource limits, external health endpoints, persistent logs/metrics, lease fencing around side effects, and host-level restart/failure drills. The repository has not enabled live production dispatch or model deployment.


## WP43.16 — Service-manager integration artifacts and independent readiness probe

Added a side-effect-free systemd unit renderer for a non-root service account. Generated units use argv-safe quoted `ExecStart`, a controlled working directory and optional environment file, bounded restart policy, process-group shutdown, memory limits, and systemd hardening directives (including `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict`, and kernel/control-group protections). The renderer validates service identifiers, paths, command arguments, resource limits, and rejects the root service account.

Added an independent loopback-only HTTP readiness probe with a bounded timeout. It rejects non-loopback targets, embedded credentials, unsupported schemes, and redirects; non-2xx responses and network failures are unhealthy. The probe is designed to be passed as the external process supervisor's `health_check` callback.

This is deployable configuration generation, not host installation or activation. No `systemctl` command is executed and no service is installed, enabled, or started from CI. Actual integration still requires an operator-controlled Linux host, review of the service account and writable paths, protected environment-file permissions, resource-limit tuning, an application-owned readiness endpoint, service-manager installation, and host-level restart/stop/rollback drills. The current CI environment does not prove the generated unit starts successfully under the target host's systemd version or sandbox policy.



## WP43.17 — Fail-closed release gates and rollback recommendation

Added a deterministic release-evidence evaluator bound to a market identifier and immutable artifact digest. It blocks release eligibility when required evidence is absent or false, evidence is stale/future-dated, the chronological holdout sample floor is missed, or Brier score, calibration error, or live error rate exceed policy thresholds. Decisions include explicit failure reasons and evaluation timestamps. A separate health/error-rate evaluator recommends rollback when consecutive health failures or live error rates cross configured limits.

These functions only evaluate evidence and return decisions. They do not grant production authorization, deploy artifacts, switch traffic, or execute rollback. Market-specific contracts and thresholds must be independently approved/versioned; values in the library defaults are conservative engineering placeholders, not validated OMEGAPLUS market thresholds. Production activation still requires signed/provenance-bound evidence, an artifact registry, protected deployment credentials, an actual serving runtime, independent telemetry, tested last-known-good artifact restoration, and host-level recovery drills. A recommendation is not a rollback action.


## WP43.18 — Immutable artifact registry and verified rollback planning

Added a SQLite content-addressed artifact registry. Registration hashes the exact artifact bytes with SHA-256 and binds the digest to a market identifier, model version, dataset-lineage references, evaluation-policy version, evidence references, signer key ID, signature algorithm, and creation timestamp. Registry rows are protected against update and deletion; an existing digest cannot be rebound to a different market or manifest.

The initial signing adapter uses HMAC-SHA256 and accepts keys from the caller rather than storing secrets in the repository. This is a shared-secret integration primitive only. It is not production asymmetric signing, hardware-backed key custody, key rotation, revocation, or a trust-root service. Production activation requires an independently managed signing service or asymmetric signatures with protected private keys and an audited public-key trust store.

Verification recomputes the artifact digest, checks the requested market binding, resolves the signer key by key ID, and validates the manifest signature. The rollback planner requires an explicit authorization flag and a verified target artifact for the same market; it emits a verified plan but deliberately does not contact or mutate a production deployment. A real deployment adapter, protected credentials, compare-and-swap release state, and tested restoration drills remain prerequisites.

The registry is a local SQLite implementation. It does not yet provide remote immutable object storage, backup/restore guarantees, multi-host concurrency validation, signer rotation/revocation, or production-grade asymmetric key management. HMAC key material must be injected at runtime and must never be committed to source control.

## WP43.19 — Controlled deployment adapter and release execution boundary

Added a provider-neutral ControlledDeploymentAdapter. It evaluates the configured release policy, retrieves artifact bytes only after registry signature/digest/market verification, and passes the verified artifact to an injected deployment target. The adapter is disabled by default and has no built-in provider credentials, host access, or production endpoint.

The adapter maintains a local release-state record and an operation journal. It requires an expected-current-release compare-and-swap value, a unique idempotency key, and explicit target success confirmation before advancing local market state. Replays of a completed idempotency key do not call the target again; reusing a key for a different operation is rejected. An ambiguous target exception is recorded as outcome_unknown and blocks automatic retry until reconciliation, because the target may have applied the change before its response was lost.

Rollback uses the same verified artifact retrieval and compare-and-swap boundary, and requires an explicit rollback authorization flag. The adapter is a tested orchestration primitive, not an activated production integration. A real target must independently implement atomic compare-and-swap and idempotency semantics, provide a reconciliation/readback API, secure credentials outside the repository, and pass host-level deployment and recovery drills. Local SQLite state must be backed up and protected; it is not a distributed deployment control plane.

## WP43.20 — Provider-readback reconciliation and crash recovery

Extended the deployment target contract with a read-only release-state lookup. An operation recorded as outcome_unknown can now be reconciled without repeating the external activation call. Reconciliation accepts only a readback that identifies the same market and either proves the exact intended release ID plus artifact digest, or proves that the provider remains at the operation's expected prior release. Exact intended-state confirmation advances local release state and marks the operation successful; confirmation of the prior state marks it not applied without advancing local state. Any other market/release/digest combination remains unresolved.

Every completed or unavailable readback attempt is recorded in a separate append-only reconciliation event table. Reconciliation can be retried after process restart using the durable operation journal; terminally reconciled operations return their existing status and do not call the provider again. Tests cover ambiguous success, confirmed non-application, duplicate reconciliation, and reopening the local SQLite journal after restart.

This remains an adapter contract and test-double verification, not a production provider integration. A real target must implement authenticated, strongly consistent readback for the requested market and return trustworthy release IDs and artifact digests. Eventual consistency, stale provider caches, or an unauthenticated readback must not be treated as proof. The local SQLite journal remains single-node state; it is not a distributed lock or production control plane.

## WP43.21 — Digest-bound deployment compare-and-swap

Hardened deployment state transitions so compare-and-swap binds both the expected prior release ID and its artifact digest. A release identifier alone is not sufficient evidence of the current artifact: providers can reuse labels, or a label can point to different bytes. The target contract now receives both expected values, and the local adapter rejects incomplete or mismatched pairs before making an external call.

The durable operation journal stores the expected prior digest, and idempotency keys are bound to that prior-state identity as well as the intended market, release, artifact digest, and operation. Reconciliation now classifies an operation as not applied only when provider readback matches both the expected prior release ID and expected prior digest. A matching release ID with a different digest remains unresolved and cannot advance local state. Existing SQLite journals are upgraded additively with the new nullable column; legacy ambiguous records without prior digest evidence will fail closed rather than being treated as confirmed non-application.

Tests cover digest mismatch during readback and idempotency-key reuse with a different expected prior artifact. This improves local orchestration correctness but does not prove a real provider enforces the same atomic compare-and-swap. Provider-side CAS, authenticated strong readback, and concurrency/failure drills remain mandatory before production activation.


## WP43.22 — Strict provider contract and control-plane readiness validation

Added a strict provider readback parser used by deployment reconciliation. It requires the requested market identity, a valid lowercase SHA-256 digest (or an explicit null/null pair for an uninitialized target), an ISO-8601 timezone-aware observation timestamp within a bounded freshness window, an explicit authenticated assertion, strong consistency, and a non-empty provider revision. Malformed, stale, future-dated, unauthenticated, weakly consistent, incomplete, or cross-market readbacks remain unresolved and cannot advance local deployment state.

Added a production control-plane prerequisite validator covering remote durable journaling, asymmetric signing, managed key custody, protected immutable artifact storage, target identity, authenticated strongly consistent readback, atomic digest-bound CAS, provider idempotency, independent monitoring, tested rollback, and multi-host validation. It reports missing controls only; it neither activates deployment nor proves that a configured provider actually implements them.

Tests cover valid readback, market mismatch, malformed digest, authentication and consistency failures, missing metadata, stale/future timestamps, initial empty state, and missing production controls. The provider contract is still exercised only with test doubles. Live provider conformance, concurrent CAS races, duplicate idempotency behavior, authentication verification, and failure/recovery drills remain unproven until a real authorized integration environment is configured. Production activation remains disabled.


## WP43.23 — Deterministic provider concurrency and idempotency conformance harness

Added a thread-safe fake-provider harness that exercises atomic compare-and-swap against both the expected prior release ID and digest. Tests verify that concurrent contenders cannot both win the same initial-state transition; an identical idempotency replay returns the recorded outcome without applying twice; reuse of a key with changed payload is rejected; stale release/digest expectations do not mutate provider state; and a simulated timeout after application can be safely replayed under the same idempotency key without a second apply.

These are deterministic test-double conformance tests only. They do not prove that any real hosting provider implements atomic CAS, durable idempotency, strongly consistent reads, or safe timeout semantics. The existing readback field `authenticated=True` is an asserted property in the fake contract, not cryptographic verification: a production integration must verify a signed response or use an authenticated transport with an explicitly trusted peer/identity, bind the response to the requested market and nonce/request context, and fail closed when that verifier is absent. The current adapter has no such live trust verifier configured. Production deployment therefore remains disabled pending real-provider integration, cryptographic/transport trust verification, multi-host race tests, and operational rollback drills.


## WP43.24 — Trusted provider readback verification boundary

The controlled deployment adapter now requires an injected `ProviderReadbackVerifier` before it will parse or use provider readback for reconciliation. Missing verifier configuration, a false verification result, or a verifier exception is recorded in the append-only reconciliation audit and leaves the operation unresolved; it cannot advance local release state. The verifier contract requires an implementation to authenticate the provider through a signed response or trusted authenticated transport/peer identity and bind the response to the requested market. The response-body `authenticated=True` field remains a claimed property only and is not treated as proof of identity.

Tests inject a deliberately limited fake verifier to exercise the control flow and verify fail-closed behavior when the verifier is missing, rejects the response, or raises. This does not implement or certify production cryptography: no asymmetric signature algorithm, trust-root/key rotation service, authenticated provider transport, nonce/replay protection, or live provider verifier is configured in this repository. Production reconciliation remains blocked until a real verifier is implemented and validated against the selected provider.

## WP43.25 — Durable provider challenge replay protection

Added a standard-library SQLite replay-state primitive for provider verification challenges. A challenge is bound to a unique request ID, unique nonce, market ID, provider identity, issue time, and expiry time. Consumption is serialized in an immediate transaction; either identifier being reused is rejected, and the consumed record survives process restart. Invalid, expired, excessively long-lived, or future-issued challenges fail closed. Persistent databases use WAL and synchronous FULL.

The component deliberately does not claim to verify signatures or provider identity. A production verifier must first authenticate canonical response bytes with an established cryptographic library or authenticated transport, validate the trusted provider identity and all signed request-context fields, and then consume the challenge. The repository has no cryptographic dependency or configured provider trust roots, so no signature algorithm has been hand-rolled and no production verifier is claimed. This primitive is not yet wired to a live provider; production reconciliation remains blocked until an end-to-end verifier integration and provider conformance tests are available.

## WP43.26 — Authenticated provider response trust boundary

Added a provider-response trust orchestrator that accepts an injected authenticator and a durable replay store. It rejects missing verifier configuration, empty response/signature/key identity, verifier exceptions or rejection, and mismatched request ID, nonce, market, or provider identity. Only after the authenticator returns an explicit true result does the boundary atomically consume the challenge; expired, invalid, and replayed challenges are rejected. The authenticator contract requires verification of a canonical signed representation covering the response bytes and all envelope context fields.

Tests use a fake authenticator solely to exercise ordering, context binding, failure handling, and replay prevention. No signature algorithm, key parser, trust-root store, provider public key, or live transport identity is configured. The fake tests are not cryptographic conformance evidence. The boundary is an integration primitive and is not yet connected to a real provider or the controlled deployment adapter; production remains disabled until a real established-library verifier and live-provider conformance suite are implemented.


## WP43.27 — Ed25519 provider response verification

Added a concrete verifier using the established Python cryptography package. Ed25519 is
pinned in a versioned canonical representation; the algorithm is not negotiated from
provider-controlled input. Signed bytes bind the response body, key ID, provider ID,
market ID, request ID, nonce, and UTC-normalized issue/expiry timestamps. Trusted
public keys are allowlisted by key ID and provider. Unknown, malformed, wrong-provider,
and revoked keys fail closed. Replacing the configured key set supports key rotation.

Only public keys are accepted by this library. Private-key custody, secure distribution,
rotation orchestration, and provider-side signing remain deployment responsibilities.
Deterministic tests use ephemeral local Ed25519 keys; they do not prove real provider
signing behavior, key provenance, transport identity, or operational key management.
The verifier is not yet wired to a live provider integration or production target.
Production remains disabled pending managed trust-root configuration, provider
conformance, deployment integration, and independent infrastructure checks.


## WP43.28 — Signed provider readback and replay integration

Added `Ed25519ProviderReadbackVerifier`, implementing the controlled deployment
readback-verifier contract. It decodes a signed envelope, verifies Ed25519 over the
canonical response, compares the signed body byte-for-byte with returned readback
claims, binds the expected market, and consumes the registered request ID/nonce
through durable replay protection. The request ID and nonce come from an injected
challenge lookup registered by the caller before the readback request; they are not
accepted from the provider response as their own authority.

Tests cover valid signed readback, exact replay, wrong request challenge, market
mismatch, changed claims, invalid signatures, malformed envelopes, and an end-to-end
controlled-deployment reconciliation using the real verifier. The integration test
uses a local fake provider and ephemeral test key; it is not live provider conformance.

The challenge registrar/lookup, managed public-key source, provider signing
implementation, authenticated network transport, and actual deployment target remain
external. The verifier must be explicitly injected into `ControlledDeploymentAdapter`;
it does not enable deployment. Production remains disabled pending live provider
conformance and infrastructure validation.


## WP43.29 — Durable request-scoped provider challenge issuance

Added a SQLite-backed challenge registry that issues independent opaque request IDs and nonces for each outbound provider request, even when several requests target the same market concurrently. Each record binds market, provider, issue time, and expiry. Lookup requires the exact request ID, market, and provider; expired or mismatched challenges fail closed. Persistent databases use WAL and synchronous FULL, and challenge records survive process restart.

The signed-readback verifier now resolves the registered challenge using both the expected market and the request ID carried inside the signed envelope. It then compares the resolved request ID and nonce against the signed envelope before durable replay consumption. This removes the prior market-only lookup ambiguity when multiple requests for one market are outstanding.

The registry is a local persistence primitive. It is not yet wired into a real provider request client or the DeploymentTarget.read_release transport; the integration must issue the challenge before sending the request and include its request ID/nonce in the provider signed response. No live provider credentials, signing key, or provider-side implementation are configured. Trusted public-key configuration and operational rotation/revocation also remain external. Production deployment remains disabled.


## WP43.30 — Managed provider trust-root configuration and key lifecycle

Added a strict versioned JSON trust-bundle parser and injected configuration-source contract. Bundles contain only Ed25519 public keys, provider bindings, key IDs, explicit revocation flags, a stable store identity, and a monotonically increasing version. Unknown/missing fields, unsupported schema versions, empty bundles, duplicate IDs, malformed base64, invalid key lengths, and invalid types fail closed. The loader does not fetch network resources, inspect ambient environment variables, or accept private keys.

Added an atomic in-process trust snapshot manager. Updates require the same store identity and a strictly higher version; a key ID cannot be rebound to another provider, and once revoked it cannot be re-enabled under the same ID. A new key ID is required for a replacement key. `ManagedProviderResponseAuthenticator` resolves the current snapshot for each verification, so accepted rotation/revocation takes effect without rebuilding the readback verifier.

This is configuration parsing and in-process lifecycle enforcement, not a managed secrets service. A production deployment must supply an authenticated, integrity-protected configuration source with access controls, audit history, rollback protection across process restarts/hosts, staged rotation, emergency revocation, and provenance for provider public keys. The repository contains no real provider key material or private keys. The provider request transport and deployment target remain unconfigured; production stays disabled.

WP43.29 CI exposed a stale test callback signature in the controlled-deployment integration fixture after the verifier moved to request-scoped lookup. The fixture was corrected to accept both market ID and request ID; no verifier checks were weakened. CI for the correction and WP43.30 changes is pending.


## WP43.31 — Durable trust-store version and revocation enforcement

Extended `ProviderTrustStoreManager` with an optional SQLite-backed durable mode. The current trust snapshot is stored as a strict public-key-only bundle with a single authoritative store identity and version. Persistent databases use WAL and synchronous FULL. Every snapshot read reloads the persisted authoritative version, so separate manager instances observe accepted changes rather than relying on stale process-local state.

Updates execute under `BEGIN IMMEDIATE`, reload the current durable snapshot inside the transaction, validate the version transition and sticky revocation rules against that authoritative state, then atomically replace the snapshot. Two processes cannot both overwrite the same prior version; stale or competing updates fail closed. Restarting with an older bootstrap bundle is rejected when durable state has advanced, and revocation cannot be undone by a later process or a higher-version bundle. The in-memory mode remains available for isolated tests; callers must explicitly configure a persistent database for durable guarantees.

This is a single-host SQLite persistence mechanism, not a distributed consensus service or remote managed trust provider. The database still requires protected filesystem permissions, encrypted/managed backups, host-level access controls, monitoring, and disaster-recovery procedures. It does not authenticate the source bundle; integrity and provenance of initial/update bundles remain the responsibility of the injected trusted configuration source. Multi-host deployment must use a shared strongly consistent control plane with equivalent transactional compare-and-swap and anti-rollback guarantees. Production remains disabled.


## WP43.32 — Authenticated trust-bundle provenance and tamper-evident audit

Added an Ed25519 signed trust-bundle wrapper. Verification pins the signing algorithm, requires an explicitly injected root-key allowlist, validates a strict wrapper schema, and verifies a domain-separated signature over the exact embedded bundle bytes before parsing the provider public-key bundle. Unknown signing key IDs, malformed signatures, unsupported wrapper versions, extra fields, and payload tampering fail closed. No root private key or production signing key is stored in the repository; root public keys are supplied by the caller.

Added a SQLite append-only trust audit journal. Each accepted/rejected event records the store identity, version, SHA-256 payload digest, previous event hash, and current event hash. Writes use immediate transactions; update/delete triggers reject ordinary row mutation, and a verifier recomputes sequence continuity and the complete hash chain. The audit store is currently a separately invoked component; it is not yet transactionally coupled to `ProviderTrustStoreManager.replace`, and an attacker with database-file/DDL control could rewrite the database and triggers. Production use therefore requires a protected remote append-only/WORM audit sink, independent signatures or external anchoring, access separation, and an atomic updater integration that cannot change trust state without durable audit evidence.

The WP43.31 CI failure was a test expectation error: the test attempted to restart from a stale bootstrap bundle while the implementation correctly rejected it. The test now asserts rejection, then restarts using the current persisted version and verifies the revocation remains present. The security check was not relaxed. WP43.32 CI is pending.


## WP43.33 — Atomic trust-state and audit integration

`ProviderTrustStoreManager` now creates a trust-state table and a hash-chained audit table in the same SQLite database. In durable mode, every accepted trust snapshot update and its `accepted` audit event are written within the same `BEGIN IMMEDIATE` transaction. A rejected state transition (for example, version rollback, provider rebinding, or revocation undo) writes a `rejected` event in that transaction and commits the audit record without changing the active trust snapshot. If audit insertion fails, the trust-state update rolls back; if the state update fails, no accepted event is committed. Audit rows are protected against ordinary UPDATE/DELETE operations by SQLite triggers, and the manager exposes audit-chain verification and event inspection.

Tests verify accepted update + audit atomicity, rejected transition audit without state mutation, audit-chain validity, and detection of a modified audit row after deliberately dropping a local trigger in the test. The separate `SQLiteProviderTrustAudit` helper remains available as a standalone journal, but durable trust updates should use the manager's integrated journal to obtain the same-database transaction guarantee.

Scope limits: this transaction guarantee applies only when the manager is configured with a persistent SQLite database. In-memory mode does not provide durable audit. The SQLite file and schema remain vulnerable to a privileged host/database attacker who can alter the file, drop triggers, or restore an old backup; hash chaining detects ordinary row tampering but is not an external trust anchor. This is single-host transactional atomicity, not multi-host consensus. Signed-bundle verification is a separate prerequisite and is not automatically invoked by `replace`; the caller must verify provenance before submitting a snapshot. Production still requires an authenticated updater pipeline that verifies the signed wrapper, performs the durable update, exports audit evidence to independently protected remote WORM storage, anchors the chain externally, and has recovery tests. Production remains disabled.


## WP43.34 — Signed-bundle verification in the atomic trust updater

Added `ProviderTrustStoreManager.replace_signed`. This durable-only entry point accepts the exact signed wrapper bytes, an explicitly injected Ed25519 root public-key allowlist, and the expected trust-store identity. It verifies the signed wrapper and parses the embedded strict provider-key bundle before any state mutation. The verified candidate must match the caller-pinned store identity. A valid update then commits the trust snapshot and an `accepted` audit event in the same SQLite transaction; the audit digest is over the exact signed wrapper bytes, preserving provenance of the submitted artifact rather than only its normalized parsed form.

Malformed wrappers, unknown roots, invalid signatures, payload tampering, and store-identity mismatch produce a `rejected` audit event containing the exact submitted-payload digest and current persisted version, without changing active trust state. A validly signed but stale or policy-invalid candidate is also recorded as rejected by the existing transition transaction. If audit insertion fails during an accepted update, the trust-state write rolls back. The new tests cover valid signed promotion, invalid-signature rejection audit, and simulated audit-insert failure with no state advancement.

The lower-level `replace(snapshot)` method remains available for callers that have independently verified provenance; it does not itself enforce signature verification. Production callers must use `replace_signed` or an equivalent controlled wrapper and must not expose raw `replace` as an untrusted update endpoint. The root public-key allowlist is still injected by the caller and needs protected root custody, rotation/revocation and independent approval. Rejected-event logging itself depends on the same local SQLite database and can fail if that database is unavailable. Local SQLite remains single-host and can be rewritten by a privileged host attacker; remote WORM audit export, external hash anchoring, multi-host coordination, live provider conformance and operational recovery remain outstanding. Production remains disabled.


## WP43.35 — Signing-root lifecycle, staged rotation, and revocation

Added `ProviderSigningRootManager` as a separate, durable root-of-roots trust layer for signing provider trust-bundle updates. Its strict versioned bundle contains stable root key IDs, raw Ed25519 public keys, revocation state, and optional ISO-8601 validity bounds that must include an explicit UTC offset. Private keys are never accepted or stored.

The initial root snapshot is an out-of-band bootstrap trust anchor supplied by the deployment operator. It is not self-authenticating: the repository does not establish trust in a root list merely because that list is signed by a key contained within itself. After bootstrap, every root-set update must be signed by a currently active, time-valid root already in the persisted trust set. A staged rotation can add a second active root, verify that it works, then use the new root to revoke the old one. At least one non-revoked root must remain active.

Root-store identity is fixed and versions must increase. Existing root IDs cannot be deleted or rebound to different public-key bytes; revocation is sticky and a revoked root cannot be reactivated. Root validity is checked at resolution time using timezone-aware UTC instants. The update lock spans signer resolution, signature verification, transition validation, and persistence to prevent a concurrent revocation race. Root state and a SHA-256 hash-linked audit record are committed in one SQLite transaction; ordinary audit UPDATE/DELETE operations are blocked by triggers. The manager reloads persisted state after restart and rejects a stale bootstrap snapshot.

Tests cover staged dual-root overlap, rotation using the new root, revocation of the old root, rejection of a revoked signer, restart persistence, key-ID rebinding, version rollback, and validity-window enforcement. These tests use ephemeral test keys and a local SQLite database; they do not establish production root custody, external approval, remote immutable audit, multi-host consistency, or live service integration.

**Integration boundary:** the existing `ProviderTrustStoreManager.replace_signed` still accepts an explicitly injected public-key mapping and is not yet automatically backed by this new manager. Production callers must not treat the new root manager as integrated merely because it exists; the next integration step must route provider trust-bundle signature verification through the managed root resolver and remove uncontrolled per-call root maps from production paths. Production remains disabled.


## WP43.36 — Managed signing-root integration in provider trust updates

Added a managed verification mode to `verify_signed_provider_trust_bundle`. Callers may now resolve the wrapper's signing key through a `ProviderSigningRootManager`, which enforces persisted root state, revocation and validity windows, rather than supplying a freely constructed key map. Exactly one trust source is required. The provider trust manager exposes `replace_signed_managed`, which uses this resolver and retains the existing durable transaction that commits accepted trust state with the exact signed-wrapper digest audit event. Invalid, unknown or revoked signing roots are rejected and the submitted wrapper is recorded as a rejected audit event without changing provider trust state.

Integration tests exercise a managed-root-signed provider trust update, rotate the root authority, revoke the previous root, and confirm that a later update signed by the revoked root is rejected and audited. The original `replace_signed(trusted_signing_keys=...)` method remains for compatibility and controlled tests; it is not the production integration path. Production callers must use `replace_signed_managed` and must provision the root manager from an out-of-band bootstrap trust anchor. This code does not automatically rewire external deployment services or remove every legacy call site; a repository-wide call-site audit and runtime configuration enforcement remain required.

The root manager and provider trust manager currently use separate SQLite databases in the integration tests. Atomicity spans provider trust state and its provider audit, while root authority state is independently durable; this is not a distributed transaction. Local SQLite remains single-host and is not protected against a privileged host/file attacker. External key custody, signed bootstrap delivery, remote immutable audit/anchoring, multi-host consistency, live provider conformance and production deployment remain outstanding.


### WP43.36 CI correction and concurrency hardening

The first WP43.36 CI attempt exposed two integration defects: a literal escaped newline in a Python import, and a test fixture signing with the default key ID rather than the managed root ID. Corrected both without relaxing verification. A further review found that resolving a root and then releasing the root lock before the provider trust commit could permit a revocation race. Added a managed `verification_lease()` and hold it across signature verification, rejection audit or accepted provider-state-plus-audit commit. This serializes root rotation/revocation against managed provider trust updates within the process. It does not create a cross-database distributed transaction or protect against external privileged database modification. CI for the corrected head is pending.


## WP43.37 — Pin managed signing-root authority identity

Hardened the managed provider trust-update boundary to require an explicit expected signing-root store identity in addition to the provider trust-store identity. While holding the signing-root verification lease, the update path reads the persisted root snapshot and rejects a manager whose root-store identity differs from the configured authority. The rejection is recorded against the exact submitted wrapper digest and does not advance provider trust state. This prevents accidentally wiring a valid but unintended root manager into the provider trust update path. Tests cover mismatched root authority identity and rejection auditing. This is identity pinning inside the managed update API; repository-wide production caller migration, external root custody, remote immutable audit and multi-host coordination remain separate requirements.


## WP43.38 — Repository production call-site audit

Audited the complete Python application source tree at the WP43.37 head (`74d06762432fd4247dca0e37969baa0fa3dc0df2`): all 81 Python files under `src/omegaplus_engine`, including all 40 strategy modules, plus the repository's Python script entrypoint. The audit found no application-level invocation of `ProviderTrustStoreManager.replace_signed`, `replace_signed_managed`, or construction of `ProviderSigningRootManager` outside the trust-management implementation itself. The managed response authenticator is a library adapter, not a production service wiring point. The current repository therefore has no production provider-trust updater call site to migrate or enforce; claiming that the production path is now managed would be inaccurate.

The remaining integration is an explicit blocker, not a successful migration: a production provider configuration/update service must be added and wired to the actual provider request/readback runtime. It must receive the pinned provider trust-store ID and signing-root store ID from protected deployment configuration, initialize durable stores from independently provisioned bootstrap material, expose only the managed signed-update operation, and keep legacy mapping-based updates out of production. The application serving/deployment runtime and external secret/audit infrastructure are still absent. No live provider credentials, secrets, production environment, or deployment settings were changed by this audit.

Audit scope was application Python source, not a proof about external infrastructure or dynamically loaded code. CI validates the repository test suite; it does not prove production wiring or live provider conformance.


## WP43.39 — Managed provider-trust runtime integration

Added `ManagedProviderTrustRuntime` as the production-facing owner of the durable provider trust manager and signing-root manager. Construction requires independently supplied bootstrap snapshots, two distinct durable SQLite file paths, and pinned provider/signing-root store identities. Startup checks both persisted identities and both audit chains; startup fails closed on identity mismatch or audit-integrity failure. The runtime exposes signed provider trust updates only through `replace_signed_managed`, always passing both pinned identities. It does not expose the legacy caller-supplied signing-key mapping path.

Added runtime tests for an accepted signed update through the pinned managed root, invalid signature rejection without trust-state advancement, bootstrap identity mismatch, and rejection of in-memory/non-durable database configuration. Test signing keys are generated only in test code.

This is a runtime integration primitive, not deployment activation. The caller must still securely load bootstrap snapshots and database paths from protected deployment configuration and wire this runtime into an actual provider update/request service. No secret manager, remote immutable audit sink, multi-host database, real provider key, provider-side signing, live transport authentication, or production deployment target was provisioned. CI for the runtime commits is pending/unreported; no pass is claimed.
