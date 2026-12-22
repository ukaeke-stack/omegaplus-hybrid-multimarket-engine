# OMEGAPLUS engineering status — 2026-12-22

## Repository and change-control snapshot

- Canonical repository: `ukaeke-stack/omegaplus-hybrid-multimarket-engine`
- Default branch: `main`; work remains isolated on `architecture/next-gen-rebuild`.
- Architecture/data-integrity work is tracked in draft PR #765:
  https://github.com/ukaeke-stack/omegaplus-hybrid-multimarket-engine/pull/765
- PR #765 is open, draft and unmerged. No production deployment or wagering integration was performed.
- The open-PR queue remains large and fragmented. Before extending a domain, inspect its existing PRs and avoid creating duplicate data stores or competing polling paths.

## Verified engineering outcomes

### Historical archive

The Football Charts / Devetak 2026.10 Zenodo release was acquired through GitHub Actions and validated remotely. The current documented audit reports:

- 76,991 source rows; 92 competitions; 42 countries.
- 76,986 timezone-aware kickoff timestamps and five missing kickoffs.
- Two duplicate fixture keys (four rows); one duplicate key has conflicting full-time scores. Both keys are quarantined from profiling pending reconciliation.
- 76,987 rows remain after duplicate-key quarantine; 76,982 have timezone-aware kickoffs; five lack complete fixture keys.
- The duplicate-quarantined descriptive profile reports 39,155 Over 2.5 labels (50.8592%), 76,902 valid half-time scores and 76,845 complete goal-timing rows under the profiler's rule.
- Coverage in the Africa country entries is limited to Algeria, Egypt and Morocco. No Nigeria NPFL competition is present.

The archive is a kickoff-and-label source, not a point-in-time feature source. Auxiliary half-time and goal-timing defects remain quarantined/flagged, not imputed. The Over 2.5 base rate is descriptive only and is not predictive performance.

### Result-availability evidence pilot

The expanded Wayback probe completed for six unique fixtures and seven official-page URLs:

- 10 archived captures returned and examined.
- Three pages matched the bounded team/score context.
- Zero CDX query errors; three archived-page fetch timeouts.
- Four URL rows had no positive candidate.

All three positive candidates remain pending manual review. Capture timestamps are upper bounds showing that the result was visible no later than the capture; they are not first-publication timestamps. A missing capture or match is not evidence that a result was unavailable.

### Evidence-gated feature dataset

The branch now has:
- A typed availability-evidence contract that keeps explicit publication time, archive capture upper bounds, provider processing time and unknown timestamps separate.
- Human-review metadata and strict serialization validation.
- A feature-dataset gate requiring reviewed result evidence that identifies the exact teams and full-time score.
- Strict chronological history: only earlier kickoffs whose reviewed availability evidence is usable by the target kickoff can contribute to prior-form features.
- A training cutoff for target labels, with target scores excluded from model-input snapshots.
- Regression tests for malformed evidence, timestamp semantics, identity/score mismatch, target cutoff and history leakage.

These controls are necessary but not sufficient to establish a production training dataset. Strict chronological training eligibility remains **zero** because the current pilot has no manually verified evidence rows and the feature archive itself is not point-in-time complete.


### Provider-rights provenance and capture-ledger integrity

- The read-only provenance auditor now includes the append-only `provider_observations` ledger alongside the three normalized observation stores.
- Authorized ledger writes require a complete rights record, canonical competition/purpose scopes and a fingerprint that reconstructs exactly from the persisted metadata. Incomplete or altered provenance is rejected before persistence.
- Idempotent retries compare the full rights record; the same payload cannot silently reuse an earlier observation while replacing its approval/reviewer/scope metadata.
- A deterministic hash-chain checkpoint module and CLI now detect post-checkpoint row mutation, missing/reordered rows, checkpoint-link changes and checkpoint-digest changes. Checkpoint records are append-only under normal SQL access.
- CLI: `python scripts/observation_ledger_checkpoint.py --database PATH --create` creates a checkpoint; omit `--create` to verify.
- Checkpoints stored in the same SQLite file detect ordinary database-level tampering, but cannot defend against a privileged actor rewriting both observations and all checkpoints. Export checkpoint digests to an independently controlled system for that stronger threat model.
- Checkpoint integrity is now included in the authorization-provenance database audit. No provider collection has been enabled by this work.

## CI findings and remediation

- Python CI passed on commit `f806dfc0f50c73d495b7c1e74c95f9281edd1082`, workflow run 50995845264: **862 passed in 3.17 seconds**.
- Three intermediate CI attempts failed on the same test setup defect: a provider authorization fixture declared an effective date earlier than its review date, violating the new authorization invariant. The fixture chronology was corrected in follow-up commits; the later full-suite run passed.
- The dedicated WFD chronological readiness workflow was skipped on this branch because its configured branch condition does not include `architecture/next-gen-rebuild`. This skip is not a successful data-readiness audit.
- The latest successful full-suite run validates Python tests at that commit only. It does not validate model calibration, market value, or production readiness.

## Component disposition

| Component | Decision | Evidence-based reason |
|---|---|---|
| Canonical match schema v2 | Retain and extend carefully | Explicit precision/provenance supports kickoff chronology. |
| Observation/raw evidence ledger | Retain; consolidate interfaces | Immutable hashes and source metadata are foundational; avoid duplicate ledgers. |
| Provider adapters | Refactor behind contracts | Provider parsing must remain separate from canonical evidence and rights. |
| Fixture/result identity | Retain and harden | Conflicts and fuzzy identity must never silently enter training. |
| Pre-match features | Retain; require point-in-time lineage | Feature-level availability is still incomplete. |
| Chronological validation | Retain; common release gate | No market can bypass an untouched chronological holdout. |
| Poisson/Dixon–Coles | Retain as research baselines | Complexity is premature while strict data eligibility is zero. |
| Market contracts/settlement | Retain; independent per-market gates | Shared score data does not prove every market target is ready. |
| Legacy v1 contract | Compatibility refactor | Retire only after caller and dependency audit. |
| Duplicate infrastructure | Audit and consolidate | Multiple stores can create conflicting authorities. |
| Advanced ML/quantum candidates | Defer | No verified evidence of incremental improvement over baselines. |

## Immediate next engineering priorities

1. Manually review the three pending archived official pages and record reviewer identity/time and exact source-content evidence; do not auto-promote candidates.
2. Expand the evidence pilot across more top-flight competitions/seasons only where official page URLs and fixture identity can be verified. Measure evidence yield before scaling.
3. Find a lawful, reusable NPFL source. GOAL API currently requires an API key and needs terms/retention review; no credential or paid access was activated. Do not ingest repositories without a visible reuse licence or proprietary datasets.
4. Inspect the existing MODEL-12 polling PR dependency chain and failing PR histories; consolidate around one prospective, lease-fenced, monotonic observation path. Keep collector retrieval timestamps distinct from source publication/availability.
5. Reconcile the PR #765 diff against main and the overlapping open PRs before considering merge. Preserve draft status until human review and all applicable gates pass.

## Safety and deployment status

No paid services were activated, no new licence agreement was accepted, no unconnected account was accessed, no secret was exposed, no wager was placed and no production deployment occurred. No historical model was trained or promoted. The strict training-eligibility count remains zero.
