# MODEL-11: Historical result-availability evidence contract

## Decision

MODEL-11 strict rolling-origin evaluation requires two independently evidenced event times for every training result:

1. `kickoff_utc`: when the fixture began, normalized to UTC.
2. `result_available_at_utc`: the earliest defensible time at which the final result was publicly available to the forecasting system's intended user.

Both must be strictly earlier than the fold cutoff. A timestamp recording when OMEGAPLUS later downloaded or imported a historical dataset is not a substitute for either event.

Current decision: **no historical availability source or conservative proxy is approved**. Rows without qualifying evidence remain availability-unknown and are excluded from the strict chronological MODEL-11 benchmark. Under `MODEL_11_DEVELOPMENT_POLICY.md`, this strict eligibility requirement is not a gate on unordered historical fitting, season-aware experiments, or other non-chronological MODEL-11 research. This is an eligibility decision, not a model-performance result.

## Critical field-semantics correction

The legacy `MatchRecord.retrieved_at_utc` field and canonical v2 `retrieved_at_utc` field describe snapshot retrieval/import time. They do not establish when a result first became publicly available.

The current MODEL-11 fitting and rolling-origin benchmark paths have been corrected to require an explicit `result_available_at_utc` value and do not fall back to `retrieved_at_utc`. The field is populated by the canonical CSV ingestion path only when supplied adjudicated exact-publication evidence resolves for the same immutable `match_id`; a bare CSV timestamp is rejected. Missing evidence remains unknown and is excluded.

The evidence dataclass and resolver validate metadata shape, adjudication state, timestamp consistency and an independent licence decision. Strict eligibility requires an explicit `licence_status="approved"`, a documentary `licence_reference`, `licence_reviewed_by` and timezone-aware `licence_reviewed_at_utc`; free-text `licence_basis` is descriptive only and never implies approval. Pending or rejected licence reviews are ineligible. The evidence-ledger schema is versioned as v2; v1 ledgers are rejected and must be explicitly reviewed/migrated rather than silently assumed licensed. A separate artifact verifier now checks supplied raw bytes or a preserved regular file against the recorded SHA-256, using bounded streaming reads for files and rejecting symlinks, empty artifacts, oversize files and digest mismatches. This establishes byte integrity only: it does **not** independently authenticate the source, prove that the artifact is contemporaneous, establish timestamp semantics or licence rights, or prove that an adjudicator's decision is correct. Those remain external evidence-review obligations. Lower-level direct construction of `MatchRecord` is possible for internal/test code, so benchmark entry points must continue to enforce eligibility and must not treat arbitrary object construction as source verification.

## Acceptable evidence hierarchy

Acceptable sources, subject to row-level provenance and licence review:

1. **Contemporaneous official publication record** — an official league, federation, club or competition match-centre/API response with a trustworthy publication/update timestamp and a preserved response or archive.
2. **Contemporaneous independent data-provider snapshot** — a licensed provider's timestamped event/result feed or immutable historical snapshot whose timestamp semantics are documented.
3. **Trusted web archive capture** — a timestamped capture showing the final score already published, with capture time treated as an upper bound on availability (not the original publication time).
4. **Auditable internal first-seen log** — immutable OMEGAPLUS ingestion logs recorded at the time, with synchronized UTC clock, source response hash, source URL/provider, and event identity.

A current page's `dateModified`, current API retrieval time, dataset release date, file commit date, or current import timestamp is not evidence of the original result-publication time unless the provider explicitly documents that semantic and the timestamp is preserved historically.

For every availability observation, retain:
- immutable match ID and source fixture identity;
- source/provider and canonical URL or endpoint;
- observed timestamp, timezone, and timestamp meaning;
- whether the value is exact publication time or only a first-seen upper bound;
- retrieval/capture timestamp separately from the event timestamp;
- raw response/archive reference and SHA-256;
- parser/version, licence/retention basis, and adjudication status.

Conflicting observations must be quarantined or conservatively resolved to the latest defensible upper bound. Do not average timestamps or infer them from match dates.

## Conservative proxy policy

A proxy is not automatically conservative merely because it adds a fixed delay after kickoff or the match date. Publication delays vary, and a fixed lag can still place a result before it was actually available.

A proxy may be considered for a separately labelled sensitivity analysis only after all of the following are supplied and reviewed:

- an independent, representative validation sample spanning competitions, seasons, providers, weekends, delayed/abandoned matches and correction cases;
- paired contemporaneous publication/first-seen evidence establishing the distribution and worst observed delay;
- a documented upper-bound rule with an additional safety margin;
- measured false-early rate of zero on a held-out audit sample, with sample size and confidence bound reported;
- an explicit owner approval naming the exact proxy rule, scope, validation evidence and permitted benchmark label.

Even if approved, a proxy-based result must be reported separately from an observed-timestamp strict benchmark. It must not be described as fully leakage-safe real-world performance unless the evidence establishes that the proxy is a valid upper bound for the target population. If those conditions cannot be met, no proxy is used.

## Fold eligibility rules

For a training row at cutoff (C):
- kickoff must be a timezone-aware timestamp and `kickoff_utc < C`;
- result availability must be evidenced and `result_available_at_utc < C`;
- the result must be final under the source's documented status semantics;
- a date-only record is ineligible for kickoff-ordered evaluation;
- unknown, ambiguous, post-corrected without historical version evidence, or conflicting availability is ineligible.

For a test fixture:
- kickoff must be strictly after the fold cutoff;
- the final label must be observed for scoring;
- scoring-label retrieval time is recorded separately and must not be represented as pre-match information;
- fixture coverage and unscored/unavailable outcomes are reported explicitly.

All cutoffs and event times are normalized to UTC. Equality with a cutoff is not eligible for training.

## WFD v1.0.0 decision

The acquired WFD v1.0.0 release contains 114,465 accepted rows in the corrected research overlay, all date-only, with no kickoff timestamps and no historical result-availability timestamps. Its `retrieved_at_utc` values describe the 2026 acquisition/import, not historical availability.

Therefore WFD v1.0.0 contributes **zero eligible rows** to the strict MODEL-11 chronological benchmark. This remains unchanged, but it is no longer a development blocker for MODEL-11. The checksum-pinned release may be used for permitted unordered historical fitting and non-temporal research under `MODEL_11_DEVELOPMENT_POLICY.md`, subject to row-level licence approval and provenance controls. Do not impute kickoff times, use the 2026 retrieval time as availability, or infer availability from the match date.

## Required implementation and acceptance tests

Before benchmark execution:
1. Add a distinct optional/required-by-benchmark `result_available_at_utc` field or immutable match-ID evidence ledger; preserve `retrieved_at_utc` unchanged. **Implemented as an optional `MatchRecord` field plus immutable evidence records and a fail-closed resolver.**
2. Make ingestion populate availability only from adjudicated exact-publication evidence; reject bare CSV timestamps and exclude missing evidence. **Implemented in `parse_match_rows` and `load_matches_csv`; direct construction of `MatchRecord` remains a lower-level trusted-code boundary and must not be mistaken for provenance verification.**
3. Preserve evidence identifiers on each ingested `MatchRecord`, include availability and evidence references in the canonical-record integrity hash, and report availability-lineage counts in import manifests. **Implemented; this retains references and detects record-lineage changes but does not itself archive or authenticate the underlying evidence bytes.**
4. Persist the complete evidence metadata ledger with a versioned deterministic JSON schema, stable ordering, duplicate-ID rejection, UTC-normalized round trips and a SHA-256 digest. **Schema v2 records explicit licence status and documentary review lineage; strict eligibility requires approved licence review.** Bind the ledger digest/count into import manifests and verify that every record reference resolves to evidence for the same match. **Implemented for metadata records.**
5. Preserve raw source bytes in a separately governed artifact store and verify each artifact against its evidence-record SHA-256 before adjudication or import. **Integrity verification helper implemented; artifact acquisition, durable storage, access controls, retention and source authenticity remain external.**
6. Make MODEL-11 fitting and the rolling-origin harness require explicit availability evidence; missing values must fail closed or be excluded with a counted reason.
7. Remove every fallback from result availability to retrieval time.
8. Report counts for observed timestamps, validated upper-bound observations, proxy-derived values, unknown values, conflicts and exclusions by competition/season/source.
9. Test that changing `retrieved_at_utc` alone cannot change training eligibility.
10. Test exact-cutoff exclusion, missing availability exclusion, timezone normalization, conflicting evidence quarantine, and no-proxy default. **Exact-cutoff exclusion and missing-availability/retrieval-time separation are covered by benchmark regression tests; broader timezone, conflict and no-proxy behavior are covered by evidence and benchmark tests.**
11. Keep proxy sensitivity outputs distinct from strict observed-timestamp results.
12. Freeze fold cutoffs and validation/holdout boundaries before inspecting final holdout outcomes.

## Governance

This document does not authorize an availability-time proxy, strict chronological benchmark, forecast, production promotion or predictive-improvement claim. MODEL-11 unordered research is governed separately by `MODEL_11_DEVELOPMENT_POLICY.md`; that policy does not authorize proxies or change strict evidence adjudication. The existing owner authorization for WFD v1.0.0 acquisition and quality audit remains limited to that dataset.
