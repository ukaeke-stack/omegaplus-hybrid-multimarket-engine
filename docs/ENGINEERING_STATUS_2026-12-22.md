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
- Checkpoint integrity is now included in the authorization-provenance database audit. A populated ledger without an initial checkpoint, or with rows added since its last checkpoint, is reported as `review_required`; the checkpoint verifier distinguishes `checkpoint_stale` from `tampered`. Verification opens SQLite in read-only mode. No provider collection has been enabled by this work.

## CI findings and remediation

- Latest exact-head Python CI on commit `51eb07962858c4ca3d46f6f0838be0b9fcec19cf`, run 51003786727: **912 passed in 3.87 seconds**. This includes read-only checkpoint verification, initial/missing checkpoint handling, stale-checkpoint reporting, and the regression that previously exposed a missing-table row-count bug.
- The integrated provenance/checkpoint audit commit `713c9afdfa8259f349ffa0c61298c871d878b7fc`, run 51002661672: **908 passed in 3.36 seconds**.
- MODEL-12 chronological readiness workflow now executes on `architecture/next-gen-rebuild`; latest run 51002724206 completed successfully on documentation head `42bc69a4e0dc18b0a296e77d68ca20d546eec6a8`.
- The readiness audit now uses season-aware fixture identity. Its first version falsely classified a cross-season date collision as a duplicate because the fixture key omitted season. Version 2 includes season in the duplicate key and reports same-date/team collisions across seasons separately.
- The corrected audit on commit `505b41190c834347ca1d0f84e0cca48ed6a8bfd5`, run 51003077911, reports 114,465 date-only records, 48 competitions, 341 competition-season groups, 9,408 ambiguous match-date groups, zero same-season duplicate fixture identities, one cross-season collision affecting two rows, and zero strict eligible records.
- MODEL-12 schema v2 audit on current commit `51eb07962858c4ca3d46f6f0838be0b9fcec19cf`, run 51003786719, completed successfully and confirmed the corrected cross-season collision classification; strict eligible records remain zero.
- The collision is Italian Serie B: `wfd-v1.0.0-r103844-e0395bcf85e2dbd1` (2016-17, 2017-01-21, Brescia 0–2 Avellino) and `wfd-v1.0.0-r103850-745f71010c2fe5dd` (2017-18, incorrectly supplied as 2017-01-21, Brescia 2–3 Avellino). Lega B's official match report and schedule notice identify the latter match as 21 January 2018; FBref independently lists the two distinct meetings. The proposed correction is recorded in `data/fixture_identity_review/wfd-brescia-avellino-2017-18-date-correction-candidate.json` and remains pending human approval. The pinned source archive and canonical snapshot were not modified.
- Workflow success means the audit completed; it does not mean the historical dataset is training-ready. Kickoff timestamps and result-publication timestamps remain missing for all 114,465 rows, so strict eligibility remains zero and forecasting, predictive-accuracy claims and production use remain unauthorized.
- A prior intermediate commit failed after incomplete-provenance validation was first introduced. The correction and subsequent regression tests passed; the failing intermediate commit is not the current PR head.
- These tests do not validate calibration, market value, predictive accuracy, or production readiness.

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


## External checkpoint anchor implementation — 2026-12-22 continuation

- Added a portable JSON export of the latest clean observation-ledger checkpoint and a verifier that compares the external manifest with the latest internally verified checkpoint.
- Export uses a temporary file, flush/fsync and atomic replacement. It refuses stale or tampered ledgers and prevents the resolved destination path from overwriting the source database.
- The CLI exposes mutually exclusive `--export-anchor` and `--verify-anchor` operations; default remains read-only verification.
- Manifest verification rejects unexpected/missing fields, booleans masquerading as integer counters, negative counters, malformed SHA-256 digests and invalid previous-checkpoint digest values.
- Regression tests cover successful round-trip, tampering, stale-ledger refusal, destination/database collision and malformed manifest values.
- CI on intermediate commit `a6c4e422` passed with 914 tests. A later regression test then exposed that the first attempted resolved-path guard had not actually been applied to the implementation; the exact failing test was `test_external_anchor_destination_cannot_overwrite_ledger_database`. The guard was corrected in commit `54ff681`. Further manifest validation and tests were added in commits `da63a64` and `91c3883`.
- The latest branch head is expected to be checked independently; do not treat earlier passing runs as proof for the latest commits. The previous exact-head failure is a known, localized regression and is not hidden.
- External manifests only become meaningful trust anchors when copied to an independently controlled storage/account with suitable access controls and retention. Storing the JSON beside the database under the same attacker permissions does not provide independent protection.

- Verification update: the corrected path guard passed Python CI run 51014356057 on commit `54ff681` (**915 passed in 3.98s**). Manifest type/digest validation and its new regression test passed Python CI run 51014403898 on commit `91c3883` (**916 passed in 3.72s**). The latest documentation-only head is `966d053f78baa08abbb59df0f93fe96f4c08f9e6`; its MODEL-12 run 51014426444 had completed the strict data-readiness audit (114,465 records, zero eligible) and was still executing repository tests at the time of this update.


## NPFL public-source and bounded archival pilot — 2026-12-22

- Discovered official NPFL fixture index and two individual Matchday 18 detail pages with match identity, venue, local kickoff and score.
- Added `data/availability_evidence/npfl_wayback_pilot_manifest.csv` with two matches and a separately documented `Africa/Lagos` local-time to UTC conversion.
- Added `docs/NPFL_PUBLIC_SOURCE_EVALUATION_2026-12-22.md` documenting the official page fields, rights uncertainty, and explicit no-ingestion/no-training boundary.
- Updated the Wayback pilot workflow to run both the existing international sample and the NPFL two-match pilot, with both output directories uploaded together.
- An initial workflow edit contained escaped newline text and failed YAML parsing before a job ran. Replaced it with valid YAML in commit `5f627a5`; do not count the failed intermediate workflow as a data-pilot result.
- Exact current head: `5f627a53204f6d4bac4e44815421f4205d896931`. Python CI run 51015098058, MODEL-12 run 51015098241, and Wayback pilot run 51015090055 were still in progress at the time of this status update. Do not infer success until completed.
- NPFL public pages are not treated as an open dataset. Website footer says all rights reserved; no written permission for bulk collection, retention, redistribution or model training has been obtained. Only bounded public-reference and archival-evidence feasibility work is allowed pending rights review.
- Strict historical training eligibility remains zero until independently evidenced result availability and feature lineage are established.

- Verification follow-up on documentation head `63055b4ed900d13df451382983ec0cd5e8919794`: Python CI run 51015204687 passed (**916 tests, 3.85s**). MODEL-12 run 51015202016 passed (**916 tests, 4.03s**) and reconfirmed 114,465 records with **zero** strictly eligible training rows. A duplicate MODEL-12 run 51015204612 was still in progress when checked; the completed run on the same commit already provides a successful result.
- The bounded Wayback pilot run 51015090055 passed its unit-test step and was still processing the existing international manifest; the NPFL manifest step had not started. No archive-coverage result or artifact is claimed yet.


## Football Charts 2026.10 and NPFL pilot — artifact review

- Downloaded and inspected the completed artifacts from Football Charts audit run 51015193606 and Wayback pilot run 51015090055.
- The Football Charts CSV has 76,991 rows, 92 competitions and 42 countries; published MD5 and expected row count passed. Its schema includes UTC kickoff, full-time/half-time scores and goal timing, but no per-match first-result-publication timestamp.
- Coverage is only three African countries in this release: Algeria Ligue 1 (720 rows), Egypt Premier League (781), Morocco Botola Pro (728). Nigeria/NPFL is absent. South Africa, Ghana and Tunisia are also absent.
- The 2026.10 release is CC BY 4.0; keep attribution to Damir Devetak / Football Charts and the DOI. This licence resolves reuse for this release, not point-in-time evidence.
- NPFL Wayback pilot artifact: both tested official result pages returned zero CDX captures. This is a bounded no-candidate result, not evidence that the result was unpublished.
- International Wayback pilot: three positive team/score matches in the archive sample; all require human review. Capture timestamps remain upper bounds, never first-publication times.
- Full source assessment: `docs/FOOTBALL_CHARTS_ARCHIVE_EVALUATION_2026-12-22.md`.
- Strict historical training eligibility remains **zero**. No NPFL automated ingestion or training is authorized; its public pages have no established bulk/model-training licence.


- Live-source cross-check: Football Charts' current league directory returns 99 entries (98 leagues plus UCL) and only three African league entries—Algeria, Egypt and Morocco. It does not currently list NPFL. Its no-key API allowance is limited and the free key is personal-use only; public apps/bots/channels require a commercial plan, so no API key was registered and no live API integration was made.


## OpenFootball Nigeria source discovery — 2026-12-22 continuation

- Identified OpenFootball's `africa/nigeria/` archive as a materially better NPFL candidate than unlicensed community ETL or bulk collection from official NPFL pages.
- The repository explicitly dedicates its schema, data and scripts to CC0 1.0. Its README lists Nigeria's Premier Football League. This is a much clearer reuse basis, while not automatically clearing every third-party upstream source; RSSSF attribution/source terms still require review.
- Pinned inspection to upstream commit `527fc5426e4d0d1156b5d485bc567b827656ba3d` (2026-12-12). Directory contains NPFL season files spanning 2003–2025/26 with gaps, plus selected NNL seasons. A recent commit removed duplicate 2004 fixtures, confirming that row-level duplicate/conflict checks are essential.
- Directly inspected 2025/26 and 2024/25 files. The former declares 20 teams/380 matches and has date/team/score but no kickoff clock in inspected rows; the latter has some local clock values but uses shorthand dates. Neither provides first result-publication timestamps, and no clock timezone may be inferred.
- Added `docs/OPENFOOTBALL_NIGERIA_ARCHIVE_EVALUATION_2026-12-22.md` with source/rights assessment, pinned provenance, parser risks, bounded four-season pilot and explicit go/no-go decisions.
- Next: implement a pinned raw acquisition and source-specific Football.TXT parser/profiler with tests, preserving raw tokens, unknown timezones, source commit/blob SHA and SHA-256. Reconcile all conflicts against RSSSF/independent records before any canonical promotion.
- No dataset was acquired into the engine, no NPFL data was ingested into canonical tables, and no model training was enabled by this evaluation.
- Strict chronological training eligibility remains **zero**.

## Exact-head CI refresh

- Refreshed the live PR and workflow queue before this continuation. PR #765 remains open, draft, unmerged and undeployed.
- On the then-current head `ba7e1476bce5a30548206f194c250283852f2967`, Python CI run `51018277380` completed successfully and MODEL-12 runs `51018277348` and `51018273301` also completed successfully. This confirms the prior documentation head's checks are no longer queued.
- The new source-evaluation document is committed separately; its own exact-head CI must complete before claiming the new head is green.


## OpenFootball Nigeria four-season pinned pilot — 2026-12-22

- Added a CC0-1.0 source manifest pinned to OpenFootball/world commit `527fc5426e4d0d1156b5d485bc567b827656ba3d`, with four immutable NPFL season paths and Git object SHA-1 checks.
- Added a bounded acquisition/profiling script. It verifies Git blob identity before parsing, preserves raw bytes separately from parsed JSON, records SHA-256 for each raw source, and refuses canonical-store promotion.
- First completed workflow run 51036098798 succeeded. The acquisition step ran 14 tests and acquired all four sources:
  - 2007-08: 379 rows; 379 dated; no kickoff times.
  - 2008-09: 380 rows; 380 dated; no kickoff times.
  - 2018-19: 279 rows; 279 dated and timed.
  - 2022-23: 195 rows; 195 dated and timed.
  - Total: 1,233 parsed rows; zero duplicate candidate groups in this four-season sample.
- All four source Git blob hashes verified. SHA-256 digests and raw byte counts were recorded in the workflow artifact. Artifact ID 17537511533, 30-day retention.
- The source does not provide an IANA timezone for its kickoff clocks or per-match first-result-publication timestamps. Strict training-eligible rows therefore remain **zero**. This archive is useful for historical NPFL coverage and parser/profile testing, not point-in-time model training.
- Additional HTTP hardening now rejects credentials, non-HTTPS or lookalike hosts, changed redirect paths, unexpected response content types and oversized declared bodies. Regression tests were added for same-host redirect manipulation, HTML responses and oversized Content-Length.
- Python CI on code head `383c82576bc37ec09461d179523dba50d2003595`, MODEL-12 run 51036510411: **934 passed in 5.84s**; strict WFD eligibility remained zero. The OpenFootball pinned-pilot workflow run 51036510457 also completed successfully on that code head, including the added HTTP redirect/content-type/size regression checks and the four-season acquisition. The subsequent `b89fdae` commit only updated this status document.
- No source records were merged into canonical storage, no model was trained, and PR #765 remains draft/unmerged/undeployed.



## NPFL acquisition reliability hardening and CI repair — 2026-12-22

- Extended `scripts/acquire_openfootball_nigeria.py` with a hard maximum of 16 manifest entries and strict season-to-filename matching. This bounds network/source workload and prevents a manifest from labelling a different season's file as the requested season.
- Added per-artifact atomic replacement for raw source bytes, parsed season JSON and the summary manifest. Temporary files are created in the destination directory, flushed and fsynced, then atomically replaced; failed writes clean up the temporary file. This protects individual artifacts from partial writes; it is not a transaction across the complete multi-file output set.
- Added regression tests for manifest bounds, season/path mismatch and atomic file replacement.
- First CI run on commit `23e3f84dc6d2468807e81c78795c4a2bd54d4668` exposed a test-ordering defect: the new season/filename invariant fired before the existing duplicate-season invariant. This was a real failing test, not a source-data failure. The acquisition workflow skipped acquisition as intended after the test failure; MODEL-12 audit ran but its repository-test step failed for the same reason.
- Fixed validation precedence in commit `bf3494ad7474f86153929296d452e27de407e2c0` so duplicate season/path detection occurs before season-to-filename matching. No invariant was removed or relaxed.
- Exact-head verification on `bf3494ad7474f86153929296d452e27de407e2c0`:
  - Python CI run `51038093723` passed: **939 tests in 4.16s**.
  - MODEL-12 run `51038093702` passed its strict chronological audit, repository tests and report upload.
  - OpenFootball Nigeria pinned acquisition run `51038076798` passed parser/acquisition tests, acquired all four immutable seasons, and preserved raw sources, parsed profiles and SHA-256 manifest.
  - MODEL-12 artifact ID `17536684406`, SHA-256 `a2ec37df0ff3a4bae3cc18e30e081bb3ca020228addc6803d31e1ce860c41ed3`.
- The earlier failed runs on `23e3f84` remain failed in GitHub history; they are not hidden or rewritten. The corrected head has separate successful runs.
- Strict historical training eligibility remains **zero**. No canonical-store promotion, model training, merge or deployment occurred. PR #765 remains draft and unmerged.


## Acquisition completion-marker integrity — 2026-12-22

- Refreshing the four-season archive now removes any prior `summary.json` completion marker before the first source artifact is changed. A new summary is atomically written only after all season artifacts have been acquired, parsed and persisted.
- This prevents a failed mid-refresh run from leaving a stale success summary that could be mistaken for a complete current generation. Partial raw/parsed files may remain for diagnosis, but without the summary they are explicitly incomplete.
- Added a regression test that simulates a source outage after the first season, verifies that the old completion marker is absent, and confirms the already-written raw artifact remains available for diagnosis.
- Exact code head `3e1fdf541fff7af3ab76a8681f99b247e56ae833` verification:
  - Python CI run 51070638394: **940 passed in 3.78s**.
  - OpenFootball Nigeria pinned archive pilot run 51070626170: successful; acquisition/parser tests and all four pinned-season downloads completed.
  - MODEL-12 run 51070626182: strict chronological audit, repository tests and report upload completed successfully.
- Strict historical training eligibility remains **zero**. The completion marker establishes archive acquisition integrity only; it does not establish first-result-publication timestamps, kickoff timezone completeness, canonical-store eligibility or model-training readiness.
- PR #765 remains draft, open, unmerged and undeployed.


## Archive URL boundary and atomic replacement failure tests — 2026-12-22

- Tightened the archive downloader URL allowlist. It now accepts only HTTPS raw.githubusercontent.com paths matching an immutable 40-character commit SHA and the exact Nigeria season-file naming pattern `YYYY-YY_ng1.txt`. Generic repository paths and arbitrary text files are rejected before network access; redirect validation still requires the exact original path.
- Added regression coverage for non-season paths and atomic replacement failure. The latter simulates `os.replace` failure and verifies that the previous complete artifact remains intact and the temporary file is removed.
- Updated Python CI to run on both `main` and `architecture/next-gen-rebuild`, rather than relying on pull-request events alone for the active engineering branch.
- Verification:
  - Python CI run 51071215972 on code/workflow head `f60fde2d0bcb049222d66c06cd648f9abd7963f8`: **942 passed in 3.25s**.
  - OpenFootball Nigeria acquisition run 51071115024 on the preceding code head `b6948997cb5c0ea8c3c154d07a9d819703e337ac`: acquisition/parser tests and all four pinned-season downloads completed successfully. The only subsequent change before the Python CI head was the CI workflow branch trigger.
  - MODEL-12 run 51071215940 on `f60fde2d0bcb049222d66c06cd648f9abd7963f8`: strict chronological audit, repository tests and report upload completed successfully.
- The archive URL and atomic-failure tests are included in the 942-test Python CI run. Strict historical training eligibility remains **zero**; no canonical-store promotion or model training occurred.
- PR #765 remains open, draft, unmerged and undeployed.


## Provider fixture-identity drift audit — 2026-12-22

- Extended the read-only fixture quality audit to compare competition, home-team and away-team identity fields across observations sharing the same provider fixture ID.
- Any identity-field drift is now reported as `fixture_identity_field_conflict`, with the affected field, normalized distinct values and observation count. The audit does not select a winning value, rewrite observations or merge fixture IDs.
- Comparisons normalize case and repeated whitespace only. This avoids treating superficial formatting changes as a conflict while retaining substantive name/competition changes for human review.
- Added regression tests for home-team and competition drift and for benign case/whitespace variation.
- Verification on head `f84119f010dee33c0e20b4be5385cffd53b8da17`:
  - Python CI run 51073138943: **944 passed in 4.45s**.
  - MODEL-12 run 51073138776: strict chronological audit and repository tests passed; report uploaded as artifact 17552308018.
  - MODEL-12 report explicitly records `strict_eligible_records: 0`.
- This audit is intentionally conservative: it checks consistency within an existing provider fixture ID. It is not cross-provider fixture matching, alias resolution, or proof that two provider IDs represent the same real-world event.
- No historical training, canonical promotion, merge or deployment occurred. PR #765 remains draft and unmerged.

## Indexed fixture reconciliation and differential validation — 2026-12-22

- Replaced the full left×right fixture scan with an identity-indexed kickoff search. Right-side records are grouped by normalized season/competition/home/away identity, sorted by exact UTC microsecond sort keys, and queried with binary-search bounds. Candidate edges inside the tolerance are still fully enumerated, preserving conservative ambiguity handling.
- UTC sort keys use ordinal-based integer arithmetic to avoid overflow from subtracting the Unix epoch for otherwise valid extreme datetimes.
- Added tests for positive and negative tolerance boundaries, exact boundary inclusion, identity isolation, dense ambiguous clusters, maximum UTC datetime, empty batches, one-shot iterables, and deterministic differential comparison against a deliberately simple brute-force candidate oracle over 90×105 records with mixed UTC offsets. The differential test also checks input-order invariance.
- Exact code head `2b7b649e8abb5d9c1fcb7615b102e3ec706ec4f3` verification:
  - Python CI push run `51099331783`: **1,016 passed in 2.98s**.
  - MODEL-12 push run `51099331677`: strict audit, repository tests and report upload completed successfully; report artifact `17563283097`.
  - MODEL-12 report covers 114,465 rows, 48 competitions and 341 competition-season groups. Strict eligible rows remain **zero**; all 114,465 rows are excluded primarily for missing/invalid independent result-publication timestamps, and all are date-only with no valid kickoff timestamp. The audit workflow passing means the readiness assessment completed, not that the dataset is training-ready.
- No training, forecasting authorization, canonical promotion, merge or deployment occurred. PR #765 remains draft and unmerged.


## Indexed reconciliation benchmark and exact-head verification — 2026-12-22

- Ran the opt-in benchmark from the exact branch head in an isolated remote environment. It generated synthetic records only; no historical or production dataset was read.
- Benchmark command: `python scripts/benchmark_reconciliation.py --size 400 --repeats 3` and a larger `--size 1000 --repeats 3` run. Each size means that many records per provider; timings are medians over three repetitions.
- At 400 records/provider:
  - Sparse: 400 candidate edges; indexed production median 0.066834 s versus brute-force reference 1.476396 s (about 22.1× lower elapsed time). Peak traced memory: 426,652 versus 111,448 bytes.
  - Medium: 400 edges; 0.066776 s versus 1.401545 s (about 21.0×). Peak traced memory: 426,266 versus 111,448 bytes.
  - Dense: 160,000 edges; 0.419690 s versus 1.455428 s (about 3.47×). Peak traced memory: 2,925,678 versus 4,317,108 bytes.
- At 1,000 records/provider:
  - Sparse: 1,000 edges; indexed production median 0.176189 s versus brute-force reference 9.480310 s (about 53.8×). Peak traced memory: 969,568 versus 287,528 bytes.
  - Medium: 1,000 edges; 0.168852 s versus 8.935282 s (about 52.9×). Peak traced memory: 967,804 versus 287,528 bytes.
  - Dense: 1,000,000 edges; 2.974752 s versus 9.712306 s (about 3.26×). Peak traced memory: 18,425,436 versus 38,680,388 bytes.
- Every scenario's production match/ambiguity totals agreed with the brute-force candidate-graph reference. Dense scenarios correctly quarantined every left and right record as ambiguous; no false unique matches were emitted.
- Interpretation limits: this is a synthetic, single-environment, three-repeat benchmark. The production path and reference include different bookkeeping, so ratios are directional rather than isolated-kernel speedups. Sparse/medium production peak memory is higher because the production reconciler retains richer result structures; the dense case has lower peak traced memory than the reference. These results do not establish performance on real provider data or guarantee production capacity.
- Exact-head CI verification for commit `66692481ffede1acd112985fe58b2210ae3c51ef`:
  - Python CI push run `51110521298`: **1,019 passed in 4.08s**.
  - Python CI pull-request run `51110538573`: **1,019 passed in 4.79s**.
  - MODEL-12 push run `51110521378`: strict readiness audit, repository tests (**1,019 passed in 4.05s**) and report upload all succeeded.
  - MODEL-12 pull-request run `51110538407`: strict readiness audit, repository tests (**1,019 passed in 2.68s**) and report upload all succeeded.
- Both MODEL-12 runs reconfirmed **114,465 records and zero strict training-eligible records**. Workflow success confirms the audit completed, not that the data is training-ready.
- PR #765 remains open, draft, unmerged and undeployed. No model training, forecasting authorization, canonical promotion or wagering integration occurred.


## Benchmark oracle strengthening — 2026-12-22 continuation

- Strengthened `scripts/benchmark_reconciliation.py`: the brute-force reference now returns exact matched fixture-ID pairs and exact ambiguous left/right ID sets, rather than only aggregate counts.
- The benchmark now fails if the indexed production implementation returns the wrong pairing or quarantines a different set, even when aggregate counts happen to match.
- The benchmark correctness test passed after this change. The 400-record/provider run passed all three scenarios.
- Repeated the 1,000-record/provider benchmark after the oracle change (three repetitions):
  - Sparse: 1,000 edges; indexed median 0.167593 s; brute-force median 9.661501 s; about 57.7× lower elapsed time.
  - Medium: 1,000 edges; indexed median 0.173245 s; brute-force median 8.957603 s; about 51.7× lower elapsed time.
  - Dense: 1,000,000 edges; indexed median 2.912560 s; brute-force median 9.914409 s; about 3.40× lower elapsed time.
- This rerun supersedes the earlier 1,000-record timing figures in this document. Synthetic-only, three-repeat and bookkeeping caveats still apply; no production data or real provider feed was used.
- The new oracle code is committed in `36fd839365cf32f7a6ab688b52dbcbc41059629b`. CI for this new code commit must be checked independently; prior 1,019-test successes apply to parent commit `26daa6740e695cadcdd7d7432b7a5ec1b8458120`.


## Independent reconciliation graph-oracle regression — 2026-12-22 continuation

- Added a deterministic 80-scenario differential test that builds the bipartite candidate graph independently, traverses connected components, and classifies isolated one-edge components as unique pairs while quarantining every node in larger connected components.
- The test checks exact matched IDs, exact ambiguous left/right IDs, and exact unmatched IDs. Scenarios vary both provider batch sizes (including empty sides) and kickoff distributions; the production implementation is not used to construct the expected graph.
- Focused reconciliation and benchmark tests passed. Full repository suite: **1,020 passed in 2.39s**. `git diff --check` passed. Ruff was not installed in the isolated environment, so no Ruff result is claimed.
- This test-only change does not relax identity, timestamp, ambiguity, or point-in-time evidence rules. Strict historical training eligibility remains **zero**.
- This change is committed to the branch in two sequential file commits; exact-head CI must be verified separately. No merge or deployment is authorized.


## Point-in-time evidence boundary regressions — 2026-12-22 continuation

- Added exact-microsecond cutoff coverage: an archive capture is usable at its precise bound and unusable one microsecond before it.
- Added a daylight-saving fallback regression using the two distinct 01:30 local instants in America/New_York. The later fold is correctly after the earlier capture despite identical wall-clock text.
- Focused evidence tests: **19 passed**. Full repository suite: **1,022 passed in 2.51s**. `git diff --check` passed.
- The first DST test attempt exposed an invalid test fixture whose retrieval timestamp preceded its capture. The fixture chronology was corrected; no production code change was needed.
- These tests verify timestamp semantics only; they do not turn archive captures into first-publication timestamps or relax historical training eligibility.
- Exact-head GitHub CI verification is pending.

## Point-in-time dataset independent availability oracle — 2026-12-22 continuation

- Added `tests/test_feature_dataset_availability_oracle.py`, a deterministic 25-fixture differential regression with varied archive-capture dates and hours.
- The expected target set is calculated independently from each evidence bound and the training cutoff. The expected historical feature count is independently calculated from whether each prior result was observable by each target kickoff; the test also verifies excluded-history accounting.
- This exercises both sides of the temporal contract: a result may be eligible as a training label at the later training cutoff while remaining unavailable as a feature for an earlier target.
- The focused oracle test passed, the complete repository suite passed locally, and `git diff --check` passed. Ruff is not installed in the isolated remote environment; no Ruff result is claimed.
- The test-only change is committed as `5862e8bfcd94a6393bbfa1af214a7c24f0ff3e91`. Exact-head CI is pending. It does not add training-eligible source data or change the strict data-readiness status.

## Rolling point-in-time feature construction optimization — 2026-12-22 continuation

- Replaced repeated full-history scans and repeated per-target feature sorting with chronological processing and bounded per-team/per-venue recent histories.
- Strict mode stages each prior result by its reviewed availability bound, then admits it only when that bound is at or before the target kickoff. Staged results are inserted in kickoff order, not evidence-arrival order, preserving the exact recent-window semantics when evidence arrives out of chronological order.
- Equal-kickoff fixtures remain excluded from each other's histories. Target-label eligibility remains separately gated by the training cutoff. Evidence timestamps, fixture identity, score checks and strict eligibility rules were not relaxed.
- Added regression coverage comparing the optimized non-strict features against the original reference feature builder for unordered inputs, and extended the independent strict-mode oracle to check goal-rate values as well as history counts.
- Local full suite: **1,024 passed**. git diff --check passed.
- Synthetic 3,000-fixture benchmark (single run, same environment): optimized non-strict builder 0.0482s versus the previous reference construction 3.3272s, approximately **69× faster**. Strict evidence-gated build processed 3,000 fixtures in 0.0753s. These are local synthetic directional measurements, not production guarantees.
- Ruff remains unavailable in the isolated environment. Exact-head GitHub CI must be checked independently.
- Commits: 05f41096537fa4bf84bd3be10705072ee3668057, 390b46f282be1888311e0bd2e4f9295722f4b965, and 4ab2c93c16e34a5fd39010b9f2a06150227327ca.

- Added `scripts/benchmark_feature_dataset.py` as a reproducible synthetic benchmark. It compares the optimized builder with the reference implementation and refuses to report timings unless every generated feature output matches exactly. Three-repeat, 1,500-record run: median 0.021572s optimized versus 0.849149s reference (**39.36×**), exa
... (output truncated, full output saved to: /mnt/files/.composio/output/bash_pair_stdout.txt)
Run 'cat /mnt/files/.composio/output/bash_pair_stdout.txt' to view the full output, or use 'head -n 100 /mnt/files/.composio/output/bash_pair_stdout.txt' / 'tail -n 100 /mnt/files/.composio/output/bash_pair_stdout.txt' to view parts of it.

## Strategy evaluation fit-once optimization — 2026-12-23

- Rolling-origin evaluation previously refitted the same candidate model once for every evaluation fixture, although the training set and fold cutoff were unchanged. This repeated identical work and made evaluation cost scale unnecessarily with the number of fixtures.
- Refactored evaluation to fit each candidate and optional champion once per fold, then reuse those fitted models across that fold's evaluation fixtures.
- Replaced repeated linear match-ID lookup during availability-evidence validation with a single ID index.
- Replaced repeated linear forecast-probability lookup while assembling the persisted forecast rows with per-model match-ID indexes.
- Added a regression test proving a two-fold evaluation with candidate plus champion performs exactly four model fits, not one fit per forecast row.
- Local full-suite verification on commit `5427fbe425f8f04a83719c736f21ba0e301ee9e6`: **1,032 passed in 1.96 seconds**; `git diff --check` passed.
- The optimization does not change the fold cutoffs, training eligibility rules, predictions' mathematical model, evaluation fixtures, metrics or promotion policy. It does not create missing point-in-time evidence or alter the zero-row strict historical eligibility status.
- CI and MODEL-12 workflow runs for this exact head must complete before this increment is considered fully verified.


## Multi-sport extensibility foundation — 2026-12-23

- Added `src/omegaplus_engine/sports/catalog.py` and the public `sports` package with an explicit, immutable sport-definition contract and duplicate-safe registry.
- Registered football as the only `research`-status sport. Basketball, tennis, baseball, cricket, ice hockey and American football are `planned` catalogue entries only; no non-football provider, data collector, model, forecast or production market was activated.
- Sport definitions explicitly describe participant type/count, scoring unit, periods, regulation-period count and market families. Invalid identifiers, malformed event structure, duplicate market-family labels, unsupported lifecycle states and duplicate registration fail closed.
- Added 14 parameterized and direct regression cases in `tests/test_sport_catalog.py` for lifecycle status, distinct sport structures, unknown identifiers, duplicate registration and malformed contracts.
- Updated `docs/NEXT_GEN_ARCHITECTURE.md` and `README.md` with the shared-platform/sport-engine boundary, independent sport release gates and extension sequence.
- Remote verification on exact branch head `eefbc33e0e13644806bb813a06ab86d2c48c390c`: focused sport-catalogue tests passed; full repository `pytest -q` passed; `git diff --check` passed; working tree clean. The quiet full-suite output did not emit a numeric test count, so none is asserted here.
- Exact-head GitHub Python CI run `51244654290` and MODEL-12 audit run `51244654167` were queued and then observed in progress at the time of this entry; their final outcomes must be checked independently.
- This increment is architecture and domain-contract groundwork, not completion of multi-sport forecasting. Football's strict historical training eligibility remains zero. No merge, deployment or production activation occurred.


## Sport-scoped market binding increment — 2026-12-23

- Added `src/omegaplus_engine/sports/market_binding.py`, exporting `SportMarketBinding` and `bind_sport_market`.
- A binding validates that the selected sport declares the requested market family. Exact market IDs are currently restricted to the football catalogue and must match the requested family; they cannot be reused across sports.
- Forecast enablement is fail-closed: only a football sport binding to an exact research-status market is research-enabled. Planned sports and family-only future-market bindings remain planned.
- Added explicit offer-level numeric line handling for shot-market families. Decimal, integer and decimal-string inputs are supported; floats, booleans, non-finite values and missing lines are rejected. Non-line markets reject unexpected line fields.
- Expanded football's declared market families to include team shots, team shots on target and half-specific team shots, matching the dormant football market catalogue.
- Added 12 direct/parameterized regression cases in `tests/test_sport_market_binding.py`, including all six planned sports, cross-sport identifier rejection, family mismatch and line validation.
- Remote verification at implementation head `0a3a249d17f533be2b10372c05e62ac87ce79fc1`: 43 focused tests passed; full suite passed; 1,064 tests collected; `git diff --check` passed; working tree clean.
- Python CI run `51246010529` and MODEL-12 audit run `51246010479` were queued at the time of the first post-implementation check; final results must be checked before claiming CI success.
- The first focused test attempt exposed a package-export newline syntax error; it was corrected in commit `0e677802af8eec5f54efc40daf66f7c97760251c`. A subsequent test exposed an assertion expecting the wrong validation precedence; the implementation was corrected in `0a3a249d17f533be2b10372c05e62ac87ce79fc1`. The final focused and full suites passed.
- This is a domain-contract foundation, not a multi-sport prediction engine. No non-football forecast is enabled, and football strict historical training eligibility remains zero.


### Final GitHub Actions verification for sport-market binding — 2026-12-23

- Python CI run `51246010529` (run number 3893) completed successfully; the test step and job both completed with success on implementation commit `0a3a249d17f533be2b10372c05e62ac87ce79fc1`.
- MODEL-12 WFD data-readiness audit run `51246010479` (run number 1943) completed successfully; checksum-pinned acquisition, strict readiness audit, repository tests and report upload all succeeded on the same implementation commit.
- These workflow successes establish that the code and audit jobs ran successfully. They do not establish that WFD has become training-eligible; strict eligibility remains zero.
- The subsequent commits `865719273a3ad4dac9c7033835759f0e025b8adf` and `5c05a3bdb34bd159c19c2ebb7895373e62da910e` update documentation only. They were not separately tested by these two runs.


## Provider coverage and rights reassessment — 2026-12-23

- Queried the connected Football Charts catalogue and public provider documentation. The returned catalogue has 101 entries including a cup entry; no Nigeria/NPFL entry was present. African country entries were Algeria, Egypt and Morocco.
- The provider documents a free no-key tier and a free-key tier for personal use, with commercial access separate. The connected assistant tool is not a licence grant for repository ingestion, retention, training or redistribution.
- Added `docs/FOOTBALL_CHARTS_PROVIDER_REASSESSMENT_2026-12-23.md`. Provider probabilities remain a reference benchmark only. Production ingestion is deferred until explicit rights cover internal model training, retention, transformation and commercial software use.
- No account/key was created and no paid access activated. The open Zenodo CC BY 4.0 dataset remains a distinct resource with its own licence; its licence does not extend to the API.
- This reassessment does not change the strict historical training-eligibility count: **zero**.

## Exact-head verification snapshot — 2026-12-23

- Python CI run 51263296083 on commit `132975b0a77e94f9223c5acda1ff9c79a75433cf`: **1,124 passed in 5.83s**.
- MODEL-12 WFD readiness run 51263296772 on the same commit completed successfully. It downloaded the checksum-pinned WFD acquisition, ran the strict chronological audit and repository tests (**1,124 passed in 6.75s**), and uploaded report artifact 17633462465 (4,712 bytes; expires 2027-03-23).
- The new provider reassessment documentation commit is `445c852b18cf0604046aca69b58c7396ebdb16d1`. Its Python CI and MODEL-12 readiness runs were queued/in progress at the time this entry was written; no pass is claimed for that documentation commit.
- PR #765 remains open, draft and unmerged. No model training, promotion or production deployment is authorized by these data-readiness workflow successes.


### Final verification for provider reassessment documentation — 2026-12-23

- Documentation/status update head before this verification: `c427449380fdc1cc9a82293767aad00634b73c90`.
- Python CI run 51274890892 completed successfully: **1,124 passed in 5.77s**.
- MODEL-12 WFD readiness run 51274881176 completed successfully, including checksum-pinned WFD acquisition, strict readiness audit, repository tests and report upload. The audit report artifact is 17637053497 (4,712 bytes; expires 2027-03-23).
- A second duplicate Python CI run 51274881270 also completed successfully with **1,124 passed**. The latest status is based on run 51274890892.
- Workflow success confirms the audit executed; it does not change the strict training-eligibility count of **zero**. No training, promotion or deployment occurred.


## NPFL CC0 source acquisition and audit — 2026-12-23

- Discovered `openfootball/world`, which explicitly lists Nigeria's Premier Football League and declares CC0-1.0 for its data and scripts. Pinned upstream commit: `93418aaeb775b5c038a92c7c234bf4672de69c32` (2026-12-15).
- Added `scripts/audit_openfootball_npfl.py`, `tests/test_openfootball_npfl_audit.py`, and `.github/workflows/openfootball-npfl-audit.yml`, with full details in `docs/OPENFOOTBALL_NPFL_SOURCE_AUDIT_2026-12-23.md`.
- The pinned audit acquired 21 NPFL first-division files and parsed **7,379** match rows, matching the aggregate declared count. It found 5,248 kickoff clock values, 430 match rows under explicit-year date contexts, and 6,949 rows under yearless date contexts. It found zero invalid FT scores, zero invalid HT scores, zero source-local duplicate date/team keys and zero malformed match-like lines.
- The audit's zero duplicate count is only for its source-local key; it is not a cross-source identity proof. Most rows have no year on their date heading, and the source does not declare a timezone for its clock values. Do not infer calendar years or UTC offsets.
- The raw snapshot and JSON report are in artifact 17637664868 (67,918 bytes; 30-day retention to 2027-01-22). The source is reproducibly reacquirable from the pinned CC0 commit; raw files have not yet been promoted into the canonical match store.
- Strict training-eligible rows remain **zero**. No result-publication/availability timestamps are supplied.
- Initial full-suite collection failed because the new test module could not import the `scripts` namespace. The test import path was fixed, and the malformed-row regression was strengthened. On final implementation head `845865125180e4c4163240a8389752c79dd79ad6`, Python CI passed **1,127 tests in 5.54s** (run 51275522562); MODEL-12 readiness passed **1,127 tests in 6.38s** (run 51275522555); OpenFootball NPFL acquisition/audit passed (run 51275511717).

## Current source disposition

- Football Charts Zenodo archive: retain for UTC kickoff/label coverage, subject to known defects and no result-availability timestamps.
- OpenFootball NPFL text archive: retain as CC0 supplementary NPFL result cross-check; refactor/normalize only after date precision and source conflicts are reviewed.
- Football Charts API/MCP: research benchmark only until commercial training/retention rights are explicit.
- GOAL API, AnySport and FootyStats NPFL sources: do not ingest without appropriate rights review and, where needed, user-approved account/payment access.
