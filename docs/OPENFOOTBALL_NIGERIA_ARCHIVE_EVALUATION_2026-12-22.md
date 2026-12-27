# OpenFootball Nigeria archive evaluation — 2026-12-22

## Decision

**Advance OpenFootball's Nigeria directory to a bounded, reproducible acquisition-and-quality pilot. Do not yet promote it into the canonical historical store or training data.**

This is the first publicly discoverable source in this review that materially improves NPFL/Nigeria historical coverage while exposing an explicit public-domain dedication. It is a stronger rights-screened candidate than scraping NPFL's own all-rights-reserved pages or using an unlicensed community ETL repository.

## Source identity and licence

- Repository: https://github.com/openfootball/world
- Dataset path: `africa/nigeria/`
- Licence file: https://github.com/openfootball/world/blob/master/LICENSE.md
- Declared licence: CC0 1.0 Universal for the repository's schema, data and scripts.
- Repository README explicitly lists Nigeria's Premier Football League.
- Directory tree inspected at commit `527fc5426e4d0d1156b5d485bc567b827656ba3d`.
- Latest inspected Nigeria-directory commit: `527fc5426e4d0d1156b5d485bc567b827656ba3d`, 2026-12-12. That commit removed two duplicated 2004 fixtures; its parent added Nigeria Professional Football League seasons 2003–2009.
- The tree contains NPFL seasons from 2003 through 2025/26, with some gaps, and second-tier Nigeria National League files for selected seasons.

The repository's CC0 declaration is a materially better reuse basis than a website with an all-rights-reserved footer. CC0 does not guarantee the contributor owns every upstream fact or clear third-party rights. Preserve source attribution/provenance and independently check upstream source restrictions before broad commercial reuse.

## Direct sample inspection

Two current files were fetched directly from the pinned repository:

- `africa/nigeria/2025-26_ng1.txt`: header declares 20 teams and 380 matches; source points to RSSSF's 2026 season page; retrieval note says 2026-08-21. The file contains date, home/away teams and scores. In the inspected rows, kickoff clock times are absent.
- `africa/nigeria/2024-25_ng1.txt`: header declares 20 teams and 380 matches. The inspected rows contain some local kickoff clock values (e.g. 15:00, 16:00, 17:30), but dates use day/month shorthand under matchday headings and are not independently represented as complete ISO timestamps. The season header's date-range metadata is not sufficient to disambiguate every row without parser and source cross-checks.

These are useful historical results, but neither sample supplies per-match first result-publication timestamps. The 2025/26 file is not a full kickoff-time source. Do not synthesize missing times or treat retrieval dates as publication dates.

## Coverage and quality risks

- Nigeria coverage is unusually relevant: NPFL first division is present across many seasons; selected NNL seasons also appear.
- The 2025/26 file claims 380 matches and has a named upstream source, but that claim has not yet been reconciled row-by-row with the RSSSF source or a second independent source.
- A recent upstream correction explicitly removed duplicate 2004 fixtures, demonstrating that duplicate detection and source-version pinning are necessary.
- The repository's Football.TXT format is human-readable and parseable, but date/time formats vary between seasons. A robust parser must preserve raw source text and explicitly model date precision, season context, timezone and missing kickoff time.
- Some seasons may have date-only fixtures, postponed/rescheduled matches, missing scores, incomplete coverage or inconsistent team aliases. No complete count or error rate is claimed in this document.
- The files cite RSSSF season pages as upstream sources. The CC0 statement applies to the OpenFootball repository contribution; it should not be interpreted as a blanket clearance of every third-party source's expressive content or database rights. Review the underlying source terms and keep a source-level provenance register.

## Proposed bounded pilot

1. Pin the exact upstream commit and file blob SHAs before acquisition; never build a reproducible dataset from a moving `master` branch.
2. Acquire a bounded season set first: 2025/26, 2024/25, 2023/24 and one older season with a recent correction history (2004) to test parser resilience.
3. Preserve raw files byte-for-byte with repository URL, commit SHA, blob SHA, retrieval time, declared CC0 licence and SHA-256.
4. Parse into a source-specific staging dataset. Keep the raw date token, matchday, season label, time token, score token and source URL on every row.
5. Parse dates using season-specific rules only after verifying them against the upstream season page. Never assume the same date format or calendar convention across seasons.
6. Store kickoff time as unknown when absent. Where a clock time exists, represent local timezone as unknown until independently established; do not silently label it UTC or Africa/Lagos.
7. Detect exact duplicates, same-date/team collisions, conflicting scores, impossible scores, duplicate matchday entries, team aliases and expected-match-count discrepancies.
8. Compare a stratified sample and all conflicts against RSSSF and other independent public records; retain disagreements for review.
9. Report row counts, date precision, kickoff-time completeness, score completeness, duplicate/conflict rates, competition/season coverage and provenance completeness.
10. Keep this staging source separate from Football Charts and WFD until the audit passes. Even after a successful audit, it contributes kickoff/label candidates only; strict point-in-time eligibility remains gated by result-availability evidence.

## Go/no-go

| Use | Decision |
|---|---|
| Bounded public-domain source evaluation | Go |
| Pinned raw-file acquisition for a test pilot | Go, subject to preserving exact commit/blob provenance |
| Source-specific staging and data-quality profiling | Go after parser tests |
| Canonical match-store promotion | Hold pending full audit and reconciliation |
| Strict chronological model training | No; no first-publication timestamps or point-in-time features |
| Claiming exact kickoff UTC from these files | No, unless a row's clock and timezone are independently evidenced |
| Treating RSSSF retrieval metadata as result-publication time | No |

## References inspected

- OpenFootball world repository and coverage: https://github.com/openfootball/world
- Nigeria directory: https://github.com/openfootball/world/tree/master/africa/nigeria
- CC0 licence text: https://github.com/openfootball/world/blob/master/LICENSE.md
- Pinned directory commit: https://github.com/openfootball/world/commit/527fc5426e4d0d1156b5d485bc567b827656ba3d
- Sample 2025/26 file: https://github.com/openfootball/world/blob/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2025-26_ng1.txt
- Sample 2024/25 file: https://github.com/openfootball/world/blob/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2024-25_ng1.txt

## Final status

OpenFootball Nigeria is a **promising licensed NPFL results archive candidate**, not a completed acquisition or validated training dataset. The next implementation step is a pinned four-season parser/profiler pilot with unit tests and row-level source lineage. Strict training eligibility remains zero.
