# Historical dataset source assessment

## Preferred first historical baseline: World Football Database (WFD)

The first candidate for a reproducible historical results baseline is **World Football Database: Historical Match Results, v1.0.0**.

- Dataset: https://huggingface.co/datasets/mattcrawford/world-football-match-results
- Archive record: https://doi.org/10.5281/zenodo.24420784
- Dataset licence: Creative Commons Attribution 4.0 International (CC BY 4.0)
- Published scope: 114,654 completed matches across 57 competitions, 1888–89 through 2025–26.
- Dataset schema includes competition identifiers/names, country, season, round, date, home/away teams, full-time goals, and upstream source, URL and licence.
- The dataset documentation says its released rows are limited to public-domain upstream sources and excludes data from non-open or share-alike sources.

This is a candidate baseline, not yet an imported or independently verified engine dataset. Before enabling it for production training, preserve the dataset version, original file checksum, archive citation, CC BY attribution, row-level upstream provenance, and all documented coverage limitations.

## Why it is the first candidate

It offers a substantial, versioned, documented results table and explicit upstream source/licence columns. Those properties are more useful for an auditable training baseline than an unversioned scraped file. CC BY 4.0 permits reuse subject to attribution and licence obligations; downstream distribution must retain appropriate credit and notices.

## Important limitations and implementation gates

1. **Date precision:** the published schema's `date` can be date-only. Do not fabricate kickoff times or treat midnight-normalized dates as real kickoff timestamps. The canonical model must represent date precision separately from kickoff time before importing this dataset.
2. **Provenance:** retain each row's `upstream_source`, `upstream_source_url`, and `upstream_licence`; a single dataset-level source label is insufficient.
3. **Coverage:** 57 competitions is not global coverage. Missing competitions or seasons must remain explicit gaps, not be interpreted as zero fixtures.
4. **Scope:** the release contains completed results, not a complete future-fixture feed, odds history, xG, lineups, injuries, or event-level data.
5. **Validation:** compare row counts and checksums against the published release, validate score/date/competition fields, detect duplicates and conflicts, and retain a frozen raw copy before normalization.
6. **Attribution:** include the dataset creator, title, version, DOI, CC BY 4.0 notice and source links in generated reports and application documentation.

## Secondary sources

- **OpenFootball / football.db:** public-domain fixtures and results, including African competitions such as Nigeria, Egypt, Morocco and Algeria. Useful for filling geographic/season gaps, but volunteer updates are not guaranteed to follow a fixed schedule. Source: https://github.com/openfootball/world and https://github.com/openfootball/help.
- **football-data.co.uk:** offers historical results and betting odds, but its stated fair-use policy limits free data to private personal betting and/or academic research; it expressly excludes commercial and AI-training projects without permission. It is therefore **not approved** as a training source for this engine.
- **open-matchday:** current CSV feed with broad competition coverage, but its stated terms are non-commercial and provider rights remain with upstream sources. It is not approved for a commercial product without separate rights clearance.

## Decision

Use WFD as the first candidate for the historical-results baseline, subject to the schema/provenance gates above. Keep all providers disabled until the actual release is obtained, its checksum and licence are verified, and the adapter preserves row-level provenance and date precision. Do not train a model on unverified or rights-unclear data.
