# MODEL-11 prospective result-observation capture pilot

## Status and scope

**Design only. Not an approved provider integration, evidence-policy change, or benchmark input.**

This pilot is intended to collect new, prospective evidence about when a provider exposed a completed match result to our collector. It cannot reconstruct historical publication times for WFD v1.0.0. It must remain separate from the strict `result_available_at_utc` field until a separate policy decision and independent adjudication approve a specific evidence class.

No API credentials, subscription, purchase, licence acceptance, data import, or model use is authorized by this document.

## Core distinction

Store these as different facts; never collapse them into one timestamp:

- **provider_event_time**: timestamp supplied by the provider for the source-side change, with documented semantics.
- **collector_received_at_utc**: our clock time when the complete response/message reached the collector.
- **collector_persisted_at_utc**: time the raw payload and metadata were durably committed.
- **retrieved_at_utc**: time of an explicit historical/API read, if different from streaming receipt.
- **match_kickoff_utc**: event time from a separately verified kickoff source.
- **result_first_observed_at_utc**: earliest time our continuously operating collector actually observed a qualifying final-result payload. This is a collector observation, not proof of the provider's or public web's first publication time.

A provider update timestamp, archive build timestamp, HTTP Date header, market-close timestamp, match end time, or our later API retrieval time must not be relabelled as exact public result availability.

## Minimum append-only observation record

Each raw observation should retain:

- stable provider and provider-event identifiers;
- our canonical match identifier and match-identity adjudication reference;
- sport, competition, season, teams and match date;
- raw provider status and score fields, without destructive normalization;
- provider event/update timestamp and its documented meaning;
- collector receipt and persistence timestamps in UTC;
- request endpoint/channel, cursor/sequence, poll interval and response status;
- raw response/message object reference, byte length and SHA-256;
- parser name/version and normalized payload hash;
- source schema/API version and documentation snapshot;
- subscription/producer/coverage mode and entitlement;
- licence identifier, documentary reference, retention limits and review status;
- observation classification and adjudication history;
- links to prior observations and any later corrections, removals or reversals.

Raw observations are immutable. Corrections append new observations; they never overwrite earlier payloads or timestamps.

## Capture protocol

1. Start only after a documented licence/retention review and explicit provider-access approval.
2. Record collector clock synchronization and UTC configuration; monitor clock drift.
3. Poll or subscribe continuously with persisted cursors/sequences. Store every raw page/message before parsing.
4. Record both provider timestamps and local receipt/persistence timestamps.
5. Preserve gaps, outages, rate limits, pagination failures, reconnects, duplicate deliveries and stale responses as first-class capture events.
6. Reconcile provider fixture IDs to canonical match IDs through an auditable identity map. Ambiguous mappings are quarantined.
7. Capture all post-match revisions, including score corrections, status reversals and abandoned/awarded outcomes.
8. Independently compare a sample with a second source. This checks result correctness, not the exact time of first public availability.
9. Produce a coverage report by competition, date, status, capture continuity and missingness before any scientific use.
10. Keep this pilot dataset outside MODEL-11 training/benchmark paths until an explicit approval changes the eligibility policy.

## Provider-specific cautions

### DataSportsAPI changed-fixtures feed

The public contract describes `updatedAt` as the last moment the score, status, winner or result note moved; late corrections count. A fixture first encountered already settled receives the time of the provider copy/read. The changed feed is documented with a maximum seven-day lookback. Therefore:

- retain `updatedAt` as provider update time only;
- retain our poll/receipt time independently;
- never treat the first poll of an already-settled fixture as the historical first-publication time;
- never infer uninterrupted capture from a successful later poll;
- retain every changed-feed page and cursor, including empty polls and failures.

### Sportradar Unified Odds Feed

Do not equate `ended` with confirmed results. `closed` has narrower producer/coverage semantics and may not occur for live-only events. Result-change `update_time` may represent later corrections. Preserve producer, subscription and coverage mode, the first actual result-bearing payload, all subsequent corrections, and our receipt time separately. Confirm retention and timestamp semantics contractually.

### Sports Replay Lab

Treat `observed_at`, source update time and collector-received time as separate fields. Verify terminal/full-time event semantics, archive continuity, replay completeness, raw export access and contractual retention/derived-use rights before any pilot.

## Candidate observation classifications

- `provider_update`: source/provider says a result-related field changed.
- `collector_first_seen`: our collector first captured this result state after continuous capture began.
- `confirmed_result_observation`: a payload satisfies provider-specific terminal-result and score validation rules.
- `correction`: a later payload changes a previously observed result.
- `coverage_gap`: capture continuity is not established across the interval.
- `historical_snapshot`: fixture was already settled when first retrieved; exact first-seen time is unknown.
- `ambiguous`: timestamp semantics, match identity, result status or provenance are unresolved.

None of these classifications automatically qualifies as strict exact-publication evidence.

## Pilot acceptance gates

A pilot may be considered technically complete only when:

- raw payloads and hashes are reproducible;
- collector receipt timestamps are generated and persisted independently;
- cursor/sequence continuity and all gaps are auditable;
- provider status and correction semantics are demonstrated with real licensed samples;
- match identity, score and competition coverage are independently reconciled;
- licence, retention, derived-use and deletion requirements are documented;
- schema/parser versions and all transformations are reproducible;
- a reviewer has adjudicated the evidence class without conflating observation time with publication time.

Passing these gates establishes a trustworthy prospective observation dataset. It does **not** establish exact first public publication time unless the provider's semantics and independent evidence specifically prove that claim.

## MODEL-11 governance boundary

Until separately approved:

- do not populate `MatchRecord.result_available_at_utc` from provider update, collector receipt, retrieval, end-time or archive timestamps;
- do not relax the current fail-closed evidence resolver;
- do not backdate collector observations;
- do not use this pilot for real-world MODEL-11 fitting, rolling-origin benchmarking or performance claims;
- keep WFD v1.0.0 at zero strict eligible rows unless new row-level evidence independently satisfies the existing contract.

The pilot's intended outcome is an auditable prospective record of what our collector knew and when it knew it—not a claim about when the result first became public.
