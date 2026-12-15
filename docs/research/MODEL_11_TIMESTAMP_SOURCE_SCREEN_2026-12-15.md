# MODEL-11 timestamp-source screen — 2026-12-15

## Decision

No source screened here currently qualifies the existing WFD corpus for strict MODEL-11 rolling-origin evaluation. The screen found two potentially useful complementary paths:

1. A historical match-results dataset that advertises UTC kickoff timestamps, but no documented historical result-publication/first-seen timestamps.
2. A timestamped live-observation/replay feed whose documented archive begins in November 2026, too late and too short to repair the multi-season historical gap.

These are acquisition leads, not approved data sources. No download, purchase, licence acceptance, import, or model use is authorized by this screen. A fresh review of the provider's public product page on 2026-12-15 adds important detail to Candidate B below.

## Candidate A — Football Charts match results and goal timing

- Dataset: *Football Match Results and Goal Timing, 92 Leagues (2023–2026)*.
- DOI: https://doi.org/10.5281/zenodo.23348754
- Catalog description reports 76,991 completed matches from 92 leagues in 42 countries, with match_date and `kickoff_utc`, spanning February 2023 to July 2026.
- Catalog lists CC BY 4.0.
- The dataset card exposes a 77k-row sample and documents `kickoff_utc` as an ISO-8601 UTC instant. The 2026.10 release says kickoff times were corrected to UTC; the prior 2026.09 release used Central European local-clock values despite the earlier UTC description. Any acquisition must pin and verify the corrected release, not trust the earlier `time` field.
- The card reports 83 rows where goal-minute counts disagree with full-time scores; these rows require quality handling if goal events are used. This defect does not itself invalidate the score or kickoff fields, but those fields still require independent checks.
- The catalog identifies DOI `10.5281/zenodo.23348754`, while an older README revision embedded in the dataset repository cites DOI `10.5281/zenodo.22295583`. Treat the release-to-DOI mapping as unresolved until the canonical Zenodo record, version and file checksums are matched. Do not cite the older README DOI as proof of the current release.
- The provider describes a daily results pipeline and daily score-agreement checks, but does not publish row-level first-seen/result-publication timestamps or a historical change log sufficient to reconstruct them. Repository commit times only date file revisions; they do not establish when individual results first became available.
- Potential value: independently supplement kickoff chronology for covered competitions/seasons, after checking the canonical Zenodo record, pinned release files, full schema, per-row completeness, corrections, identity matching and attribution.
- Missing requirement: neither the catalog record nor the dataset card documents per-match original result-publication timestamps or contemporaneous first-seen logs. It therefore cannot establish historical result availability by itself.
- Decision: **kickoff-time candidate only; not sufficient for strict MODEL-11 eligibility. Acquisition remains on hold until the DOI/version discrepancy and exact release artifact are resolved.**

References: NLM Dataset Catalog record; Hugging Face dataset card and file commit history; provider API and methodology pages.

## Candidate B — Sports Replay Lab point-in-time sports feed

- API documentation: https://data.sporticker.com/docs/
- The provider's public product page says every exchange message is stored unchanged before parsing, each quote has both exchange time and collector-received time, and point-in-time replay returns only data received by the requested cutoff.
- It also says live score/minute data comes from a separate sports feed covering only part of matches (36 of about 100 on 2026-11-09); other matches receive a final result when the prediction market settles. The provider says stored prices and live scores begin 2026-11-08 20:07 UTC, with a known collector outage from 2026-11-13 20:05 to 2026-11-20 04:25 UTC.
- Potential value: prospective capture of immutable, collector-timestamped score messages for the subset with live-score feed coverage. This can potentially establish when this provider received an observation, not necessarily when the result first became publicly available.
- Critical distinction: a market settlement timestamp is not automatically the original publication/availability timestamp of the football result. Settlement-derived final results are delayed observations and must be stored as such (for example, `provider_result_observed_at`), not relabelled as exact first-publication time. Only raw score/result messages with documented event semantics and collector-received timestamps could support a provider-specific observed-availability bound. Provider feed coverage, raw export access, retention and derived-use rights, and independent source authenticity remain unverified.
- Decision: **prospective provider-observation candidate only; no historical backfill, and no proof of global first-publication time.**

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
4. Review the exact licence, attribution, retention, redistribution and derived-model rights. A public API or downloadable file is not automatically licensed for the intended use. For Sports Replay Lab, its public page says raw-data redistribution/resale is prohibited; obtain written confirmation that the intended internal research, retained evidence artifacts and derived-model use are permitted.
5. Preserve raw source bytes/response, capture time, URL/revision, hashes and parser version.
6. Independently reconcile match identities and kickoff times. For availability, require a contemporaneous timestamped record that proves the final result was visible by that time; archive captures are upper bounds, not exact publication timestamps.
7. Run a small, separately reviewed pilot before considering a full import.

## Current scientific status

WFD v1.0.0 remains zero-row eligible for strict MODEL-11: all 114,465 accepted rows are date-only, with no kickoff timestamps or historical result-availability timestamps. The candidates above do not change that result. No MODEL-11 real-world fit, benchmark, performance claim, or production promotion is authorized.
