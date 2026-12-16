# Daily Prediction Performance System

## Purpose and boundary

This workstream provides a durable record of user-facing daily prediction reports, their original selections, verified outcomes, and reproducible performance summaries. It is separate from MODEL-11/MODEL-12 research validation and does not confer forecasting authorization or production readiness on a research model.

The implementation includes a local SQLite ledger, a canonical report-envelope adapter, and a CLI for appending finalized report JSON to a persistent database. The CLI is an operational publication path for report producers, but existing OMEGAPLUS and Daily Deep Football Picks generators are not yet wired to invoke it automatically. It does not fetch fixtures or results, verify provider identity, schedule workers, or perform automatic settlement. Those integrations require separately reviewed adapters and source-rights approval.

## Permanent record

Each published report stores its unique report ID, Nigeria calendar date (Africa/Lagos), report type, publication timestamp, source manifest, and fingerprint. Each selection stores a unique selection ID, fixture identity, competition, UTC and WAT kickoff, market, selected outcome, confidence percentage, source references, and content fingerprint.

Publication is immutable. Repeating the exact same report is idempotent; attempting to reuse a report ID with changed content is rejected. A later correction is a new report/version with a new ID, not a rewrite.

## Settlement and performance rules

- Each selection is pending until a settlement event is appended.
- Settlement events require an explicit source-provenance reference, settlement time, retrieval time, and result status.
- Win/loss events require a non-negative full-time score; void events do not carry a score.
- The Over 2.5 settlement adapter requires an explicit final-result state and derives win at three or more total goals, loss at two or fewer. It does not authenticate the source; source verification remains the caller's responsibility.
- `settle_over25_verified_consensus` accepts the result-reconciliation contract, checks that its fixture identity exactly matches the published selection, and stores the independent source IDs, policy version, and consensus fingerprint as settlement provenance. This is an adapter boundary, not cryptographic proof that the consensus object or upstream sources are genuine.
- A changed settlement must explicitly reference the latest event it corrects. The prior event remains preserved.
- Daily and cumulative accuracy use wins divided by wins plus losses. Pending selections are excluded; voids are reported separately.
- Every performance response exposes published, win, loss, void, pending, settled-decision counts, and accuracy. Accuracy is null when there are no decided selections.
- The report-history reader returns the original report and selection fingerprints plus the complete ordered settlement/correction event chain for audit and reconstruction.
- In-memory instances use a shared connection URI so data remains available across ledger method calls during tests or short-lived processes.

## Publishing a finalized report\n\nInstall the package with its development or runtime dependencies, then invoke:\n\n```bash\nomegaplus-publish-report --input path/to/finalized-report.json --database var/omegaplus/performance.sqlite3\n```\n\nThe JSON input must use the canonical envelope described by `publish_prediction_report`: stable `report_id` and `selection_id` values, an ISO `report_date_wat`, timezone-aware ISO-8601 publication and kickoff timestamps, and a non-empty `selections` array. Include source references and a source manifest when available. The command never fabricates missing selections or source evidence. Repeating byte-equivalent report content under the same ID is idempotent; changing content under an existing ID is rejected. Back up the SQLite database as operational data.\n\n## Delivery sequence

1. Establish append-only report and selection publication storage. **Implemented in this draft.**
2. Add immutable settlement events, explicit corrections, daily/cumulative aggregation, and a score-derived Over 2.5 settlement adapter. **Implemented in this draft.**
3. Connect verified fixture/result capture and provider-rights evidence. **Partially implemented:** the operational ledger can consume the reconciled multi-source full-time result contract and reject fixture mismatches; authenticated provider adapters, rights evidence enforcement, and automated capture are not implemented.
4. Add scheduled result polling, retries, failure alerts, and reconciliation. **Not implemented.**
5. Provide a manual/producer-invoked publication path through the canonical JSON CLI. **Implemented in this draft.** Automatically wire the OMEGAPLUS Over 2.5 and Daily Deep Football Picks generators to emit and publish canonical envelopes. **Not implemented.**
6. Add a historical performance API/dashboard and exportable audit report. **Not implemented.**

## Scope guard

This reporting ledger tracks operational tip-report outcomes only. It must not be used as a substitute for WFD point-in-time eligibility, chronological validation, prospective model evaluation, or model-release approval. Current scientific status remains: zero strict WFD-eligible records; chronological validation not established; predictive accuracy not established; forecasting authorization none; production readiness not established.
