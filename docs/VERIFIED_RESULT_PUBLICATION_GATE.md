# Verified Result Publication Gate

## Required gates
1. The input is an independently reconciled `VerifiedResultConsensus` with at least two unique source IDs.
2. Every source is present in the configured registry and passes the selected source-purpose permission check (acquisition by default).
3. Each source-scoped external match ID has an active approved crosswalk mapping to the consensus canonical match ID.
4. Each source has a latest append-only result observation for that exact source-scoped ID.
5. Each latest observation is timestamped after kickoff and no later than publication, marked finished/completed/FT, and agrees with the consensus score. When fixture metadata is present, competition, teams and kickoff must also agree.
6. No pending, investigating or escalated conflict exists for the canonical match.
7. The consensus itself still passes independent-source agreement on fixture identity, kickoff and score.

## Review does not rewrite source evidence
Resolving a historical conflict only changes the review state. It does not alter observations. The latest source-attributed observations must independently agree with the consensus before publication can proceed.

## Persistence and correction policy
Publication receipts are SQLite-backed and immutable. Repeating the same consensus is idempotent. A different consensus for an already-published canonical match is rejected. Corrections require a separately designed, explicitly reviewed supersession workflow; this gate never overwrites a prior publication.

## Boundaries
This is a local gate, not an authenticated multi-user service. Reviewer identity and evidence references are not independently authenticated or dereferenced. Provider identity, external evidence authenticity, source-rights grants, training/commercial permission, betting settlement and production API publication remain separate controls. Registry acquisition permission does not imply model-training or commercial-use permission.


## Concurrency limitation
The registry, identity crosswalk, observation store, conflict queue and publication ledger are separate local stores. Their checks are not protected by one atomic cross-database transaction. Concurrent writers could change an observation or add a conflict after validation but before the receipt is committed. Treat this as a pre-production control; production integration must co-locate the relevant state in one transactional database or introduce a coordinated version/fencing protocol.
