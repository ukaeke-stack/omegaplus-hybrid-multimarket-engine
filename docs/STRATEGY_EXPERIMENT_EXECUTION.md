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


## Prospective shadow performance gate

Shadow evidence includes paired candidate-minus-active-champion Brier and log-loss deltas for the same settled fixtures. The ledger computes deterministic chronological block-bootstrap upper confidence bounds, preserving temporal dependence and candidate/benchmark pairing. The registry-bound assessment applies a Bonferroni-adjusted per-metric confidence level so the two shadow performance checks meet the configured family-wise confidence target.

Promotion review fails closed when either upper bound exceeds the configured maximum degradation threshold or when the shadow evidence does not meet the family-wise confidence requirement. Calibration and sample-duration gates remain separate. A favourable point estimate alone is not sufficient.
