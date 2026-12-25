# MODEL-12 — Chronological validation and predictive evidence

## Phase 1: WFD data-readiness audit

This phase determines whether the pinned World Football Database snapshot can
support a leakage-controlled chronological benchmark. It does not fit a model
or change eligibility rules.

The audit requires independently pinned source-archive and canonical-snapshot
SHA-256 digests. It reports overlapping row-level exclusion reasons, primary
exclusion reasons, schema gaps, duplicate identities, conflicting fixture
records, competition/season coverage, and strict eligible-record counts.

### Non-negotiable chronological evidence

- A timezone-aware kickoff timestamp is required to order matches precisely.
- A separately evidenced result-publication/availability timestamp is required
  to establish when a historical result became knowable.
- `retrieved_at_utc` records when this dataset was collected; it is not evidence
  of when the result was first published and must never substitute for it.
- Row-level training licence, valid score, stable fixture identity, and HTTPS
  source attribution remain required.
- No missing timestamp is imputed from a date, season, round, or retrieval time.

### Current pinned snapshot observations

The acquisition artifact contains 114,465 canonical records across 48
competitions and 341 competition-season groups. All 114,465 records have
date-only precision and no kickoff timestamp. The canonical v2 schema has no
result-publication/availability timestamp column. Consequently, the strict
chronological benchmark eligibility count is zero, irrespective of the
allowlisted CC0-1.0 row-level licence.

The supplied snapshot also contains one repeated fixture identity group with
conflicting scorelines (two records), no duplicate match IDs, and 81,916 rows
without a round label. These issues are separately reported; they are not
silently deduplicated or repaired. The dataset contains 778 distinct team
labels but no explicit home/away team ID columns. Expected-fixture inventory
is absent, so completeness cannot be inferred from this dataset alone.

### Exit criteria

Do not start a chronological backtest until a source supplies auditable
publication-availability times, precise kickoff times where same-day ordering
matters, stable team/fixture identity reconciliation, and documented expected
fixture coverage. Preserve zero strict eligibility until those requirements
are met. No predictive accuracy, forecasting authorization, or production
readiness follows from this audit.
