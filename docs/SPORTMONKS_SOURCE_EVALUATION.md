# Sportmonks historical football data source evaluation

Assessment date: 2026-12-21

## Decision

Sportmonks is a credible candidate for broad historical fixture and score coverage,
but it is **not currently qualified as a strict historical result-publication evidence
source**. Do not enable it for production training or claim it solves the WFD timestamp gap
until a provider response sample and written rights confirmation are reviewed.

Official resources:
- Football API: https://www.sportmonks.com/football-api/
- Historical data FAQ: https://www.sportmonks.com/faq/
- Historical coverage guidance: https://www.sportmonks.com/blogs/football-historical-data-coverage/
- Fixture update guidance: https://www.sportmonks.com/blogs/how-football-match-data-gets-corrected-after-the-final-whistle/

## What appears useful

- Sportmonks advertises historical match data across a large number of competitions.
- Historical depth and available detail vary by competition, season, fixture and requested
  data type. Season discovery alone is not evidence of complete fixture/event/stat coverage.
- Fixture records expose a scheduled start field (starting_at) and may include scores,
  state, events, lineups and statistics.
- The FAQ says historical data older than three seasons is a one-time add-on on Starter,
  Growth and Pro plans; Enterprise includes historical access. Plan and coverage must be
  checked against the actual account before purchase.
- The provider describes human scouting and data-partner validation processes. That is
  useful context, but not a substitute for an independently auditable data sample.

## Timestamp and chronology finding

The public fixture-update documentation describes a short rolling update endpoint. The
recently-updated endpoint is intended to identify fixtures whose tracked fields changed
within a small recent window. It is not a permanent historical change log.

Neither a current fixture response nor a provider's generic last_processed_at-style field,
where present, should be treated as the first time a final score became publicly available
unless Sportmonks confirms that exact field semantics in writing and a retained per-fixture
history demonstrates it.

For this reason:
- starting_at may support kickoff chronology after timezone semantics are validated.
- A final score and final state may support a settled outcome record.
- A retrieval timestamp captured by OMEGAPLUS proves only when OMEGAPLUS observed the
  response, not when the score first became available.
- A current response cannot reconstruct what the API returned at an earlier date.
- No field from this provider is currently approved as result_available_at_utc.

## Required provider qualification before purchase or activation

Request a written answer and a small representative export for the intended leagues and
seasons. Require:
1. Exact field definition for the first-publication time of a final score, including
   whether it is per fixture, immutable, retained historically and timezone-qualified.
2. Whether historical versions/change logs are available, not merely the latest fixture.
3. Whether the licence permits commercial use, ML model training, derived model outputs,
   storage of raw responses, and retention after subscription termination.
4. The exact competitions/seasons and fixture counts available to the account, including
   Nigeria NPFL and the selected African leagues.
5. Sample payloads for completed, postponed, abandoned, awarded, corrected-score and
   extra-time/penalty matches.
6. Rate limits, pagination limits, historical add-on cost, export restrictions and SLA.

Do not purchase a paid plan solely to solve chronology until timestamp and rights
questions are answered.

## OMEGAPLUS integration path if qualified

1. Keep the provider disabled while reviewing the contract and sample payload.
2. Add a versioned adapter only after documenting field semantics and stable fixture IDs.
3. Capture exact raw response bytes, HTTP status, allowlisted response headers, source
   endpoint, retrieval time and payload SHA-256 in the existing append-only observation
   ledger.
4. Preserve provider timestamps separately from OMEGAPLUS observation timestamps.
5. Reconcile fixture identity and score against a second independent source. Quarantine
   score conflicts, ambiguous team mappings and unsupported statuses.
6. Only mark a result-publication time as verified when the provider's documented field
   directly proves that fact and the contract allows its use. Otherwise leave it null.
7. Run coverage and chronology audits before considering any chronological model test.

## Current conclusion

Sportmonks may improve the breadth of historical match results and fill competition
coverage gaps. Public documentation reviewed so far does not establish a durable,
per-fixture first-publication timestamp for historical final scores. It therefore cannot
currently unlock strict chronological backtesting. OMEGAPLUS already has an append-only
observation ledger and an API-Football results collector; these should be used to build
prospective point-in-time evidence while historical timestamp qualification is pursued.