# Registered strategy experiment execution

The evaluate_registered_experiment function binds a pre-registered immutable experiment manifest to the rolling-origin evaluator and append-only registry.

Freeze the candidate, dataset fingerprint, feature version, fit cutoff, chronological evaluation windows, benchmark IDs, metric names, holdout identifier and policy version before evaluation. Supply folds that exactly match those windows and an explicit mapping from evaluator baseline keys to manifest benchmark IDs.

The orchestration stores one immutable comparison for every fold/benchmark pair and a complete match-level evidence artifact containing forecasts, outcomes, calibration diagnostics, metrics, paired intervals and the evaluator fingerprint. Only after all evidence is persisted does it append the evaluated lifecycle event. The result remains research-only and is never promotion-eligible.

Use the same evaluated_at_utc when retrying a partially completed operation. The registry accepts identical retries and rejects conflicting replacements. Keep the final holdout outside the supplied folds; this function does not open it or authorize promotion.


## Registry-bound promotion review

Promotion assessment must use `assess_registered_promotion_eligibility_with_partitions`, not caller-assembled research dictionaries. It loads an evaluated experiment and its immutable evidence artifact from the registry, verifies the artifact identity, frozen candidate manifest, market and dataset fingerprint, then requires exact equality between fixture IDs in the manifest and the training/evaluation IDs persisted by the rolling-origin evaluator.

The partition manifest includes research training IDs, research evaluation IDs, protected holdout IDs, prospective shadow forecast IDs and settled shadow IDs. Rolling-origin training and evaluation IDs may overlap across different folds; both research sets must remain disjoint from the protected holdout and shadow sets. The wrapper only qualifies evidence for human review and never authorizes promotion or deployment.

Candidate artifact fingerprints bind the canonical candidate manifest, including its declared code version and parameters. They do not independently attest to executable binary contents or upstream data provenance.


## Generated research cycles

`generate_and_evaluate_registered_cohort` uses the bounded strategy grammar to create a deterministic candidate set, then passes the complete set to the family-wise cohort evaluator. The evaluator freezes every manifest before scoring, evaluates candidates on identical chronological folds and benchmark IDs, and persists each candidate's rank, cohort fingerprint, match-level forecasts, and exact training/evaluation fixture IDs. The search-space fingerprint records the generator version, candidate IDs, market, code version and parameter constraints.

Generated results are research-only. They cannot change the active champion. A separate registry-bound promotion assessment must validate protected holdout and prospective shadow evidence, and a separate explicit authorization is required before a champion pointer can change.


## Prospective paired shadow ledger

`run_candidate_shadow_forecast` executes a frozen research candidate and the currently registered champion against the same historical cutoff and upcoming fixture. It verifies the benchmark candidate and artifact against the active champion registry, then appends both probabilities before kickoff to `ShadowForecastLedger`.

The ledger allows one immutable forecast per candidate/fixture and one immutable settlement after kickoff. Conflicting replays are rejected. Its evidence builder computes settled-sample calibration, Brier score and log loss, and returns the exact forecast and settled fixture IDs. Those IDs must be copied into the fixture partition manifest; registry-bound promotion review verifies exact equality against the ledger.

The ledger does not fetch results or authenticate the source of settlements. A trusted results-ingestion process must supply the binary outcome, settlement time, retrieval time and a non-empty source-provenance declaration; these are included in the immutable settlement fingerprint. The current paired runtime adapter supports only the `over_2_5` market; other markets require their own outcome-specific adapters and scoring rules. The shadow evidence is prospective and non-production; it cannot by itself authorize a champion change.


## Human-approved evidence manifest

`build_approved_evidence_manifest(registry, experiment_id)` creates a deterministic, content-addressed reference only after the registered experiment reaches the human-approved lifecycle state. It binds the exact frozen experiment manifest, candidate artifact fingerprint, immutable evaluation artifact ID and evidence fingerprint to the approval event, its persisted human-approval marker, approver identifier and timestamp. The builder rejects non-approved experiments, mismatched candidate or market identity, inconsistent evidence fingerprints, and artifact payloads that no longer reproduce the immutable artifact ID.

The resulting manifest is an audit and handoff contract, not a production authorization. It does not promote a champion, deploy a model, change market release status, or authorize wagering. Those actions remain behind their separate validation and explicit release controls.


## Approved research execution gateway

`authorize_approved_research_execution(registry, manifest)` re-resolves the experiment from the append-only registry at the controlled-execution boundary. It rebuilds the approved-evidence manifest and requires exact dataclass equality with the caller-supplied value; a forged, stale, retired or otherwise changed approval fails closed. The only accepted permit scope is `controlled_research_replay`. The returned immutable permit binds the experiment, candidate, market and evidence-manifest fingerprint.

This is a narrow authorization contract, not an execution scheduler or runner. It does not execute a model, promote a champion, deploy a model, alter market release status, or authorize wagering. A permit is deterministic and replayable; consumers must still enforce their own run-level idempotency and operational controls before invoking any research runner.


## Append-only controlled research replay executor

`execute_approved_research_replay` revalidates the supplied permit against the current registry and approved-evidence manifest immediately before execution. It then atomically claims a caller-supplied run key in `ResearchExecutionLedger`, invokes the research runner once, and appends a terminal completion or failure event. The result payload is content-fingerprinted and stored immutably. A previously claimed key is rejected regardless of whether its earlier run completed or failed; recovery requires a new, explicitly chosen run key rather than silently replaying an uncertain operation.

The ledger persists run identity, permit fingerprint, start time, append-only lifecycle events and (on success) the result. Failure records retain only the exception type, not arbitrary exception text. A process crash after reservation leaves a visible `running` record; this implementation intentionally does not auto-retry it because the runner may have performed partial work. Operational recovery must inspect the run and make an explicit decision.

This executor is for controlled research replay only. The runner callback must not perform wagering, production release, champion promotion or deployment. The permit is revalidated against the registry, but this SQLite ledger is not a distributed lock across independent database copies or hosts; use one shared transactional ledger for concurrent workers.


## Interrupted-run reconciliation and result integrity

`ResearchExecutionLedger.list_interrupted()` lists unresolved records still marked `running`. It does not infer whether a callback began or completed side effects: the start event is committed before callback invocation, so a crash at any later point is ambiguous. No automatic retry or automatic abandonment is performed.

`review_interrupted_research_run(...)` revalidates the current approved-evidence manifest and permit, verifies the run belongs to that permit, and records an append-only explicit `do_not_retry` review with a non-empty actor and reason. The original run remains `running` in the execution history; the review is a separate record and removes it from the unresolved listing. A review does not prove that the callback did no work and does not authorize a retry. Any later controlled replay must be separately reviewed and use a new run key.

`verify_result(run_id)` recomputes the SHA-256 digest of a completed result and reports whether the stored payload matches its recorded fingerprint. It is a detection check, not a tamper-proof external audit anchor. Database administrators with direct file access can alter both data and local controls; production audit guarantees require protected storage and independently retained checkpoints.


## Research execution monitoring

`list_runs()` returns a deterministic chronological snapshot. `monitoring_summary()` provides run totals by lifecycle status, failure counts grouped by bounded exception type, unresolved run IDs, reviewed no-retry count, and completed-result fingerprint failures. The summary is read-only: it does not invoke callbacks, retry runs, modify approvals, or promote models. A running record is conservatively treated as unresolved; an explicit no-retry review remains visible in the reviewed count but does not rewrite the original run status. The `healthy` flag is false whenever unresolved runs or result-integrity failures exist; it is a narrow ledger-health signal, not a claim that research quality or model performance is healthy.


### Monitoring alerts and reviewed-run semantics

`monitoring_summary()` emits deterministic alert records: unresolved running records and result-fingerprint mismatches are critical; failed executions are warnings classified by bounded exception type. A run with an append-only `do_not_retry` review remains `running` in historical status counts but is excluded from unresolved alerts. The `healthy` flag therefore measures unresolved work and result integrity only; warning-level failed runs remain visible without being conflated with ledger corruption or an unreviewed interruption. Alert records are returned to the caller; this library does not send notifications or contact external services.


## Deterministic audit snapshot export

`ResearchExecutionLedger.export_audit_snapshot()` exports a stable JSON-compatible snapshot of run identities, lifecycle events, result payloads and review records, together with a SHA-256 fingerprint over canonical JSON. Repeated exports of unchanged ledger state produce the same fingerprint. `verify_audit_snapshot(...)` checks that an exported payload still matches its included fingerprint and detects accidental or unsophisticated modification.

The export is a handoff artifact, not an independent trust anchor. For meaningful tamper evidence, retain the snapshot and fingerprint outside the ledger under separately controlled, append-only or write-once storage; an administrator able to rewrite both the local database and a locally stored export can recompute the digest. Exporting includes research result payloads and review reasons, so callers must apply appropriate access controls and retention policy. This feature does not transmit snapshots, create external checkpoints, or call third-party services.


Audit snapshot export reads run, event, result and review records inside one SQLite read transaction. This prevents a concurrent writer from producing a snapshot that combines records observed at different points in time. The transaction provides a consistent local database view; it does not provide an external trust anchor or protect against an administrator rewriting the database and exported file.
