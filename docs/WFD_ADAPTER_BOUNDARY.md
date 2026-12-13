# World Football Database adapter boundary

The repository has a source-native WFD CSV reader and a separate canonical v2 import
pipeline. It is intentionally not wired into the legacy v1 MatchRecord importer.

## Why it is separate

The current canonical schema requires a timezone-aware kickoff_utc and one provider
source value. WFD includes date-only matches and row-level upstream_source,
upstream_source_url, and upstream_licence. Mapping a date-only value to midnight UTC
would invent a kickoff time; dropping the row-level fields would destroy provenance.
The adapter therefore emits WorldFootballDatabaseRecord objects with separate
match_date, optional kickoff_utc, and explicit date_precision.

## Safety and identity rules

- The caller must provide an independently verified SHA-256 digest. The adapter checks
  the complete local file before parsing; it does not download or trust a checksum
  supplied by the same unverified file.
- Required fields, scores, date syntax, timezone semantics, HTTPS provenance URLs, and
  row-level licence values are validated. Unknown or blank provenance is rejected.
- IDs are deterministic for a given file ordering and include the physical CSV row
  number plus a hash of selected identity fields. Identical repeated rows remain
  distinct and visible; this is not a deduplication algorithm.
- Dataset version, DOI, URL, declared CC BY 4.0 release licence, file hash, ID method,
  and date semantics are available through release_metadata().
- The adapter does not claim that every upstream row is covered by the dataset-level
  licence. Preserve and review each row's upstream licence and attribution before
  redistribution or model-training use.

## Current status

No WFD release has been downloaded, checksum-verified, or imported into production
canonical snapshots. The registry entry remains disabled. The canonical v2 schema now represents date precision, row-level upstream provenance,
and the physical source CSV row number. Date-only records remain excluded from
kickoff-ordered feature training.


## Canonical v2 import path

The `omegaplus-import-wfd` command now imports a locally obtained release into
`canonical-match-v2.csv`. It requires an independently verified SHA-256 digest and
an enabled registry entry. The importer preserves date-only rows as dates, carries
the upstream source/licence fields and physical CSV row number, performs a
write/read content-hash check, and emits the release manifest with a row-level
licence audit. No training licence is approved by default.
