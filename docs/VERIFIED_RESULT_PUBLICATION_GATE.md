# Verified Result Publication Gate

## Decision contract
`verify_result_for_publication` returns a canonical `VerifiedResultConsensus` only after all gates pass. Any missing or inconsistent evidence fails closed with `ResultPublicationBlocked`.

## Gates
1. Every provider result record has a source-scoped match ID explicitly mapped to the requested canonical match by the caller's active approved crosswalk.
2. Every result source is in the configured result-source trust policy and is unique.
3. Result observations must also map to the same canonical match.
4. Cross-provider fixture/result observation disagreements are detected and persisted in the conflict review queue.
5. Any disagreement still present in the latest observations blocks publication, even if a reviewer has resolved the historical queue case. A review decision is not a source-data correction.
6. Every result record must have a matching latest source-attributed observation marked finished/completed, with an identical score.
7. Pending, investigating or escalated historical conflicts for the target canonical match block publication.
8. The independent result records must still agree on fixture identity, kickoff and full-time score under `reconcile_result_sources`.

## Resolution does not override consensus
A reviewer may resolve a conflict only with recorded reviewer identity, evidence reference and rationale. Resolution changes the queue state but does not correct source observations. The gate therefore continues to block while the same disagreement remains in current observations. Publication can proceed only after a later source observation removes the discrepancy and all source records match their latest observations.

## Integration boundary
The caller must supply a current approved identity mapping, authorized observations and a correctly governed trust policy. This module does not itself query the crosswalk database, authenticate reviewers, verify external evidence, publish to an API, settle bets, or grant data/model rights. It is a pure gate around the existing consensus function plus the local review ledger; production wiring and authorization remain separate tasks.
