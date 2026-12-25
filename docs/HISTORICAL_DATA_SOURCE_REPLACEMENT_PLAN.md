# Historical data source replacement and acquisition plan

**Decision date:** 2026-12-21  
**Status:** kickoff-and-label archive acquired and audited remotely; result-availability evidence pilot executed; strict point-in-time training eligibility remains zero.  
**Scope:** historical match outcomes, kickoff chronology and independently evidenced result availability.

## Executive decision

Do not keep treating the existing WFD-derived table as the only historical source. Introduce a second, independently sourced historical match archive as a separately versioned source, while retaining the existing WFD material for cross-checking where source rights and provenance permit.

The strongest immediately verifiable open candidate found in this research is:

- **Damir Devetak, Football Match Results and Goal Timing, 92 Leagues (2023–2026), Zenodo DOI 10.5281/zenodo.23348754, version 2026.10.**
- Reported scope: 76,991 completed matches, 92 leagues, 42 countries, from 2023-02-17 through 2026-07-05.
- The published schema includes `kickoff_utc`, home/away teams, half-time/full-time results, scores and goal times.
- The record reports CC BY 4.0, source provenance in `DATA_DICTIONARY.md`, and a version 2026.10 correction adding UTC kickoff instants after an earlier version had local-time/date ambiguity.
- It is a good candidate for a **kickoff-timestamped labels archive**, not yet a point-in-time feature archive.

Canonical record: https://doi.org/10.5281/zenodo.23348754

## Important scientific boundary

This source does **not** publish per-match first-publication or result-availability timestamps. A kickoff timestamp is not a result-publication timestamp. The data release date, file modification time, API retrieval time, and current provider processing time are also not proof of when an individual result first became available.

Therefore:
- The new source can replace date-only WFD rows for tasks that require a verified kickoff instant, after the file, checksum, schema, coverage and source provenance are independently validated.
- It cannot by itself make the strict historical training set eligible when features depend on previous match results whose availability before each forecast cutoff is unknown.
- It must not be used to claim that the zero-eligible-record blocker is solved.
- Do not manufacture availability timestamps by adding a fixed number of minutes to kickoff or by using today's API response timestamps.

## Candidate assessment

| Candidate | What it contributes | Limitations / decision |
|---|---|---|
| Football Charts / Zenodo 2026.10 | 76,991 results; 92 leagues; 42 countries; explicit UTC kickoff field; half-time/full-time scores and goal times; CC BY 4.0 | **Primary candidate for acquisition and row-level audit.** No per-match result-availability timestamps and no odds in the cited release. |
| World Football Database open subset, Zenodo DOI 10.5281/zenodo.24420784 | 114,654 results across 57 competitions, 1888–89 to 2025–26; row-level upstream source and licence; CC BY 4.0; upstream CC0-only release policy | Useful independent result/identity cross-check. Its documented schema has ISO date but does not establish exact kickoff instants or per-match result-availability times. |
| Sportmonks historical API | Historical completed fixtures across 2,200+ leagues; fixture kickoff and detailed results/events; `last_processed_at` field documented | Commercial provider. `last_processed_at` is not first-publication time. No paid subscription or licence acceptance without user approval. Evaluate only after coverage and written data-training/retention rights are confirmed. |
| API-Football | Fixture UTC timestamp, stable fixture IDs, results and match events; broad historical coverage | Current API response/status does not establish historical first result availability. Do not infer availability from update frequency. Requires plan and reuse-rights review before acquisition. |
| football-data.co.uk | Long historical results, odds and match statistics, with kickoff time available for later seasons | Its current data page explicitly limits free data to private individual use and excludes commercial/data-training products using automated bots, scrapers or AI. **Do not ingest for this engine** without written permission and an appropriate licence. |
| Internet Archive Wayback CDX + official competition/club result pages | Capture timestamps for archived pages, potentially proving that a score was visible no later than a given capture | Coverage is uneven and a capture timestamp is an observation bound, not the exact publication time. Use only as conservative evidence; preserve the archived body, URL, digest and capture metadata. |

## Replacement/acquisition workflow

### A. Acquire the open kickoff-and-label archive

1. Canonical record inspected: DOI 10.5281/zenodo.23348754; version 2026.10; exact file `football_charts_matches.csv`; published size 9.8 MB; published MD5 `0b0a72c2c316e6b7a3f522d2e3fb258f`; licence CC BY 4.0.
2. Download only from the canonical Zenodo record. Do not substitute an unverified mirror. The first direct download attempt failed because the execution environment could not resolve Zenodo; retry only from a network-enabled authorized runner.
3. Store the original bytes in immutable raw-source storage. Record retrieval timestamp, canonical URL, DOI, version, file checksum (SHA-256), declared licence, author citation and file metadata.
4. Parse into a new source-specific staging table; do not overwrite or merge into the existing WFD table.
5. Validate schema, row count against the published manifest, date range, UTC offset/format, duplicate fixtures, null kickoff values, impossible scores, goal-time consistency, competition coverage and team identity collisions.
6. Compare overlapping matches with the existing WFD dataset and official match records. Preserve disagreements as conflicts; never silently choose one source.
7. Produce a reproducible data-quality report and source-to-canonical mapping table.
8. Promote only the verified fields into the canonical match store, with per-field provenance and a source version reference.

### B. Build a separate result-availability evidence archive

Use lawful official sources (competition, federation or club match-centre/report pages) and public web-archive captures where accessible.

For each target match, capture:
- canonical match identity and source URL;
- original page bytes or archived response, with SHA-256;
- source publication timestamp if the page explicitly exposes a trustworthy timestamp;
- Wayback/CDX capture timestamp and original URL, if used;
- the exact score/result evidence found in the captured page;
- retrieval timestamp and parser version;
- evidence class and uncertainty.

Evidence classes:
- `EXPLICIT_PUBLISHED_AT`: source exposes an attributable publication timestamp.
- `ARCHIVE_CAPTURE_UPPER_BOUND`: archived page demonstrably contains the result at capture time. The capture time is a conservative no-earlier-than observation bound, not exact publication time.
- `PROVIDER_PROCESSED_AT_ONLY`: provider processing timestamp; never treated as first publication.
- `UNKNOWN`: no defensible time evidence.

For a forecast cutoff, a previous result may be used only if the evidence proves it was available no later than that cutoff. An archive capture after the cutoff makes that result unavailable for the backtest, even if it may have been published earlier. A capture before cutoff that visibly contains the result is usable as a conservative observation bound, subject to page integrity and provenance checks.

### C. Expand coverage only with rights-cleared sources

Evaluate provider contracts and coverage without incurring spend:
- Request written confirmation that historical fixture/result data may be used for internal model training, retained in immutable raw storage, transformed into derived features, and used in commercial software if that is a future product requirement.
- Request field-level coverage by competition and season, exact semantics for kickoff, result correction history, and any publication/first-seen timestamps.
- Require a sample export and schema before integration.
- Do not accept a trial that prohibits automated/model training or long-term retention.
- Do not buy a plan, accept a new legal agreement, or expose API credentials without explicit user approval.

## Data model requirements

Keep these times distinct; do not overload one timestamp column:

- `scheduled_kickoff_utc`: scheduled kickoff instant as reported by a source.
- `actual_kickoff_utc`: actual kickoff instant, only if independently evidenced.
- `result_event_time_utc`: time the match reached the relevant settlement state, if evidenced.
- `source_published_at_utc`: source-declared publication time, if evidenced.
- `first_observed_at_utc`: earliest time this system itself captured the result.
- `archive_capture_at_utc`: external archive capture timestamp, when applicable.
- `retrieved_at_utc`: when the collector retrieved the payload.
- `source_updated_at_utc`: provider's update/processing time, if supplied.

Every timestamp needs source, precision, semantics, evidence reference and confidence. Do not treat a date-only field as midnight UTC.

## Training policy after acquisition

- The new archive may support kickoff-ordered target/label analyses once verified.
- It may support features derived solely from fixtures and other pre-match facts with defensible point-in-time provenance.
- Any historical feature derived from a previous match result must have a defensible availability bound before the forecast cutoff.
- Keep the strict training eligibility count at zero until the required feature lineage exists. Publish separate counts for kickoff-valid labels, result-evidence coverage, feature-complete rows and strict training-eligible rows.
- Use time-based walk-forward evaluation and a final untouched chronological test period only after the dataset audit passes.
- No model promotion based solely on a larger row count.

## Immediate implementation sequence

1. Acquire and validate the Football Charts 2026.10 release in a separate source-specific artifact; record checksum and row-level quality metrics.
2. Build the cross-source match identity and conflict report against WFD.
3. Pilot result-availability evidence reconstruction on a bounded sample of high-coverage top-flight matches using official pages and archived captures.
4. Measure eligible sample yield by competition and season before scaling archival retrieval.
5. If yield is inadequate, pursue a rights-cleared commercial provider quote/sample; no purchase without approval.
6. Only then update the strict WFD/chronological training audit with observed counts.

## Research references

- Football Charts / Devetak, 2026.10, Zenodo: https://doi.org/10.5281/zenodo.23348754
- World Football Database open subset, Zenodo: https://doi.org/10.5281/zenodo.24420784
- Sportmonks historical results database: https://www.sportmonks.com/football-results-database/
- Sportmonks fixture glossary (includes `last_processed_at`): https://www.sportmonks.com/glossary/fixtures/
- API-Football fixture documentation: https://www.api-football.com/documentation_v3
- football-data.co.uk data-use restrictions: https://www.football-data.co.uk/data
- Internet Archive Wayback CDX API: https://github.com/internetarchive/wayback/blob/master/wayback-cdx-server/README.md

## Current state

This document records a source decision and a safe acquisition plan. The Zenodo archive has been identified from its public catalogue metadata, but the canonical binary has **not** been downloaded, hashed, parsed or imported in this repository. No row counts from an actual downloaded file, no validation results and no increased training eligibility are claimed here.

## Acquisition and independent audit update — 2026-12-21

The pinned Zenodo release was downloaded by GitHub Actions and preserved as the
workflow artifact `football-charts-zenodo-2026.10` (artifact ID
`17421546649`, 30-day retention). The audit ran successfully on the branch.
The independently re-downloaded artifact was inspected locally in this
engineering session.

Verified integrity:
- Rows: 76,991; expected rows: 76,991.
- Competitions: 92; countries: 42.
- Kickoff UTC present and timezone-aware: 76,986 rows; missing: 5.
- Published MD5 matches: `0b0a72c2c316e6b7a3f522d2e3fb258f`.
- Downloaded SHA-256: `08d1a0863d703550fe6e7fb1ef9faed4ea3cea95c664012373b1a1e1f159be10`.
- Two duplicate rows beyond first occurrences were found across two fixture keys;
  one duplicate key has conflicting final scores. Both duplicate keys must be
  quarantined pending reconciliation.
- 78 goal-time count mismatches, 7 invalid goal-time rows, 2 partial goal-time
  rows and 85 missing/invalid half-time scores were reported. These are
  auxiliary-field defects and must not be silently imputed.

The validator now cross-checks the explicit full-time score against home/away
goal columns and the H/D/A result code, and reports duplicate-key conflicts.
It estimates 76,984 kickoff-and-score archive candidates before the point-in-time
availability gate. This is a label-archive candidate count, not a training-row
count. Strict chronological training eligibility remains **zero**.

## Result-availability evidence pilot

A new standard-library probe, `scripts/wayback_result_availability_probe.py`,
queries Internet Archive CDX for captures of official match-result pages after
kickoff, fetches the archived HTML, and heuristically checks whether the page contains
both team names and the expected score. These are automated candidates only;
manual inspection is required to rule out navigation/footer false positives.
It records each returned CDX capture, archived URL, CDX digest, fetch outcome and SHA-256 of fetched content. It preserves nonmatching captures so the absence of a positive match can be audited.

The probe deliberately labels a verified capture time as an **upper bound**:
it proves that the result content was visible no later than that capture, not
when it was first published. No capture is not evidence that a result was
unavailable. The probe does not independently certify feature availability.
It requires a curated CSV manifest of official result-page URLs and expected
scores; it has been run against a one-match official LALIGA manifest; the first run returned one archived capture but did not verify the expected teams and score. No historical
training eligibility is claimed from this pilot.

Next gates:
1. Build a small, manually verified official-page manifest spanning several
   leagues and seasons; verify each URL, fixture identity and score independently.
2. Run the Wayback probe and manually inspect a sample of captured pages.
3. Measure evidence yield by competition/season and reject pages with ambiguous
   fixture identity or score extraction.
4. Keep exact-publication time and feature-availability time separate. Only
   introduce conservative, defensible cutoff rules after a documented policy
   review and chronological tests.

## First official-page archive pilot — completed 2026-12-21

A one-match pilot manifest is now committed at
`data/availability_evidence/wayback_pilot_manifest.csv`. It uses the official
LALIGA match page for FC Barcelona 4–3 Real Madrid, 11 May 2025, with the
published 14:15 CEST kickoff converted to 12:15 UTC. This page is a controlled
test case, not a representative sample of leagues or seasons.

Remote workflow:
- `.github/workflows/wayback-result-availability-pilot.yml`
- Runs the probe unit tests, queries Internet Archive CDX, fetches candidate
  archived official-page HTML, and preserves the JSON audit report.
- Run ID: `50767951743` (completed successfully); artifact ID `17424140431`.
- The one-match probe returned one CDX capture. The archived HTML did not contain the expected Barcelona 4–3 Real Madrid evidence under the current text-extraction heuristic. This is **no verified evidence**, not evidence that the result was unavailable.

A positive result will be only a candidate for manual review. It will not
automatically establish exact publication time, feature availability, or
training eligibility. The manifest should be expanded only after the captured
page's fixture identity, final score, capture timestamp and page content are
manually checked.


## Pilot interpretation and probe hardening — 2026-12-21

The first run completed successfully at the workflow level (unit tests and network
probe both exited successfully), but the evidence outcome was negative:
- Manifest rows: 1.
- CDX captures returned: 1.
- Archived pages verifying both expected teams and the 4–3 score: 0.
- Strict training-eligible rows: 0.

The captured artifact contains no verified score evidence. It does not include
the archived page body because the current pilot stores hashes and metadata
only. The CDX capture timestamp and digest must be inspected through a separately
retrieved Wayback snapshot before any manual evidence classification. A zero
match is not evidence of non-availability; the official page may render its
score dynamically, the snapshot may omit the relevant content, or the
text-matching heuristic may be too narrow.

The probe has been hardened in parser version 1.1.0:
- Rejects kickoff timestamps without an explicit timezone.
- Preserves metadata for every returned CDX capture, including fetch errors,
  non-matches, archived URL, capture timestamp, digest, byte length and
  content SHA-256.
- Examines all returned captures and identifies the earliest matching capture
  rather than stopping after the first match.
- Reports returned, examined and matching capture counts separately.
- Retains strict training eligibility at zero.

Regression tests now cover timezone enforcement, entity/case normalization,
nonmatching capture preservation, multiple captures and earliest-match
selection. The pilot workflow must be rerun against this parser version before
its output is used for any further inference.

The next data work is not to train a model. It is to build a manually grounded,
multi-competition manifest and determine whether archived official pages
contain reliably parseable result evidence. A separate point-in-time feature
availability archive is still required.


## Typed availability-evidence contract — 2026-12-21

Added `src/omegaplus_engine/data/availability_evidence.py` and
`tests/test_availability_evidence.py`. The contract records one evidence
assertion against either a match result or a frozen feature snapshot. It keeps
four evidence classes distinct:

- `EXPLICIT_PUBLISHED_AT`: source-attributed publication timestamp.
- `ARCHIVE_CAPTURE_UPPER_BOUND`: the expected content was observed in an
  archived capture; it was available no later than that capture.
- `PROVIDER_PROCESSED_AT_ONLY`: provider processing time, not publication time
  and never sufficient for historical availability.
- `UNKNOWN`: no defensible availability timestamp.

Each record requires source identity/HTTPS URL, retrieval timestamp, parser
version and content SHA-256. Archived evidence also requires a capture time.
Verified records require human reviewer identity and review timestamp.
Feature-snapshot evidence additionally requires the frozen feature snapshot
SHA-256. All timestamps are timezone-aware and normalized to UTC.

The `is_usable_by(cutoff)` policy returns true only for human-verified
explicit-publication or archive-capture evidence whose supported timestamp is
at or before the forecast cutoff. It intentionally returns false for provider
processing timestamps, unknown evidence, pending reviews, and rejected
evidence. This is an evidence contract, not a populated historical ledger:
no new match has been made training-eligible by adding this code.

The human review timestamp must be at or after retrieval. The evidence content
timestamp may predate retrieval, as expected for archived historical content.


## Point-in-time feature-dataset gate — 2026-12-21

The availability evidence contract is now connected to
`build_v2_feature_dataset` in strict mode. When both an evidence map and an
explicit timezone-aware training cutoff are supplied:

1. A target training example is included only if its own final-result evidence
   is human-verified and demonstrably available by the training cutoff.
2. A historical match is included in a target's pre-match form history only if
   its result evidence is human-verified and demonstrably available by that
   target's kickoff.
3. Provider processing timestamps, unknown evidence, pending/rejected review,
   missing evidence and post-cutoff captures are excluded.
4. The dataset reports target rows excluded for missing/late evidence and
   history observations excluded for missing/late evidence.
5. The existing non-strict builder remains available for exploratory feature
   work; it must not be mistaken for a strict chronological training dataset.

Regression tests cover a result captured after one target kickoff but before
a later target kickoff, target-label evidence after the training cutoff,
missing paired strict-mode inputs, and timezone-naive cutoffs. The full Python
CI passed on the commit containing this integration (run 50771712116,
commit `bae0600970089249c58807ec3d5f6e780f101777`).

This is a policy-enforcement improvement, not a new source of historical
availability evidence. No real match has yet been manually reviewed and
entered into the typed evidence ledger. The Football Charts archive therefore
still yields **zero verified strict training rows**.


## Multi-match pilot expansion — 2026-12-21

The manifest was expanded to four fixtures: the original LALIGA match plus
three Premier League matches from 2024/25. Fixture identity, final score and
kickoff were checked against official Premier League match-centre/report
pages before adding the rows. The first four-row run (workflow 50771963659,
artifact 17424849724) completed successfully:
- Manifest rows: 4.
- CDX captures returned/examined: 1.
- Captures verifying expected teams and score: 0.
- Three Premier League match-centre URLs had no CDX captures; the LALIGA
  capture did not contain the expected team/score text.
- Strict training eligibility remained zero.

The next pilot revision replaces the three Premier League match-centre URLs
with their official Premier League match-report articles, which explicitly
contain the final score and team identities. This tests whether report pages
have better archive coverage than the match-centre URLs. It remains a
coverage experiment, not a claim that publication timestamps are available.


## Point-in-time evidence contract hardening — 2026-12-21

The typed `AvailabilityEvidence` contract now has a strict human-review rule:
a verified result assertion must retain the observed home team, away team and
score, in addition to its source URL, capture/publication semantics, retrieval
time, content SHA-256, parser version and reviewer metadata. This prevents a
review flag from being applied to a content hash with no recorded fixture-level
identity check.

Evidence records now serialize and deserialize with an exact field contract
and timezone-aware ISO-8601 timestamps. Round-trip tests verify that the
evidence class and availability-bound semantics survive persistence. A
deserialized naive timestamp is rejected. Feature-snapshot evidence continues
to require a feature snapshot SHA-256.

Point-in-time feature-dataset tests now use explicit observed fixture identity
and score values in their verified evidence fixtures. The feature builder's
existing rule remains unchanged: a result used as historical form must have
reviewed evidence proving it was available no later than the target kickoff;
the target label itself must have evidence by the training cutoff. A provider
processing timestamp alone remains insufficient.

This is a data-contract and test improvement, not a claim that historical
evidence has been acquired. The live pilot's negative result remains
inconclusive, and strict chronological training eligibility remains zero.


## Network resilience correction — 2026-12-21

A subsequent rerun of the hardened Wayback probe passed its unit tests but the
live CDX request timed out. The workflow therefore failed during the external
network step and did not produce an audit artifact. This is an infrastructure
failure, not a negative result-availability finding.

Parser version 1.2.0 now retries transient HTTP/network failures with bounded
backoff and records CDX query failures at the individual manifest-row level.
A temporary archive outage will therefore produce a durable JSON audit report
with `cdx_query_error`, rather than aborting before the artifact can be
preserved. HTTP client/server transient statuses are retried; non-retryable
HTTP errors remain explicit. Tests cover graceful outage reporting and invalid
retry configuration.

The workflow is expected to rerun from the updated probe. A completed
workflow with a recorded CDX query error is classified as **inconclusive
infrastructure evidence**, not zero capture coverage and not proof of
non-availability.


## Expanded four-match archive sample — 2026-12-21

The manifest now covers four senior top-flight fixtures: one LALIGA match and
three Premier League matches from the 2024–25 season. The completed parser
1.2.0 run (GitHub Actions run `50772623609`, artifact
`17425516158`) returned:

| Sample | CDX captures | Automated content matches | Interpretation |
|---|---:|---:|---|
| Barcelona 4–3 Real Madrid | 1 | 0 | Capture fetched; heuristic did not verify expected result. |
| Bournemouth 0–2 Liverpool | 0 | 0 | No capture returned for the supplied official report URL. |
| Brighton 1–1 Arsenal | 5 | 4 | Candidate captures contain both expected teams and score. |
| Man City 2–1 Brentford | 1 | 1 | Candidate capture contains both expected teams and score. |
 
Overall: 7 captures returned and fetched, 5 automated positive page matches,
2 fixtures with no positive match, no CDX query errors and no archived-page
fetch errors. The positive matches are **automated review candidates**, not
human-verified evidence records. The capture timestamps are 12 July 2025 for
the Brighton page and 23 July 2025 for the Man City page; both are months after
their matches. These captures can only prove the result content was present no
later than those capture instants. They cannot establish when it was first
published and cannot be used as pre-match history for earlier fixtures.

The official Premier League current match/report pages were independently
cross-checked for fixture identity, kickoff and score:
- Bournemouth 0–2 Liverpool, 1 February 2025, 15:00 UTC.
- Brighton & Hove Albion 1–1 Arsenal, 4 January 2025, 17:30 UTC.
- Manchester City 2–1 Brentford, 14 September 2024, 13:00 UTC.

The source URLs in the manifest for these three Premier League fixtures are
official league report pages. The Wayback artifact retains the returned CDX
digest, capture timestamp, snapshot URL, content byte count and SHA-256 for
each fetched capture. The archived bodies themselves were not retained in
this artifact; therefore manual content inspection is still outstanding.
No `AvailabilityEvidence(review_status="verified")` rows have been created
from this automated pilot.

**Conclusion:** archive coverage is uneven, but two of four cases yielded
potential result-bearing captures. Continue with a broader, carefully curated
sample only after adding manual archived-page review and preserving enough
source content for an auditable reviewer to confirm fixture identity and
score. Strict chronological training eligibility remains zero.


## Local-context parser and official URL coverage check — 2026-12-21

The archived-page matcher is now parser 1.3.0. It strips script/style blocks,
then requires the expected home team, away team and score to occur within a
single bounded text window. It records a short context snippet with each
candidate so a reviewer can inspect why the heuristic matched, without
preserving full third-party page bodies. Regression tests reject pages where
the names and score are scattered far apart.

A separate test-driven hardening pass added bounded retries for transient
network errors, per-row CDX query error recording, explicit validation of
point-in-time evidence mappings, and a parseable full-time-score requirement
for human-verified result evidence.

The official Premier League match-centre URLs were checked as an alternative
to the official match-report URLs. The match-centre URLs returned no CDX
captures in the pilot window, so the manifest was restored to the official
report URLs that had previously yielded archived captures. This is a measured
coverage choice, not a claim that report URLs are intrinsically better sources.

The new parser 1.3.0 run against the restored report-URL manifest is in progress
at time of this update. Its outcome supersedes the broad parser 1.2.0 heuristic
counts for any subsequent evidence decision. The older parser 1.2.0 output is
retained only as exploratory coverage information. No automated match has
been upgraded to human-verified evidence, and strict training eligibility
remains zero.


## Four-fixture pilot result and manual-review queue — 2026-12-21

The latest completed four-fixture pilot used parser version 1.3.0
(workflow run `50773288158`, artifact `17425512504`). The run passed its
workflow steps, including tests and network retrieval. The preserved JSON
report records:

| Fixture | CDX captures | Context matches | Earliest verified capture |
|---|---:|---:|---|
| FC Barcelona–Real Madrid, 4–3 | 1 | 0 | None |
| AFC Bournemouth–Liverpool, 0–2 | 0 | 0 | None |
| Brighton & Hove Albion–Arsenal, 1–1 | 5 | 4 | 2025-07-12 23:24:50 UTC |
| Manchester City–Brentford, 2–1 | 1 | 1 | 2025-07-23 08:39:26 UTC |

Total: 7 captures returned and examined, 2 fixtures with at least one
automated context match, zero CDX query errors and zero fetch errors. The
positive pages were captured months after their matches. They can only be
candidate upper-bound evidence for a later forecast cutoff; they do not
support forecasts made before those captures. The Barcelona page was captured
but did not expose the expected score in the extracted visible text. The
Bournemouth URL had no returned CDX capture. Neither outcome proves the score
was unavailable at the time.

The two positive snippets are promising but remain **pending manual review**.
The machine parser cannot sign off its own fixture identity or certify that
the archived page was an authoritative result record. No row has been promoted
to `review_status=verified`, and strict training eligibility remains zero.

Parser version 1.4.0 adds `availability_evidence_review_queue.csv` to the
workflow artifact. It emits the earliest automated candidate for each fixture
with the archived URL, capture timestamp, CDX digest, page-content SHA-256,
short result context and explicit `pending` status. Fixtures with no positive
match receive `no_candidate`; this is not a negative availability assertion.
The full JSON retains all capture-level metadata. The queue intentionally
leaves reviewer identity and review time blank; a human must inspect the
archived page before a typed evidence record can be marked verified.

Next: rerun the pilot on parser 1.4.0, inspect both positive archived pages
and independently verify the exact fixture identity, score and page context.
Only after a reviewer has completed that step may those records be added to
the typed evidence ledger. Expand the sample across competitions only after
the manual-review process proves reliable.


## Seven-row official-page coverage expansion — 2026-12-21

The manifest now adds three independently grounded URL/fixture checks:
- Brighton & Hove Albion–Arsenal, 1–1, official Premier League match-centre URL, alongside the existing Premier League match-report URL. This deliberately compares archive coverage of two official page types for the same fixture.
- Real Madrid–Celta, 3–2, official LALIGA match-centre page (4 May 2025, 12:00 UTC as displayed on the English match page).
- Real Madrid–CD Leganés, 3–2, official LALIGA match-centre page (29 March 2025, 20:00 UTC as displayed on the English match page).

The current manifest has seven URL rows across the Premier League and LALIGA. The official page content independently identifies the teams, final score and match date/time. The new URLs are being tested for Wayback capture coverage; no capture result is assumed until the workflow finishes. The manifest is a source-coverage experiment, not a training dataset. Repeated fixture identity across two official URLs is intentional and must be deduplicated at fixture level when calculating evidence coverage.


## Competition coverage and market-label profile — 2026-12-21

A reproducible standard-library profiler, `scripts/profile_football_charts_archive.py`,
now generates country- and competition-level coverage, kickoff coverage,
score-validity, season/date ranges, half-time completeness and descriptive
Over 2.5 label rates. The archive acquisition workflow runs this profiler and
preserves `football_charts_coverage_profile.json` alongside the original CSV
and checksum/quality report.

Independent local inspection of the acquired 2026.10 artifact produced these
summary figures:
- 76,991 matches across 92 competitions and 42 countries.
- 76,986 timezone-aware kickoff values (99.9935%).
- All 76,991 rows pass the full-time score/goal-total consistency check used
  for the profile.
- 39,156 matches have at least three total goals; descriptive overall Over 2.5
  base rate: 50.8579%.
- The three African country entries in this archive are Algeria (720 matches),
  Egypt (781) and Morocco (728). No Nigeria NPFL competition appears in this
  release.

This reveals important coverage constraints: the source is broad but not
uniform. It includes many lower divisions and youth/reserve competitions as
well as major first divisions. Competition inclusion must therefore be
filtered by an explicit competition registry before model fitting. The global
Over 2.5 rate is only a historical label prevalence reference; it is not a
forecast, calibration result, edge estimate or evidence of profitability.

The profiler's output is descriptive and explicitly preserves strict
training eligibility at zero. Its unit tests cover required-column validation,
coverage aggregation and Over 2.5 prevalence arithmetic. The archive workflow
has been updated to execute it and include the JSON profile in the retained
artifact; the updated workflow run must pass before this integration is
considered verified.


## Parser 1.4.0 expanded pilot — completed 2026-12-21

Workflow `50778398722` completed successfully on the six-unique-fixture,
seven-URL manifest. Artifact `17427677929` contains the JSON audit and CSV
manual-review queue. Results:
- 10 Wayback captures returned and examined.
- 3 pages contained a bounded local text context matching the expected teams
  and score.
- 0 CDX query errors.
- 3 archived-page fetch errors (timeouts during later captures); these are
  infrastructure gaps, not negative evidence.
- 4 URL rows had no positive candidate; absence is not proof of non-availability.
- Strict training-eligible rows: **0**.

The three pending candidates are:
- Brighton & Hove Albion–Arsenal, 1–1: Premier League report page; earliest
  matching capture 2025-07-12 23:24:50 UTC.
- Manchester City–Brentford, 2–1: Premier League report page; matching capture
  2025-07-23 08:39:26 UTC.
- Real Madrid–Celta, 3–2: official LALIGA match page; matching capture
  2026-02-07 13:26:41 UTC.

The alternate Brighton Premier League match-centre URL returned no captures,
while the report URL returned five. The LALIGA Real Madrid–Leganés page returned
two captures but no positive text match. This suggests page-type and archive
coverage vary materially even within the same competition. The automated
context snippets are useful review aids, not a substitute for inspecting the
archived page. All three rows remain `pending`; reviewer identity and review
time are blank. No evidence record was promoted to verified.

The CSV review queue contains one earliest candidate per URL row, with source
URL, archived snapshot URL, capture time, CDX digest, content SHA-256, byte
count, parser version and bounded context. The full JSON preserves every
capture and its fetch outcome. This makes the sample reproducible and keeps
network failures distinct from no-capture and no-match outcomes.

## Coverage profiler verification — completed 2026-12-21

The updated archive workflow completed successfully as run `50779008650`,
artifact `17427513379`. The artifact includes the original 76,991-row CSV,
the checksum/quality audit and a syntactically valid
`football_charts_coverage_profile.json`. The profile confirms:
- 76,991 score-consistent rows; 76,986 timezone-aware kickoff timestamps.
- 39,156 Over 2.5 labels (50.8579% descriptive base rate).
- 92 competitions across 42 countries.
- 76,906 valid half-time scores and 76,849 complete goal-timing rows under
  the profiler's explicit completeness rule.
- Only Algeria, Egypt and Morocco appear among the African country entries;
  no Nigeria NPFL competition is present.

The profile is descriptive coverage intelligence, not a trained model,
prediction, probability calibration or value signal. It also demonstrates
why a competition allowlist is required: high row counts include lower-tier
and youth competitions, not just major senior first divisions. Strict
point-in-time training eligibility remains **zero**.


## Competition coverage profile — 2026-12-21

The pinned archive now has a repeatable competition-level profile, generated as
part of the acquisition workflow and preserved alongside the CSV and integrity
report. The initial profile of the 76,991-row release reported:

- 92 competition codes across 42 countries.
- 76,986 timezone-aware kickoff timestamps (99.9935%).
- 76,991 internally consistent full-time score labels in the profile audit.
- 39,156 Over 2.5 outcomes, a raw descriptive rate of 50.8579%.
- 76,906 valid half-time scores and 76,849 complete goal-time sequences.

These are archive-wide descriptive counts, not forecast performance or model
evidence. The Over 2.5 rate is a mixed-competition aggregate and must not be
used as a calibrated prior for any specific league without season-aware
validation. The first competition breakdown shows the archive has 1,140
Premier League matches over three seasons, but the release contains no Nigeria
competition. Egypt (781 rows), Morocco (728) and Algeria (720) are present,
which gives partial North African coverage but not NPFL coverage.

A data-quality correction now quarantines **all rows** for any duplicated
fixture key from competition profiles, rather than keeping an arbitrary first
copy. This matters because the validator identified two duplicated fixture
keys (one conflicting score key). The updated profile reports raw source rows,
duplicate keys quarantined and rows excluded separately. Rows missing a
complete fixture key remain in descriptive coverage but are explicitly counted;
they cannot be safely deduplicated by that key. The profile still reports
strict point-in-time training eligibility as zero.


### Duplicate-quarantined profile rerun

The first duplicate-aware profile run completed successfully in workflow
`50779890475` (artifact `17428067929`). It quarantined both duplicated
fixture keys in full: 4 rows removed from descriptive rates, leaving 76,987
profile rows from 76,991 source rows. The remaining 76,987 rows contain
76,982 valid timezone-aware kickoffs; five rows lack a complete fixture key
and remain unkeyed, not deduplicated. The clean descriptive Over 2.5 rate is
39,155 / 76,987 = 50.8592%. All 76,987 retained full-time score labels pass
the profile's internal score consistency checks. This still does not imply
independent label verification or point-in-time eligibility.

Python CI passed 689 tests on the corrected test/schema commit
`c980f25d2bc809d33b5c423ea7249b319e9be837`. The acquisition/profile workflow
also passed on the duplicate-quarantine implementation. A preceding test
failure exposed an incomplete test fixture (team identity columns were
missing); the test fixture was corrected and the full suite passed. No
production code defect remains from that test failure.


## Nigeria / NPFL source discovery — 2026-12-21

A targeted source search identified four leads, none yet cleared for ingestion:

1. **GOAL API** advertises 2,423 NPFL fixtures/results across 2019–2027, including 2,107 finished matches, and a free tier requiring an API key. This is the strongest near-term coverage candidate. However, the public coverage page does not establish historical first-publication timestamps, the full free-tier field limits, or whether the licence permits retaining the response archive and using it to train a predictive product. Do not create an account, request credentials, or ingest until the terms and data-retention rights are reviewed.
2. **FootyStats NPFL** lists seasons from 2014/15 through 2026/27 and CSV/API data. The page marks the NPFL downloads as Premium, so it is not a free source acquisition. No subscription or paid API call is authorized.
3. **obalimwe/NPFL-ETL** is a public GitHub repository containing 2024/25 NPFL CSV files and notebooks. Its README describes a manually assembled dataset from web sources, but the repository has no visible licence file. Public visibility is not a reuse licence; exclude it from ingestion pending explicit rights clarification and provenance review.
4. **Made In Africa Sport (MIAS)** publicly describes a proprietary database of more than 8,000 historical NPFL matches. This may be a valuable future source, but no open download or reusable data licence is established. Treat as a permission/licensing lead only; do not scrape or acquire.

The current Football Charts archive therefore remains unsuitable as the Nigeria/NPFL historical source. The NPFL gap is recorded explicitly rather than filled with unlicensed or unverifiable data. No paid service or new account has been activated.


## Point-in-time gate boundary correction — 2026-12-21

A further code review found an exact-boundary defect in the strict feature builder:
result evidence whose availability bound equalled the match kickoff was
previously accepted. A final score cannot be treated as observed at the exact
kickoff instant. Both target-label and historical-feature checks now require
the evidence bound to be **strictly later than kickoff**. A regression test
covers the exact-equality case.

This is a conservative boundary rule; it does not claim actual kickoff and
scheduled kickoff are identical in every historical source. Rows with
uncertain kickoff semantics remain subject to source-specific review.

### Expanded archive pilot interpretation

The expanded seven-URL sample produced 10 archived captures and three automated
text-match candidates. None has been promoted to verified evidence. The
candidate capture dates are months after their respective matches:
- Brighton–Arsenal (4 January 2025): first matching observed capture 12 July 2025.
- Manchester City–Brentford (14 September 2024): observed capture 23 July 2025.
- Real Madrid–Celta (4 May 2025): observed capture 7 February 2026.

These observations are too late to reconstruct result availability for the
large intervening periods. They may only support historical feature use for
forecast cutoffs at or after the respective capture timestamps, after manual
verification. They cannot be backdated to matchday or treated as publication
times. Three additional archive fetches timed out; those remain unknown rather
than negative evidence. The other URL rows yielded no positive match; absence
of a capture is not proof that a result was unavailable.

The pilot's three candidates are therefore a limited evidence-yield signal,
not a representative estimate of archive coverage. Continue with a stratified
sample across competitions/seasons and prioritize sources exposing attributable
publication timestamps or archives with captures close to match completion.


## CDX capture-limit transparency — 2026-12-21

The probe now reports the configured 100-capture CDX limit per manifest row and flags any row that returns exactly 100 captures as potentially truncated. Aggregate reports expose the number of rows at that limit and explicitly state that such capture lists are not exhaustive. This is a conservative completeness warning, not pagination: rows below the limit are not automatically guaranteed exhaustive, and rows at the limit require a follow-up retrieval strategy before negative coverage conclusions. A regression test exercises the limit flag. Parser version is now 1.5.0. This change does not alter evidence semantics or strict training eligibility, which remains zero.


## CDX resume-key pagination — 2026-12-21

The Wayback probe now retrieves captures in 100-row pages using the CDX server's `showResumeKey=true` / `resumeKey=` mechanism. The requested field list includes `urlkey`, which the CDX documentation identifies as important for correct resume-key behavior. The probe follows opaque resume keys, rejects repeated keys to avoid an infinite loop, and stops after a configurable 100-page safety cap. Per-match audit records now include pages fetched, page size, whether resume-key pagination was used, and whether the safety cap was reached. Reaching the cap is explicitly reported as potentially incomplete rather than treated as exhaustive.

Regression tests cover multi-page continuation and safety-cap reporting. This improves capture-index completeness but does not change the evidence interpretation: archive capture time remains only an upper bound on public availability, and strict historical training eligibility remains zero. The official CDX server documentation describes resume-key pagination and the requirement to request a resumption key when a query exceeds its limit: https://github.com/internetarchive/wayback/blob/master/wayback-cdx-server/README.md


## CDX pagination and bounded retrieval — 2026-12-21

The Wayback probe now uses Internet Archive CDX resume-key pagination instead
of silently stopping after one 100-capture response. Requests include the
`urlkey` field, a 100-row page size and `showResumeKey=true`.
The opaque resume key is passed to the next request until the service returns
no continuation key or the configured 100-page safety cap is reached.

The audit report records, per manifest row, the number of CDX pages fetched,
page size, whether a resume key was used and whether the safety cap was
reached. The aggregate report counts rows that hit the cap. A cap-hit row is
explicitly potentially incomplete; it must not be represented as exhaustive.
Repeated resume keys raise an error rather than allowing an infinite request
loop. Malformed response headers are rejected, while a valid empty response
is represented as zero pages and zero captures.

Regression coverage now includes two-page continuation, the safety cap,
repeated resume keys, malformed JSON response shape and empty-result
semantics. The existing capture timestamp interpretation is unchanged:
pagination increases retrieval coverage but does not establish first
publication time or make any match training-eligible.

The next required verification is the live GitHub Actions run on the current
branch head. Until that run completes, the latest pagination edge-case tests
are committed but not yet confirmed green.


## CDX malformed-response hardening — 2026-12-21

Parser version 1.6.1 validates the decoded JSON container type before checking for an empty result. This prevents JSON `null`, `false`, numeric zero and an empty string from being misclassified as a legitimate zero-capture CDX response. Only an actual empty JSON list represents an empty result page. Regression tests cover all four falsy non-list values. This is parser-integrity hardening only; it does not change archive evidence semantics or strict training eligibility (still zero).


## Bounded Wayback retrieval retry tests — 2026-12-21

The archive probe's HTTP retrieval retry policy is now regression-tested:
transient URL failures are retried with bounded exponential backoff, permanent
HTTP 4xx responses such as 404 are not retried, and invalid retry counts are
rejected before network access. This protects the evidence audit from turning
transient retrieval failures into apparent negative results. Fetch failures
remain explicitly unknown; they are not evidence that a result page lacked
the score. These tests do not alter the point-in-time evidence gate.


## Archive response-size and CDX schema hardening — 2026-12-21

Parser version 1.7.0 includes this hardening. The Wayback retrieval helper now reads at most 20 MiB plus one sentinel byte
per response and rejects oversized bodies instead of buffering unbounded
archive responses. The byte ceiling is configurable for tests and callers;
invalid limits are rejected before network access. Retry handling remains
bounded and does not retry permanent HTTP errors.

CDX parsing now requires the documented capture columns, unique non-empty
string header names, string-valued capture rows, 14-digit capture timestamps,
and a non-empty original URL. Malformed response structures fail explicitly
instead of being partially accepted as capture evidence. Tests cover oversized
responses, invalid size limits, missing columns, non-string fields and invalid
timestamps. These are retrieval-integrity safeguards only; they do not change
the meaning of archive timestamps or strict training eligibility.


## Evidence manifest preflight validation — parser 1.8.0

The Wayback probe now validates the entire CSV manifest before making any
archive requests. It requires the complete unique header, at least one data
row, non-empty required fields, unique match IDs, timezone-aware kickoff
timestamps, syntactically valid full-time scores, and absolute HTTPS result
URLs without embedded credentials. Invalid or duplicate rows fail before
network access, preventing a partially executed audit from silently omitting
bad manifest entries. Delay values must be finite and non-negative.

The review-queue export explicitly selects the earliest matching capture by
capture timestamp. Automated candidates remain pending; missing candidates
remain no_candidate. Neither state constitutes human verification or training
eligibility. Regression tests cover malformed headers, duplicate IDs, invalid
scores, insecure URLs, timezone omissions, empty manifests and invalid delay
values.


## Human review compilation gate — 2026-12-21

The generated review queue now records the collector retrieval timestamp.
`scripts/compile_availability_review_queue.py` converts only explicitly
human-verified rows into the typed `AvailabilityEvidence` schema. Pending and
no-candidate rows are excluded; rejected rows are counted but never compiled.
Verified rows must include reviewer identity, review timestamp and review note,
match the archive capture timestamp, reference a Wayback snapshot, retain a
CDX digest and result context, and pass the typed evidence model's timestamp,
URL, fixture and SHA-256 validation. The compiler preserves the distinction
between a verified archive capture and exact first publication; it always
reports zero strict training-eligible rows. Tests cover accepted evidence,
review metadata, duplicate identities, invalid status, timestamp mismatch,
invalid hashes and impossible retrieval chronology.


## Stratified official-page pilot expansion — 2026-12-21

The curated manifest has been expanded from seven to nine fixtures with two
additional official match-centre pages:

- Serie A: Juventus 1–0 Inter, 16 February 2025, official Inter match centre
  reports 20:45 local CET; stored kickoff is 19:45 UTC.
  https://www.inter.it/en/match_center/5272
- LALIGA: Atlético de Madrid 2–4 FC Barcelona, 16 March 2025, official
  LALIGA page reports 20:00 local CET; stored kickoff is 19:00 UTC.
  https://www.laliga.com/en-GB/match/temporada-2024-2025-laliga-ea-sports-atletico-de-madrid-fc-barcelona-28

These rows add another domestic top-flight competition and another LALIGA
match-centre format. The source pages establish fixture identity, final score,
and displayed local kickoff; UTC conversions account for the applicable CET
offset on both dates. Archive capture yield for the expanded manifest is not
yet known and will be measured by the next pilot run. These fixtures are not
training-eligible merely because their official pages are verified today.


The review compiler also binds the human-approved record to its underlying
archive evidence: it rejects snapshot URLs that do not match the official
source URL and capture token, captures predating kickoff, invalid or nonpositive
content lengths, and official URLs containing credentials. This prevents a
reviewed CSV row from changing its source or archive object while retaining a
previously generated evidence hash.


## Expanded nine-fixture Wayback pilot results — 2026-12-21

The nine-row cross-league manifest completed its archive probe successfully
(run `50872142830`, artifact `17467079030`, parser 1.8.0). Results:

- 9 manifest fixtures; 13 CDX captures returned and examined.
- 4 fixture rows had at least one archived page matching both expected teams
  and score; 5 rows had no verified candidate.
- 0 CDX query errors; 2 archived-page fetch errors (connection refused).
- 0 rows reached the CDX pagination safety cap.
- Strict training-eligible rows: 0.

The two added fixtures had no verified result evidence in this sample:
Juventus–Inter returned no captures; Atlético–Barcelona returned three captures,
but none passed the current visible-text matching heuristic, and two fetches
failed transiently. The four matching fixtures remain pending human review.
This is a curated nine-match pilot, not a representative estimate of Wayback
coverage or publication-time completeness. The 2 fetch errors remain unknown,
not negative evidence.


## Parser false-positive hardening — 2026-12-21

The Wayback result-page matcher is now parser version **1.9.0**. Team names
must occur as whole tokens, preventing a requested senior-team name from
matching a longer name such as a women's or reserve-side label. Scores must
also be complete numeric tokens, preventing a target such as 2–1 from matching
inside 12–1 or 2–10. These checks reduce false-positive candidate generation;
they do not establish fixture identity by themselves, and human review remains
mandatory. Regression tests cover both false-positive classes and punctuation
around valid team/score tokens. Strict training eligibility remains zero.


## Senior-team identity guard — 2026-12-21

Parser version **1.10.0** adds explicit squad-qualifier exclusion after
whole-token matching. A team token followed by common qualifiers such as
Women, U17/U18/U19/U21/U23, Reserves, Academy, Youth, II or B no longer
qualifies as the requested senior side. Word boundaries alone cannot make
this distinction: "Arsenal" is a whole word in "Arsenal Women", but the
fixture identity is different. Tests cover qualifiers on either side of a
score. This remains a conservative text heuristic; manual review is still
required and strict training eligibility remains zero.


## Parser 1.9.0 archive probe outcome — 2026-12-21

The completed nine-fixture run (50873388852, artifact 17469975951) returned 13 CDX captures and examined all 13. Seven archived pages matched the requested team tokens and score, across four fixture rows: Brighton–Arsenal (4 matching captures), Manchester City–Brentford (1), Real Madrid–Celta (1), and Real Madrid–Leganés (1). Two Atlético–Barcelona archive fetches failed; these remain unknown, not negative evidence. The other five fixture rows had no verified candidate. There were no CDX query errors and no pagination-cap hits. All four candidates remain pending human review. The capture timestamps are months after the matches and are only upper bounds, not result-publication timestamps. Strict training eligibility remains **zero**.

The parser 1.10.0 follow-up adds squad-qualifier exclusions because whole-word boundaries alone still accept a token such as Arsenal within Arsenal Women. This additional heuristic reduces senior/women's/reserve/youth fixture cross-matches but does not replace manual verification.


## Parser 1.10.0 archive probe outcome — 2026-12-21

The completed parser 1.10.0 run (50895476580, artifact 17477889124) examined
11 captures across the nine-fixture manifest. Six captures matched the expected
team names and full-time score across four fixture rows: Brighton–Arsenal
(three matches), Manchester City–Brentford (one), Real Madrid–Celta (one), and
Atlético–Barcelona (one). One Brighton–Arsenal capture fetch timed out; it
remains unknown. There were no CDX query errors or pagination-cap hits. Four
candidate rows remain pending manual review. Strict training eligibility is
still **zero**. The difference in capture counts from earlier runs reflects
archive index changes and probe timing; it is not evidence of reduced or
increased historical availability.

## Parser 1.11.0 structured-data extraction — 2026-12-22

The result-page matcher now also examines explicitly typed
`application/ld+json` and `application/json` script blocks, while continuing
to exclude executable scripts and styles. This addresses official match pages
whose event identity and score are present in structured page data rather than
ordinary rendered text. Regression tests cover a structured SportsEvent result
and verify that matching terms inside executable JavaScript do not qualify.
The completed nine-fixture probe (workflow 50964395889, artifact 17508840329)
returned and examined seven captures. Two fixture rows had verified candidates:
Brighton–Arsenal (three matching captures; two additional fetches timed out)
and Manchester City–Brentford (one matching capture). Three CDX queries timed
out, and four rows had no verified candidate. There were no pagination-cap
hits. The run did not produce additional matching fixture rows compared with
the prior parser 1.10.0 sample; structured extraction is a supported parsing
path, not evidence of a higher archive yield. Both candidate rows remain
pending human review. Structured-data matches remain automated candidates only
and require manual review; the change does not relax evidence semantics or the
strict training gate.


## Additional API source clearance — 2026-12-22

Two further documented APIs were assessed as possible historical or prospective
data inputs:

- **football-data.org v4** exposes match kickoff, status, score and
  `lastUpdated`. Its own example shows a match whose `lastUpdated` is months
  after kickoff. That field is a later resource-update timestamp, not proof of
  the first moment the result became available. It may support fixture/result
  cross-checking, but cannot independently establish historical point-in-time
  result availability. See
  https://docs.football-data.org/general/v4/match.html and
  https://www.football-data.org/documentation/api.
- **Football Soccer API** documents a free key with 50 requests/day and a
  latest-results endpoint that returns settled matches, plus a global
  `meta.data_as_of` freshness timestamp. Its archive rebuilds nightly; this is
  not a per-match first-publication timestamp. More importantly, its terms
  permit use in one's own apps but prohibit bulk database rebuilding and
  building a competing product. OMEGAPLUS ingestion is therefore not approved
  under the published terms without written permission. No account, key or
  data was acquired. See
  https://footballsoccerapi.com/documentation/results-latest,
  https://footballsoccerapi.com/documentation/historical-data,
  https://footballsoccerapi.com/documentation/rate-limits and
  https://footballsoccerapi.com/terms.

Neither source is promoted to strict historical training evidence. The
prospective capture design should instead record our own UTC request and
response timestamps, raw response bytes and SHA-256, provider identity,
request correlation ID, status/headers, parser version, fixture identity and
first-observed result state. The first successful observation proves only
that the result was available no later than our observation time; it must
remain an upper bound and must not be represented as the exact upstream
publication time.


## Prospective observation ledger hardening (2026-12-22)

The existing `ObservationLedger` is the persistence boundary for future point-in-time provider observations. It stores exact response bytes, SHA-256, UTC retrieval time, provider/source record identity, response status, an allowlist of non-secret response headers, and optional approval/rights-review provenance. Its SQLite table is append-only and supports point-in-time reads.

A security and validation pass tightened this boundary:
- Reject non-string/blank source names, record IDs and collector versions with explicit validation errors.
- Require a timezone-aware `datetime` for retrieval and kickoff fields rather than allowing incidental attribute/type errors.
- Require an absolute HTTPS endpoint with a hostname; reject embedded URL credentials, fragments and sensitive query parameters that could leak API keys or tokens.
- Require raw payloads to be bytes or strings (no implicit coercion), and validate HTTP status values as non-boolean integers in the valid range.
- Validate optional provider revision/result-state strings and authorization reference types.
- Validate the response-header container and ignore non-string header names; only explicitly allowlisted headers are retained.
- Make idempotent retries compare all persisted metadata, not only rights provenance, so a reused key with changed status, endpoint, headers or collector metadata is rejected rather than silently accepted.
- Validate batch containers and entries before opening the transaction; retain all-or-nothing rollback semantics.

The regression suite, `tests/test_observation_ledger.py`, now also covers query-string credential and fragment rejection, strict payload/status types, metadata drift on identical retries, invalid batch entries and idempotent batch replay. Python CI completed successfully on commit `6d23a73` (workflow 50987083182): **800 tests passed in 2.59 seconds**. The run includes the hardened ledger and expanded tests.

This ledger is a capture primitive, not a provider adapter or proof of source rights. It does not initiate network requests, infer first publication time, or promote provider processing timestamps into result availability evidence. A provider must still pass terms/licence review and explicit approval before a collector is enabled.



## Parser 1.11.0 and observation-ledger follow-up — 2026-12-22

The parser 1.11.0 live run confirms that archive availability remains sparse
and unstable across repeated probes. The two verified fixture rows are still
not training-eligible: their capture timestamps are months after kickoff and
only bound result visibility from above. The run's three CDX timeouts and two
page-fetch timeouts are unknown outcomes, not negative evidence. No archive
candidate was automatically promoted to verified evidence.

The observation-ledger hardening also closes a retry-integrity gap: previously,
an identical payload under the same unique key could be retried with changed
non-rights metadata and silently return the original row. The ledger now
compares collector version, endpoint, provider revision, result state, kickoff,
HTTP status, safe headers and authorization provenance before accepting an
idempotent retry. A mismatch raises an error. This preserves the invariant
that one idempotency key denotes one immutable observation record.

The new checks are still limited to persistence and input safety. They do not
establish a provider's data rights, make a provider trustworthy, fetch data,
or increase the strict historical training sample. The strict eligibility
count remains **zero**.



## Football API and GOAL API rights/schema screening — 2026-12-22

Two additional candidates were screened against their current public result
schemas and terms. Neither is enabled or ingested.

### footballapi.org

The documented results endpoint provides stable match IDs, UTC kickoff,
settled status, full-time/half-time scores, event and match statistics, and
historical results back to 2015/16 for the competitions in its collection.
The published result object does not expose a per-match first-published,
first-observed, or result-availability timestamp. The API's result settlement
as a match ends is a service description, not a timestamped evidence record.
The complimentary key is limited to the current Premier League season and 50
calls/day; broad historical coverage requires membership.

Its terms (last updated 21 October 2026) allow use in one's own work and apps,
but prohibit bulk redistribution, rebuilding its collection from bulk
downloads, and using the data to build a competing product. Given OMEGAPLUS's
prediction-engine scope and the absence of explicit written permission for
bulk model-training/retention, this source is **not cleared for ingestion**.
No account, key, membership or data was acquired.

References:
- https://footballapi.org/documentation/results
- https://footballapi.org/documentation
- https://footballapi.org/terms

### GOAL API

GOAL API advertises broad football coverage and a free plan, but its November
2026 terms state that it does not grant rights in underlying sports data,
that third-party league/federation/club rights may apply, and that use for
betting platforms may require additional rights-holder licences. It also
prohibits raw-data redistribution and products competing with the service.
These terms do not establish that OMEGAPLUS can retain provider data for
historical model training or use it in a betting-oriented prediction product.
It remains a **conditional candidate only**, requiring written confirmation
of model-training, retention and commercial prediction-product rights, plus
competition-specific rights clearance. No account, key, trial or paid access
was activated.

Reference: https://goal-api.com/terms

Neither candidate supplies a demonstrated first-publication timestamp in the
publicly documented results schema. Even if rights were later cleared, any
provider retrieval would establish our own first-observed upper bound only;
it would not backfill historical first-publication times.


## Provider rights enforcement at capture and persistence boundaries — 2026-12-22

A reviewed authorization contract is now available in
`provider_authorization.py`. It binds provider identity, approval and rights
review references, terms version, reviewer, effective time window, competition
scope, and explicit use purposes (collection, retention, model training,
product display, redistribution). Authorization checks fail closed for source,
competition, purpose, or time-window mismatches.

The ingestion response boundary now requires this rights authorization in
addition to the existing approved provider contract. It checks that the
provider identity and approval reference match and that collection is
authorized for the requested competition at the UTC retrieval time. A provider
contract marked approved without a matching rights authorization is no longer
sufficient to pass this boundary.

The observation ledger now exposes `append_authorized_observation`, which
independently checks both collection and retention permissions before
persistence, then records the approval reference, rights-review reference and
authorization validity bounds with the immutable observation. It deliberately
does not infer model-training permission from permission to collect or retain.

Regression tests cover missing authorization, mismatched approval references,
out-of-scope competition and purpose, missing retention permission, and
successful persistence with auditable authorization provenance.

**Integration boundary:** the existing low-level `append_observation` method
remains available for compatibility and controlled internal/test use. Existing
workers and adapters must be migrated to the authorized wrapper before this
can be claimed as a repository-wide enforcement guarantee. Provider contracts
and rights authorizations must also be populated from actual reviewed
documentation; synthetic test approvals are not real source clearance.

The strict historical training eligibility count remains **zero**. These
changes strengthen future collection controls but do not create retrospective
availability evidence or authorize any previously screened provider.

## Worker-level provider-rights enforcement update (2026-12-22)

The autonomous API-Football statistics backfill worker now requires an injected, human-reviewed `ProviderAuthorization` object before it can make a provider request. For each selected fixture it resolves the competition from the canonical match observation and checks both `collection` and `retention` scope against the exact provider identifier, competition and current UTC time. Retention is checked again after the response arrives and before persistence. Missing authorization returns `rights_authorization_required`; a scope mismatch fails closed and is quarantined for review. Unit tests use clearly synthetic authorizations only; these do not authorize production data use.

This is not yet repository-wide enforcement. The results backfill worker, one-shot ingestion/statistics CLIs, and other direct API-Football call paths still require equivalent rights gates. In particular, the results worker currently requests date-wide pages rather than competition-scoped pages, so a future authorization migration must first add competition-scoped provider requests or otherwise prove the entire response is within the approved scope. Do not treat the worker change as clearance to enable API-Football collection. No real provider authorization has been supplied, and strict historical training eligibility remains zero.

## Results backfill worker rights gate (2026-12-22)

The date-wide results backfill worker now refuses to call the provider unless it receives a reviewed `ProviderAuthorization` with an explicit provider-wide competition scope (`approved_competitions={"*"}`) and both collection and retention permissions. This broad scope is necessary because the current API-Football page endpoint cannot constrain a response to one competition. After retrieval, every fixture must contain a competition name and pass the retention authorization check before any fixture from that page is persisted. Narrow competition approvals are intentionally rejected before the provider request rather than treated as permission to retrieve a date-wide mixed-competition response.

The wildcard is an explicit reviewed scope, not an implicit default. It must only be used where the actual written permission covers all competitions returned by the endpoint. Synthetic test authorizations do not constitute real provider clearance. The results worker and statistics worker are now fail-closed, but the one-shot results, fixtures and statistics CLIs remain outstanding migration targets. Strict historical training eligibility remains zero.

## Shared ingestion-boundary authorization (2026-12-22)

Rights checks have now been moved below the one-shot CLI layer into the shared import functions used by direct callers:

- `import_completed_fixtures` requires a reviewed authorization, checks explicit provider-wide collection scope before the request, validates every returned fixture's competition, and checks retention scope for each completed result before any result is written.
- `import_fixture_observations` requires authorization, validates all returned fixture competitions and both collection/retention scopes before writing any fixture observations.
- `import_fixture_statistics` requires authorization plus an explicit fixture-to-competition mapping, validates collection/retention for the entire batch before provider calls, and rechecks retention after each response before persistence.
- The results, fixtures and statistics CLIs now require a local reviewed authorization JSON file for actual collection. Statistics CLI authorizes each selected fixture's recorded competition. Dry-run and empty-batch inspection remain non-collecting operations and do not require a rights file.
- A strict JSON loader rejects missing/extra fields, malformed timestamps, provider identity mismatches and invalid purpose/scope values. The loader validates record shape only; it cannot authenticate the referenced legal permission.

The shared boundaries now fail closed for the three identified one-shot import functions as well as the two autonomous backfill workers. This is still not a claim that every API-Football network call in the repository is licensed: direct low-level `ApiFootballClient` usage can still be called by code outside these guarded import paths, and production authorization records have not been supplied. Test records are synthetic only. A full call-site audit and CI run are still required. Strict historical training eligibility remains zero.

Autonomous worker entrypoints can load a reviewed JSON authorization record from `OMEGAPLUS_RESULTS_AUTHORIZATION_FILE` (results backfill) and `OMEGAPLUS_STATISTICS_AUTHORIZATION_FILE` (statistics backfill). Their expected source identities remain distinct (`api-football-results-backfill` and `api-football-statistics`). If the file is absent, the workers receive no authorization and remain fail-closed. A file reference must not be treated as permission unless it points to a genuine, reviewed approval covering the exact provider and use.

## Consolidated rights enforcement update (2026-12-22)

This section supersedes earlier statements in this document that described the one-shot CLIs as outstanding migration targets.

- One-shot results, fixture-observation and statistics import CLIs now require a local authorization JSON file for collection. The competition catalogue CLI also requires explicit provider-wide collection authorization.
- The shared import functions enforce rights independently of the CLI. Results and fixture imports validate the complete response before persistence; statistics import requires an explicit fixture-to-competition mapping and validates the full batch before requests.
- Both autonomous workers revalidate rights immediately before network I/O. The results worker requires explicit provider-wide scope because the endpoint returns mixed competitions. The statistics worker validates the selected fixture's competition.
- Scheduled market evidence capture has been migrated from its older CaptureAuthorization record to the shared ProviderAuthorization contract. Every captured observation now carries an explicit competition, and the ledger's new append_authorized_observations_batch checks collection and retention for every record before atomically persisting the batch with approval/review references and authorization validity bounds.
- Capture's previous direct call to the low-level unguarded batch append method has been removed. The legacy low-level ledger methods remain available to internal callers and tests; therefore this is not yet a repository-wide guarantee that all raw ledger writes are authorized.

The latest changes are still subject to full CI verification. The authorization loader checks file shape and scope only; it cannot prove that a referenced permission is authentic or legally sufficient. No genuine provider authorization has been supplied. Strict historical training eligibility remains zero.

Scheduled market-discovery training handoff now also requires the separate `model_training` purpose. A provider authorization limited to collection and retention can still support permitted evidence capture and market discovery, but its offers are not enqueued or dispatched for model training. The training gate is evaluated per source record using the competition attached to the captured observation; every offer in a discovered contract must be covered before that contract is eligible for training dispatch. This avoids treating data acquisition rights as implied training rights.
The non-scheduled `run_discovery_cycle` entrypoint now follows the same separation: it requires explicit provider-wide collection authorization before polling, checks each offer's competition for collection and retention, and enqueues only contracts whose every offer also has model-training permission. Offers without competition identity are rejected. Missing provider authorization prevents the adapter request. This closes the previously separate simple-discovery training path.

Statistics persistence provenance update (2026-12-22): API-Football statistics observations now persist the verified competition, approval reference, rights-review reference, and authorization validity window alongside each metric row. Existing SQLite databases receive nullable provenance columns through an additive migration; historical rows remain explicitly unverified rather than being retroactively attributed to a permission. Both the one-shot statistics importer and scheduled worker use the same API-Football provider identity and pass the authorization record into the persistence boundary. Authorization is checked at the actual fetch/retention time, not inferred from the match kickoff date.

Completed-results persistence now follows the same provenance rule: authorized API-Football imports and the scheduled results worker pass the shared ProviderAuthorization object into CanonicalMatchStore. Each new result observation stores its approval reference, rights-review reference and authorization validity window in the append-only row and fingerprint. Existing databases receive additive nullable columns; legacy observations remain unverified. The generic local store API remains usable for non-provider/internal observations, so authorization is enforced at the provider ingestion entry points rather than falsely declared mandatory for every possible store write.

Fixture metadata observations now carry the same approval and rights-review provenance as completed results and statistics. The API-Football fixture importer passes the shared authorization into CanonicalFixtureStore, which persists the validity window in each append-only observation. Existing fixture databases are migrated additively; pre-existing rows remain without authorization attribution. This closes the remaining API-Football fixture metadata persistence gap identified in the ingestion-path audit.

Statistics response persistence is now atomic per fixture across both teams. The importer and autonomous worker pass each fixture's normalized team records to a single transaction; if either team's data fails validation or authorization, the entire fixture snapshot rolls back rather than retaining a one-sided partial write. Empty provider responses remain valid no-statistics outcomes and are not sent to the non-empty batch writer. The worker also resolves competition rights from the latest canonical observation for that fixture, avoiding accidental use of an older competition label.

## Provider fetch-time consistency and clock monotonicity — 2026-12-22

The API-Football completed-results and fixture-metadata import boundaries now
read a timezone-aware UTC clock immediately before authorization and again
after the provider response. The second observation is the persisted retrieval
time and the authorization evaluation time. If the injected clock moves
backwards during the request, the import fails before persistence rather than
recording an observation earlier than its own authorization/start time.
Naive or non-datetime clock values are rejected.

The results backfill worker uses one page-level fetch timestamp for each
completed-result record and its collection/retention authorization checks.
The statistics worker likewise uses one post-response timestamp for the
statistics records, atomic two-team persistence authorization, and durable
fixture-state event. Lease renewals and worker completion timestamps remain
operational timestamps and are intentionally separate from provider fetch
time.

Regression coverage now asserts that results and statistics rows retain the
same timestamp used for their rights checks, and that a backwards API importer
clock leaves the canonical results store unchanged. These checks establish
internal timestamp consistency; they do not prove upstream publication time,
source licensing, or strict historical training eligibility. Strict
point-in-time historical training eligibility remains **zero**.

The one-shot per-fixture statistics importer has also been aligned with this
contract. Its caller can no longer override the persisted retrieval timestamp;
it records the post-response UTC clock reading and uses that same value for
retention authorization and statistics persistence. It rejects naive clock
values and backwards movement across authorization, request and response
observations. A regression test verifies a backwards fetch clock produces no
statistics writes. The CLI's authorization file remains a rights assertion
that requires genuine human review; synthetic test fixtures are not approval.

## Autonomous worker fetch-clock monotonicity — 2026-12-22

The results and statistics backfill workers now retain the exact UTC
authorization/request timestamp from immediately before provider I/O and compare
it with the post-response fetch timestamp. If the injected/system clock moves
backwards during the request, the worker rejects the response before parsing
or persistence. The regression tests simulate the clock moving backwards
inside the provider call and assert that neither the canonical results store
nor the statistics store receives observations.

This supplements the one-shot importer checks. It does not alter heartbeat
lease timestamps, which remain operational scheduling data rather than source
observation timestamps. The controls prove internal chronology only; they do
not establish when a provider first published a result or grant any provider
rights. Strict historical training eligibility remains **zero**.

## Duplicate-team statistics response rejection — 2026-12-22

Atomic fixture-statistics persistence now rejects a batch containing repeated provider team IDs before opening its write transaction. A two-row response for one fixture can no longer masquerade as a complete home/away snapshot when both rows refer to the same team. A regression test verifies rejection and zero persisted rows. This complements the worker's two-team completeness gate; it does not establish historical publication-time evidence or change the strict training-eligibility count.


## Authorization scope normalization and fingerprint — 2026-12-22

The provider-rights authorization contract now trims competition identifiers at construction and request time, rejects duplicate scopes that collapse to the same normalized identifier, and rejects blank provider/competition values at authorization checks. It also exposes a deterministic SHA-256 fingerprint over the complete reviewed authorization record: provider, approval and review references, terms version, effective window, competition and purpose scopes, reviewer identity, and review timestamp. The digest is an integrity identifier, not proof that referenced permission is genuine or legally sufficient.

Regression coverage was added for stable fingerprints, fingerprint changes when terms version changes, normalized scope matching, duplicate normalized scopes, and blank request scopes. This entry records the state before the subsequent additive observation-store migration below. The later migration persists reviewer/terms metadata and the authorization fingerprint; the full authorization scope arrays are not yet stored, so independent reconstruction of that fingerprint from an observation row remains incomplete. Historical training eligibility remains zero.


## Complete rights provenance persisted in observation stores — 2026-12-22

The canonical match, fixture, and fixture-statistics observation tables now persist four additional authorization fields for newly authorized observations: terms_version, reviewer_id, reviewed_at_utc, and authorization_fingerprint. The fingerprint covers the complete reviewed authorization record, including source, approval/review references, terms version, effective interval, competition/purpose scopes, reviewer and review timestamp.

All three stores use additive nullable-column migrations. Existing rows are retained and receive NULL for fields that were not historically recorded; no authorization is inferred retroactively. Match and fixture observation fingerprints include the new authorization fields only when authorization is supplied, preserving legacy unscoped fingerprint behavior. Statistics fingerprints likewise add the extended provenance only for authorized writes, preserving the prior unauthorised-record identity contract.

Regression tests now assert that all four fields are retrievable from authorized writes and that pre-migration databases retain their existing observations with NULL in the newly introduced fields. Append-only triggers remain in place. These changes establish persistence integrity, not the legal validity of any permission reference. Historical training eligibility remains zero pending independently defensible point-in-time evidence.


## MODEL-12 WFD audit enabled on architecture branch — 2026-12-22

The strict chronological data-readiness workflow was previously skipped on the
active architecture branch because its branch condition only admitted the
dedicated MODEL-12 feature branch. The workflow now runs on
`architecture/next-gen-rebuild` as well.

The successful audit on commit `aa38c137d2eeb7a4b04f80e9459a50f743ea0a3e`
examined 114,465 World Football Database rows across 48 competitions and 341
competition-season groups. It found zero strict training-eligible rows and
114,465 ineligible rows. The principal exclusion is missing or invalid
independently evidenced result-publication timestamps. The dataset also has
date-only records, no timezone-aware kickoff timestamps, and no per-match
publication timestamp column. Its `retrieved_at_utc` field is explicitly not
publication evidence.

The audit reports that chronological validation was not performed and that
forecasting, predictive accuracy claims and production use are not authorized.
The artifact is retained as the audit output. The successful workflow is an
execution/integrity milestone, not a model-readiness pass. The zero-eligibility
gate remains unchanged.

## Match-store audit projection and migration regression — 2026-12-22

The match store's `all_observations()` audit projection previously omitted
terms version, reviewer identity, review timestamp and authorization
fingerprint even though the underlying table and per-match retrieval exposed
them. The projection now includes these fields, and a regression test verifies
that the full provenance is available to repository-wide audit consumers.

A second regression test constructs a pre-migration SQLite database with the
original observation fingerprint, opens it through the additive migration,
and replays the same observation. The legacy fingerprint is reused without
creating a duplicate row, and no authorization metadata is inferred for the
legacy observation. These tests protect audit visibility and backward
idempotency; they do not establish rights validity or historical training
eligibility.


## Full authorization-scope persistence and independent integrity audit — 2026-12-22

The match, fixture and fixture-statistics observation stores now persist the
complete reviewed authorization scope as canonical JSON arrays:
`approved_competitions_json` and `permitted_purposes_json`. Arrays are sorted,
unique and compactly encoded. The fields are included in the observation
fingerprint for authorized writes and are exposed through the store read
projections. Existing databases receive nullable additive columns; historical
rows remain NULL and are not backfilled with invented scope.

Added `authorization_provenance_audit.py` to reconstruct the authorization
SHA-256 fingerprint from persisted provider identity, approval and review
references, effective interval, terms version, reviewer, review timestamp and
both scope arrays. The audit classifies genuinely unscoped legacy rows
separately, flags partial provenance, rejects noncanonical scope arrays and
detects digest mismatches. It explicitly reports that legal rights are not
verified.

Added `scripts/audit_authorization_provenance.py`, a read-only SQLite audit
entry point. It checks any supported observation tables present in one or more
database files without applying migrations or changing observations. The CLI
returns a non-zero status when it finds partial/mismatched provenance or no
supported observation tables.

Regression coverage now checks authorized scope persistence and independent
fingerprint reconstruction in all three stores, detection of tampered and
partial metadata, canonical scope validation, and preservation of NULL scope
fields in pre-migration databases. The legacy match idempotency test continues
to verify that the old unscoped fingerprint is reused unchanged.

The MODEL-12 WFD audit on commit `09dd81510b9088b915ea1290b0782fa859ac1e5c`
completed successfully and emitted its readiness artifact. It examined 114,465
records across 48 competitions and 341 competition-season groups. Strict
eligibility remains zero: every row lacks an independently evidenced result
publication timestamp and a timezone-aware kickoff timestamp. The dataset
contains date-only match dates; its retrieval timestamp is not publication
evidence. The audit also identified one conflicting duplicate fixture group
in Italian Serie B. Chronological validation was not performed; predictive
accuracy, forecasting and production use remain unauthorized.

Python CI for the same commit completed with 890 passing tests. The separate
MODEL-12 workflow also completed its strict audit, repository-test and artifact
upload steps successfully. These are code-integrity and data-readiness
assessment results, not approval to train or deploy models. Strict historical
training eligibility remains **zero**.


The independent audit now also enforces authorization chronology (review time
must not be after the effective start; the validity interval must increase)
and rejects unsupported permitted-purpose values. The read-only database
implementation lives in the importable package module
`authorization_provenance_database.py`; the command-line wrapper is
`scripts/audit_authorization_provenance.py`. Usage:

```bash
python scripts/audit_authorization_provenance.py --database path/to/omegaplus.sqlite
```

Repeat `--database` for additional SQLite files. The audit does not run schema
migrations and never updates or deletes observation rows.

The complete repository test suite passed on commit
`c771622809ba6918367f0a10da0d0b4bd3015351`: **894 passed**. The MODEL-12
workflow on that commit also completed its checksum-pinned acquisition,
strict readiness audit, repository tests and report upload successfully.


## NPFL source discovery update — 2026-12-22

The official NPFL fixtures/results index and individual event pages were found and checked as a candidate evidence source. Two 2026/27 Matchday 18 event pages expose date, local kickoff, venue and final score:

- Barau FC 1–1 Katsina United FC, 20 December 2026, 4:00 pm, Sani Abacha Stadium: https://npfl.com.ng/event/barau-fc-vs-katsina-united-fc-2/
- Rivers United FC 1–0 Enyimba FC, 20 December 2026, 4:00 pm, Adokiye Amiesimaka Stadium: https://npfl.com.ng/event/rivers-united-fc-vs-enyimba-fc-4/

A separate two-match manifest was added at `data/availability_evidence/npfl_wayback_pilot_manifest.csv`. Displayed local times were normalized to UTC using `Africa/Lagos`; this conversion is recorded as a venue-timezone assumption, not a source-declared UTC timestamp. The source page does not expose an actual-kickoff timestamp or first-result-publication timestamp.

Rights remain unresolved. The website footer states all rights reserved, and NPFL's published framework identifies NPFL ownership of promotional, marketing, merchandising and advertising rights. No general licence for bulk extraction, retention, redistribution or model training was found. The pages are therefore limited to public-reference review and a small archival-evidence feasibility pilot; no season-wide ingestion or training is authorized. See `docs/NPFL_PUBLIC_SOURCE_EVALUATION_2026-12-22.md`.

The Wayback pilot workflow now runs the existing international sample and the bounded NPFL sample separately and preserves both reports in one artifact. An initial malformed YAML insertion was caught immediately; the workflow was rewritten with valid multiline YAML. The malformed intermediate workflow run failed before executing jobs and is superseded by the corrected workflow at commit `5f627a5`. Its Python CI, MODEL-12 audit and bounded archive pilot were queued/in progress at the time of this update.
