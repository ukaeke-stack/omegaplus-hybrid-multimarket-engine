# Verified result evidence to shadow settlement

This service is the guarded orchestration path for WP25E/WP26. Callers select
stored evidence IDs by trusted source ID. They cannot pass a hand-built
MatchRecord or VerifiedResultConsensus into the service.

## Trust sequence

1. Resolve each selected evidence ID from the exact source's
   ImmutableResultEvidenceStore.
2. Require the stored source identity to equal the configured source.
3. Normalize through that source's AuthenticatedResultNormalizer. On the
   current implementation, this re-verifies the original HMAC timestamp,
   signature, source/key identity, exact raw bytes and body fingerprint.
4. Reconcile the resulting canonical records inside the service using the
   configured ResultSourceTrustPolicy, including distinct independence groups.
5. Only the internally constructed consensus record is sent to
   ShadowForecastLedger.settle_from_match_record.
6. Append authorization and completion events containing the consensus
   fingerprint, policy version, source IDs, independence groups, evidence IDs,
   key IDs, hashes and verification timestamps.

## Failure and recovery boundary

An authorization event is appended before the ledger call. A completion event
is appended after it. These are separate SQLite databases in a normal
deployment, so this is not a distributed transaction. If the process stops
after settlement but before the completion event, the authorization event
remains as a recovery marker; operators must compare it with the ledger before
retrying. The ledger's immutable settlement fingerprint and idempotency rules
remain authoritative for the settlement itself.

The audit event store uses SQLite update/delete triggers and is application-
level append-only, not tamper-proof WORM storage. It does not replace encrypted
backups, restricted filesystem access, external immutable retention or audit
monitoring. The service also exposes an on-demand `settle_available` batch operation. It
scans the configured evidence stores and pending shadow fixtures, but skips a
fixture when one source has multiple stored rows, when sources share an
independence group, when evidence is missing, or when reconciliation fails.
This prevents silent selection among potentially conflicting provider updates.
The batch operation is not a polling scheduler and does not acquire provider
data, provision credentials, validate provider licensing, or create fixture
mappings. An external scheduler may invoke it only after a separately reviewed
acquisition adapter has populated the evidence stores.

## Current scope

This path settles the existing prospective shadow ledger's Over 2.5 outcome.
Direct lower-level ledger methods remain available for tests and controlled
manual/shadow workflows; production automation must call this service and
must not accept arbitrary MatchRecord or consensus objects from callers.
