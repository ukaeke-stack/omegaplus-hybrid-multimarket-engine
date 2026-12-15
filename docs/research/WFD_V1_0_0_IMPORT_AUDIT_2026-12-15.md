# WFD v1.0.0 Import Audit — 2026-12-15

## Scope and provenance

This report records the controlled acquisition and canonical import of the pinned WFD v1.0.0 release only. It is a dataset-quality audit, not approval for MODEL-11 training or production forecasting.

- Dataset: `mattcrawford/world-football-match-results`
- Dataset version: `1.0.0`
- Pinned revision: `4ad335e69bb3b8abe2e01a563486a5c399f9e1dd`
- DOI: `10.5281/zenodo.24420784`
- Declared dataset licence: CC BY 4.0
- Observed row-level upstream licence: CC0-1.0 for all accepted and quarantined rows
- Required attribution: Matt Crawford, World Football Database; DOI: 10.5281/zenodo.24420784
- Raw archive SHA-256: `cdaa881c3e5816bc729d7e0f2050644899f4092f007099f55aa418ec11eaddb8`
- Extracted source CSV SHA-256: `342083f5020f66f64a5b0dfbc4611dae86e9a5bb10eef2ab36aed24b1341877e`
- Canonical v2 CSV SHA-256 for this run: `60022801d3b7e09ecad2ec780a0937f2208de2c3fd914e47ac56cba5dee2b758`
- GitHub Actions run: `49538847667`
- Uploaded audit artifact ID: `16880305686`
- Artifact SHA-256: `edbb16eb877b787d564e65ff3f942e5fe13bb6586de5a35b71c54ba40dba1366`

The archive was fetched at the pinned revision. The acquisition CLI verified the expected archive digest and ZIP integrity. Only `data/matches.csv` was extracted.

## Import accounting

| Measure | Result |
|---|---:|
| Source CSV rows | 114,654 |
| Accepted canonical rows | 114,465 |
| Quarantined rows | 189 |
| Accounting check | 114,465 + 189 = 114,654 |
| Unique accepted match IDs | 114,465 |
| Duplicate accepted match IDs | 0 |
| Competitions | 48 |
| Competition-season groups | 341 |
| Countries / regions represented | 8 |
| Teams | 778 |
| Earliest accepted match date | 1888-09-08 |
| Latest accepted match date | 2026-05-24 |
| Date-only rows | 114,465 |
| Timestamped rows | 0 |

All accepted records carry the upstream `CC0-1.0` licence. The importer did not infer kickoff times for date-only rows.

### Quarantine breakdown

- 160 rows had a missing date.
- 29 rows had invalid ISO dates: 28 used `2019-02-29`, and 1 used `2015-02-29`.
- Raw row content and source row number were retained in the JSONL quarantine artifact.
- No quarantined row was converted into a 0-0 result or otherwise imputed.

## Coverage limitations

The dataset is not a complete global football inventory. The accepted rows represent only eight countries/regions and are heavily concentrated in England (90,807 of 114,465 accepted rows, approximately 79.3%). All accepted rows have date-only precision, so exact kickoff chronology and within-day ordering cannot be reconstructed from this release alone.

The quality report describes supplied records only. It cannot infer absent fixtures or missing seasons without an independent expected-fixture inventory. The release's supplied coverage must not be interpreted as complete league coverage.

## Reconciled fixture-date anomaly

The raw quality audit correctly detected one same-competition, same-date, same-home/away-team group with conflicting scores:

- Competition: Italian Serie B (`comp-italian-serie-b`)
- Raw date on both WFD rows: 2017-01-21
- Fixture: Brescia Calcio vs US Avellino
- Record A: match ID `wfd-v1.0.0-r103844-e0395bcf85e2dbd1`, season `2016-17`, score 0-2
- Record B: match ID `wfd-v1.0.0-r103850-745f71010c2fe5dd`, season `2017-18`, score 2-3

The upstream OpenFootball season files resolve this as a date-field error, not a duplicate match:
- The 2016-17 source lists Brescia 0-2 Avellino on 2017-01-21 (Matchday 22): https://openfootball.github.io/italy/2016-17_2-serieb.html
- The 2017-18 source lists Brescia 2-3 Avellino on 2018-01-21 (Matchday 22): https://openfootball.github.io/italy/2017-18_2-serieb.html

**Adjudication:** retain the 2016-17 record unchanged; the 2017-18 record's date should be 2018-01-21. The pinned raw archive and original canonical import remain immutable. This correction must be applied only through a separately versioned, provenance-bearing research-data overlay; do not silently rewrite the raw source row. The raw quality report continues to flag the uncorrected source pair until that overlay is applied and re-audited.

## Eligibility decision

**Raw snapshot training eligibility: NOT APPROVED. Forecast authorization: NOT GRANTED.**

Reasons:
1. The raw snapshot contains one verified date error. It is adjudicated to 2018-01-21 but still requires a versioned overlay and a repeat audit before model use.
2. Date precision is date-only for every accepted record; timestamp-dependent features and within-day sequencing are unavailable.
3. Coverage is geographically and competitively selective, with no independent expected-fixture inventory to quantify missingness.
4. The import audit does not establish leakage-safe training splits, independent benchmark performance, or predictive improvement.

Next permitted work is to implement and test the explicit correction overlay, repeat the quality audit, assess coverage, and then determine the research-only MODEL-11 training cohort. Do not promote the model or claim predictive improvement. The 189 quarantined rows must not be treated as completed 0-0 matches.
