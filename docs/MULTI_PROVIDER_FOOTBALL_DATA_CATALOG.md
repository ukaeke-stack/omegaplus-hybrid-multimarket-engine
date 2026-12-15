# Multi-provider football data catalog

## Purpose

OMEGAPLUS can use multiple football-data providers where they add distinct,
well-sourced information: historical results, fixtures, live scores, match
events, team/player statistics, lineups, injuries, standings and odds. A
provider is not valuable merely because another website repeats the same score.

The catalog in `config/provider_catalog.example.json` is intentionally empty.
Populate it only after the provider has a corresponding entry in the source
registry and its claims have supporting evidence.

## Evidence model

Each provider profile records:

- provider kind;
- available data domains and delivery modes;
- historical-depth, live-data and competition-coverage evidence states;
- terms-review state and supporting evidence references.

Capability states are `unknown`, `documented` or `verified`. A marketing
statement or endpoint list can support `documented`; `verified` requires
direct evidence of actual accessible coverage and fields for the relevant
account/plan and competition/season. Never infer complete coverage from a
global competition count.

## Permission boundary

This catalog does **not** grant access or rights. The existing source registry
remains authoritative for acquisition, research, model-training and
commercial-use permissions. All source permissions remain false by default.
A provider may have excellent technical coverage and still be prohibited from
commercial model training or product use.

Do not scrape consumer apps or bypass access controls. Prefer documented APIs
or licensed feeds. Before enabling a provider, review its API terms, data
retention, derived-data/model-training rights, commercial serving rights,
attribution requirements, rate limits, historical depth and coverage by
competition and season.

## ML data handling requirements

1. Preserve provider source IDs, retrieval timestamps and provider-native match
   IDs. Provider IDs are not interchangeable.
2. Keep raw provider observations separate; reconcile to canonical match IDs
   only through explicit, auditable identity mappings.
3. Store event update/correction sequence and observation time for live feeds.
4. Distinguish unavailable/null values from numeric zero.
5. Prevent post-kickoff and post-event information from leaking into pre-match
   training features.
6. Evaluate source freshness, completeness, correction rate and disagreement
   rate before using a feed as a model feature.
7. Track historical, pre-match and in-play data separately. Live data is not
   automatically suitable for historical training unless point-in-time snapshots
   and timestamps are retained.

## Initial implementation status

This increment provides the typed catalog, validation, deterministic summary
and tests. It does not register or connect Sofascore, Flashscore, FotMob,
365Scores, ESPN or any other provider; it does not call external APIs, download
data, enable sources, change permissions or train models. Provider-specific
coverage and commercial rights remain unverified until separately reviewed.
