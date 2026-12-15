# MODEL-11 timestamp-source screen — 2026-12-15

## Decision

No source screened here currently qualifies the existing WFD corpus for strict MODEL-11 rolling-origin evaluation. The screen found two potentially useful complementary paths:

1. A historical match-results dataset that advertises UTC kickoff timestamps, but no documented historical result-publication/first-seen timestamps.
2. A timestamped live-observation/replay feed whose documented archive begins in November 2026, too late and too short to repair the multi-season historical gap.

These are acquisition leads, not approved data sources. No download, purchase, licence acceptance, import, or model use is authorized by this screen.

## Candidate A — Football Charts match results and goal timing

- Dataset: *Football Match Results and Goal Timing, 92 Leagues (2023–2026)*.
- DOI: https://doi.org/10.5281/zenodo.23348754
- Catalog description reports 76,991 completed matches from 92 leagues in 42 countries, with match_date and `kickoff_utc`, spanning February 2023 to July 2026.
- Catalog lists CC BY 4.0.
- Potential value: independently supplement kickoff chronology for the covered competitions/seasons, after checking the original Zenodo record, schema, per-row completeness, corrections, identity matching and attribution.
- Missing requirement: the published description does not identify per-match original result-publication timestamps or contemporaneous first-seen logs. It therefore cannot establish historical result availability by itself.
- Decision: **kickoff-time candidate only; not sufficient for strict MODEL-11 eligibility.**

Reference: NLM Dataset Catalog record for DOI 10.5281/zenodo.23348754.

## Candidate B — Sports Replay Lab point-in-time sports feed

- API documentation: https://data.sporticker.com/docs/
- The API documents UTC `scheduled_start_at`, live sports observations with `observed_at`, and a match state endpoint that returns only data received by a requested point-in-time `at`.
- The history/replay documentation describes tick-by-tick match timelines.
- The documented archive starts in November 2026; plan history windows are 24 hours, 30 days, 90 days, or since launch depending on plan.
- Potential value: prospective collection of immutable, timestamped live observations and result-state transitions from now onward, if the provider can supply durable raw exports and contractual retention/derived-use rights.
- Limitations: this does not reconstruct pre-November-2026 history. The docs' example distinguishes source update, observation and received timestamps; these semantics must be contractually confirmed for final-score availability. API access, terms, retention rights, coverage and independent source verification remain unreviewed.
- Decision: **prospective evidence-capture candidate only; not a historical backfill source.**

## Candidate C — Football Soccer API historical archive

- Documentation: https://footballsoccerapi.com/documentation/historical-data
- The provider advertises 1,697,522 matches across 1,397 competitions in 178 countries over ten seasons, with competition/season field-coverage blocks and nightly archive rebuilds.
- Potential value: possible broad historical kickoff/result and coverage source, subject to inspection of actual fields and competition/season coverage.
- Limitation: the public historical-data description documents archive freshness (`data_as_of`) and nightly rebuilds, but does not document per-match historical result-publication or first-seen timestamps. A current nightly snapshot timestamp is not original result availability.
- Decision: **historical results/coverage candidate; availability evidence unproven.** Obtain schema samples and written timestamp semantics before any acquisition or eligibility claim.

## Candidate D — OpenFootball world

- Repository: https://github.com/openfootball/world
- The project describes public-domain fixture/result data and includes selected African competitions, including Nigeria, Egypt, Morocco and Algeria.
- Some source files may include local kickoff time, but the project describes volunteer updates without a guaranteed update schedule.
- Potential value: competition-specific fixture and kickoff reconciliation, especially where WFD coverage is weak.
- Limitation: repository commit/update time is not necessarily the time a final result first became public; no general row-level publication-time guarantee is documented.
- Decision: **fixture/kickoff reconciliation candidate; not result-availability evidence.**

## Required next diligence

Before any source is imported into the strict benchmark corpus:

1. Obtain the original dataset/API schema and sample raw records, not only marketing/catalog descriptions.
2. Confirm whether the timestamp is event kickoff, provider receipt, source update, first-seen, final-result publication, or archive capture. Keep each as a separate field.
3. Confirm historical depth, per-competition/season coverage, corrections/version history, stable match IDs and raw export availability.
4. Review the exact licence, attribution, retention, redistribution and derived-model rights. A public API or downloadable file is not automatically licensed for the intended use.
5. Preserve raw source bytes/response, capture time, URL/revision, hashes and parser version.
6. Independently reconcile match identities and kickoff times. For availability, require a contemporaneous timestamped record that proves the final result was visible by that time; archive captures are upper bounds, not exact publication timestamps.
7. Run a small, separately reviewed pilot before considering a full import.

## Current scientific status

WFD v1.0.0 remains zero-row eligible for strict MODEL-11: all 114,465 accepted rows are date-only, with no kickoff timestamps or historical result-availability timestamps. The candidates above do not change that result. No MODEL-11 real-world fit, benchmark, performance claim, or production promotion is authorized.
