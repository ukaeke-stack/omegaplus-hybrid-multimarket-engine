# OpenFootball NPFL source audit — 2026-12-23

## Candidate discovered

The public `openfootball/world` repository explicitly lists Nigeria's Premier Football League and declares the repository data and scripts under CC0-1.0. The pinned upstream commit selected for reproducible audit is:

- Repository: https://github.com/openfootball/world
- Commit: `93418aaeb775b5c038a92c7c234bf4672de69c32`
- Commit date: 2026-12-15
- Licence declaration: CC0-1.0
- NPFL path: `africa/nigeria/*_ng1.txt`

The upstream tree contains first-division files for seasons including 2003, 2004, 2005, 2007-08 through 2018-19, 2020-21 through 2025-26. The actual file list and per-season row counts are to be captured by the pinned audit workflow, not assumed from a generic coverage statement.

## Inspection findings

Direct inspection of representative files found:
- 2003 data contains absolute dated matchday headers, but subsequent dates may omit the year.
- 2017-18 and 2024-25 examples use day-month headings such as `13.01.` or `08.09.`, without the year on each date heading; kickoff clock times appear on individual rows.
- 2025-26 uses explicit date headings on some matchdays but the inspected file does not include per-match kickoff clock times.
- Half-time scores are present in some seasons/rows but not consistently.
- The 2025-26 file declares a source URL and retrieval date; this does not establish per-match result-publication times.
- The source contains historical match outcomes and some clock/date information, but not a consistent exact UTC kickoff instant or first-publication/availability timestamp.

Therefore, this source is suitable as a **candidate supplementary NPFL results archive and independent cross-check**, not a direct replacement for the Football Charts UTC archive or the strict point-in-time feature dataset. Do not infer missing years from season labels, infer UTC offsets from local-looking clock values, or manufacture result availability.

## Acquisition and audit implementation

Added:
- `scripts/audit_openfootball_npfl.py`: standard-library parser/auditor reporting file hashes, declared/parsed row counts, team coverage, date precision, clock-time completeness, half-time coverage, malformed rows and duplicate keys. It deliberately reports zero strict training-eligible rows.
- `tests/test_openfootball_npfl_audit.py`: parser and fail-closed regression tests.
- `.github/workflows/openfootball-npfl-audit.yml`: checks out the upstream repository at the exact commit above, audits first-division season files, runs focused tests and preserves the raw source snapshot plus JSON report as a 30-day Actions artifact.

The workflow must complete successfully before any aggregate row count or quality metric is reported as verified. A successful audit does not itself authorize promotion into the canonical match store; source-to-canonical identity reconciliation and overlap checks against existing sources remain required.

## Rights and use boundary

The upstream repository declares CC0-1.0, which is substantially more permissive than the API-provider sources evaluated elsewhere. The licence and source provenance should still be preserved in every derived record. This does not clear third-party marks, team emblems, player images, personal data or other assets outside the match-result text files. Only the NPFL first-division text files are in scope.

No paid service, account, API key or external credential is required for this public repository snapshot.

## Next gate

1. Run the pinned acquisition and audit workflow.
2. Inspect its JSON artifact for declared/parsed count mismatches, malformed rows, duplicate identities, yearless dates and missing clock times.
3. Compare overlapping NPFL fixtures/results against a second independent source and preserve conflicts.
4. Add only fields whose semantics and precision are defensible; keep source-specific raw rows immutable.
5. Keep strict historical training eligibility at zero until result availability and feature point-in-time evidence are independently established.
