# MODEL-11: Historical result source acquisition contract

## Purpose

Define a reproducible, licence-aware import boundary for historical match results used by the research-only expected-goals benchmark. This document does not assert that any dataset has been downloaded, imported, or verified.

## Candidate sources and permitted use

### World Football Database (WFD), openly licensed subset

- Dataset: World Football Database: Historical Match Results (openly licensed subset), v1.0.0.
- Archive DOI: https://doi.org/10.5281/zenodo.24420784
- Dataset card: https://huggingface.co/datasets/mattcrawford/world-football-match-results
- Declared compilation licence: CC BY 4.0.
- Declared scope: 114,654 completed matches, 57 competitions, 1888-89 through 2025-26.
- The release intentionally includes only rows from CC0 upstream sources and records upstream provenance/licence.
- Scope limitations include selected European competitions and major international competitions; it is not a global league census and is not a sufficient Africa/NPFL source.
- Required attribution: Matt Crawford, World Football Database, with the archive DOI.\n- Pinned Hugging Face revision: `4ad335e69bb3b8abe2e01a563486a5c399f9e1dd`.\n- Archive: `wfd-match-results-v1.0.0.zip` (1,394,931 bytes); published SHA-256: `cdaa881c3e5816bc729d7e0f2050644899f4092f007099f55aa418ec11eaddb8`.\n- Acquisition command: `omegaplus-acquire-wfd --output raw/wfd-match-results-v1.0.0.zip`. It stores the immutable archive and a provenance manifest; parsing remains a separate step.

### OpenFootball world and competition repositories

- Repository: https://github.com/openfootball/world
- Declared data licence: CC0-1.0 / public domain.
- Includes selected African competition data, including Nigeria, Egypt, Morocco and Algeria.
- Coverage varies by competition and season. Repository presence does not prove a season is complete.
- Preserve repository URL, commit SHA, path, retrieval timestamp and source-file SHA-256 for every imported snapshot.

These sources are candidates only. Before ingestion, inspect the exact archive/repository file, its licence notice, schema, season scope and upstream update history. Do not infer a source licence from a third-party summary alone.

## Excluded or separately gated sources

- Football-Data.co.uk: useful for reconciliation research, but do not redistribute or import into the open training corpus unless the applicable terms explicitly authorize the intended use.
- Commercial APIs and feeds: disabled unless an explicit licence and retention/derived-data policy is reviewed.
- Wikipedia and CC BY-SA sources: excluded from the CC BY/CC0 corpus unless a separate compatible share-alike compliance path is approved.
- Unattributed CSV mirrors, scraped pages, bookmaker odds dumps and datasets with unclear provenance: reject.

A dataset being publicly downloadable does not make it openly licensed.

## Immutable acquisition record

For each source snapshot, record:
- source_id and source name;
- canonical source URL and exact archive/repository revision;
- retrieved_at_utc;
- file path and SHA-256;
- declared dataset licence and upstream licence;
- attribution text and source citation;
- parser/version identifier;
- schema version;
- competition and season coverage observed in the file;
- acquisition outcome and any exclusions.

Never overwrite an acquired raw snapshot. Corrections create a new snapshot with a new hash and an explicit supersedes relationship.

## Fixture and result semantics

The canonical import must distinguish:
- scheduled fixture with no score;
- completed fixture with an observed score (including 0-0);
- postponed;
- cancelled;
- abandoned;
- awarded / walkover;
- unknown or unclassified status;
- missing fixture not present in the source.

A missing row is not a match record and is not a 0-0 result. A blank score is not zero. Do not synthesize expected fixtures from league-round assumptions. Do not convert absent fixtures into losses, draws, goals, or negative training labels.

The current completed-results schema is not, by itself, a complete fixture inventory. Where the source only supplies completed matches, mark fixture-status coverage as unavailable and do not claim schedule completeness.

## Source reconciliation

1. Retain every raw row and its original source identity.
2. Normalize team and competition names only into separate comparison keys; preserve original labels.
3. Candidate match matching uses competition/season, normalized home/away identities and date; kickoff may refine a match but must not silently override conflicting evidence.
4. Do not use score values to establish match identity.
5. Exact duplicate source rows, likely duplicate fixtures and conflicting scores are separate audit outcomes.
6. A cross-source score disagreement is quarantined for review; never majority-vote or silently choose one.
7. Keep source-specific status and score fields. Record adjudication evidence and reviewer decision if a conflict is resolved.
8. A source's absence of a fixture is not evidence that the fixture did not occur.
9. Reconciliation reports must show matched, unmatched, duplicate-candidate, conflicting-score and status-conflict counts by competition and season.

## Leakage and eligibility

- Training rows require valid, non-negative full-time goals, valid teams/competition, a known match date or kickoff, and result availability strictly before the fold cutoff.
- Kickoff and result-availability timestamps must both be strictly before training cutoff.
- A source retrieval timestamp is not necessarily the true publication/result-availability timestamp. If no defensible availability timestamp exists, the row must be flagged as availability-unknown and excluded from strict leakage-safe evaluation unless a documented conservative proxy is approved.
- Test fixtures must be strictly after the fold cutoff and have observed results available for scoring.
- Do not use test outcomes, future standings, end-of-season aggregates, retrospectively updated ratings, or odds captured after kickoff as pre-match features.
- Fit all transformations and team/competition mappings inside each training fold, or use versioned mappings demonstrably available before the fold cutoff.
- Hyperparameter selection uses separate chronological validation data; the final holdout remains untouched until the protocol is frozen.

## Dataset completeness and missingness

A row-count audit cannot establish completeness. Completeness requires an independently sourced expected-fixture inventory with its own provenance and coverage statement. If no independent inventory exists, report observed coverage only and explicitly mark completeness as unknown.

All missingness reports must distinguish:
- source not covering the competition/season;
- source file unavailable;
- fixture absent from source;
- fixture status unknown;
- score absent;
- result availability timestamp absent;
- excluded due to conflict or invalid data.

Never encode any of these conditions as 0 goals or as a 0-0 result.

## Import acceptance gates

No source is accepted into the benchmark corpus until:
1. exact file and licence are inspected;
2. raw snapshot and SHA-256 are stored;
3. parser is tested against source-specific edge cases;
4. row-level provenance is retained;
5. score/status/date semantics are mapped without imputation;
6. duplicate and conflict audits are emitted;
7. competition-season coverage is reported with completeness caveats;
8. a second independent source is used for reconciliation where available;
9. leakage eligibility is tested;
10. a reproducible import manifest is produced.

## Current status

No historical dataset import is performed by this contract. No data provider is enabled. No model is trained or promoted. The only research-enabled market remains Over 2.5 goals. The expected-goals model remains research-only pending independently verified data and leakage-safe real-world evaluation.


## WFD date quarantine behavior

The canonical v2 importer quarantines WFD rows whose date field is blank or is
not a valid ISO date / timezone-aware ISO-8601 timestamp. It does not invent a
date, substitute midnight UTC, or silently discard the source row. Each excluded
row is written to a separate JSONL quarantine sidecar with its physical CSV line
number, validation reason, and parsed source fields; the sidecar SHA-256 and
accepted/excluded row counts are recorded in the import manifest. Other row
validation failures remain fatal. Date-only rows remain date precision and
cannot enter kickoff-ordered features; timestamp rows require an explicit
timezone. Quarantined rows are not canonical match records and are not eligible
for training or forecasting.
